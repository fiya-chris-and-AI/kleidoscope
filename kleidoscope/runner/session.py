"""Orchestrates a full `kleidoscope run`: fingerprint -> resolve command ->
dispatch verification -> A/B matrix (with energy sampling where available) ->
report data assembly. This is the module the CLI's `run` subcommand calls.
"""
import platform

from kleidoscope.probe import probe
from kleidoscope.runner.llama_parse import parse_from_outcome
from kleidoscope.runner.matrix import run_once
from kleidoscope.runner.presets import ENV_MATRIX, build_llama_cpp_cmd
from kleidoscope.report.generator import build_report_data
from kleidoscope.verdict.dispatch import (
    ab_diff_plausibility,
    determine_verdict,
    has_log_signature,
    resolve_binary_path,
    resolve_binary_path_android,
    scan_binary_for_markers,
)

FIX_LINE_KLEIDIAI = (
    "llama.cpp mit `-DGGML_CPU_KLEIDIAI=ON` neu bauen (cmake) "
    "oder eine Distribution installieren, die KleidiAI-Microkernel einkompiliert."
)


def _pick_energy_module(device):
    if device == "android":
        from kleidoscope.energy import android as energy_mod

        return energy_mod
    if platform.system() == "Darwin":
        from kleidoscope.energy import macos as energy_mod

        return energy_mod
    return None


def _avg(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def _first_failure_reason(outcomes):
    for o in outcomes:
        if not o.ok:
            tail = (o.stderr or "").strip().splitlines()
            detail = tail[-1] if tail else f"Exit-Code {o.returncode}"
            return detail
    return None


def _summarize_variant(outcomes, energy_list, parse_fn):
    parsed_list = [parse_fn(o) for o in outcomes]
    failed_runs = sum(1 for o in outcomes if not o.ok)

    avg_prefill_ms = _avg([p["prefill_ms"] for p in parsed_list])
    avg_prefill_tok = _avg([p["prefill_tokens"] for p in parsed_list])
    avg_decode_ms = _avg([p["decode_ms"] for p in parsed_list])
    avg_decode_tok = _avg([p["decode_tokens"] for p in parsed_list])

    prefill_ms_per_token = (avg_prefill_ms / avg_prefill_tok) if avg_prefill_ms and avg_prefill_tok else None
    decode_ms_per_token = (avg_decode_ms / avg_decode_tok) if avg_decode_ms and avg_decode_tok else None
    decode_tps = (avg_decode_tok / (avg_decode_ms / 1000.0)) if avg_decode_ms and avg_decode_tok else None

    total_tok_per_run = [
        p["prefill_tokens"] + p["decode_tokens"]
        for p in parsed_list
        if p.get("prefill_tokens") is not None and p.get("decode_tokens") is not None
    ]
    avg_total_tok = _avg(total_tok_per_run)

    energy_values = [j for j, _ in energy_list if j is not None]
    energy_reason = next((r for _, r in energy_list if r is not None), None)
    avg_energy_j = _avg(energy_values) if energy_values else None
    j_per_token_total = (avg_energy_j / avg_total_tok) if avg_energy_j and avg_total_tok else None

    return {
        "prefill_ms_per_token": prefill_ms_per_token,
        "decode_ms_per_token": decode_ms_per_token,
        "decode_tokens_per_s": decode_tps,
        "energy_j_total_per_run": avg_energy_j,
        "j_per_token_total": j_per_token_total,
        "energy_unavailable_reason": energy_reason,
        "failed_runs": failed_runs,
        "total_runs": len(outcomes),
        "failure_reason": _first_failure_reason(outcomes) if failed_runs else None,
    }


def run_session(preset, device, user_cmd, runs=3, timeout=120, on_progress=None):
    fingerprint = probe(device=device)

    if preset == "llama-cpp":
        cmd = build_llama_cpp_cmd(user_cmd)
    elif user_cmd:
        cmd = list(user_cmd)
    else:
        raise ValueError(
            "Kein Preset und kein Kommando angegeben. `--preset llama-cpp` verwenden "
            "oder ein Kommando nach `--` anhaengen."
        )

    parse_fn = parse_from_outcome  # generic commands degrade to all-None fields, never crash

    pulled_binary_path = None
    if device == "android":
        pulled_binary_path = resolve_binary_path_android(cmd)
        binary_has_marker, _matched = scan_binary_for_markers(pulled_binary_path)
    else:
        binary_path = resolve_binary_path(cmd)
        binary_has_marker, _matched = scan_binary_for_markers(binary_path)

    energy_mod = _pick_energy_module(device)

    variant_outcomes = {}
    variant_energy = {}
    for label, env_overrides in ENV_MATRIX:
        outcomes, energies = [], []
        total = runs + 1
        for i in range(total):
            is_warmup = i == 0
            if on_progress:
                on_progress(label, i, total, is_warmup)
            if energy_mod:
                outcome, joules, reason = energy_mod.measure_energy_j(
                    lambda: run_once(cmd, env_overrides, timeout=timeout, device=device)
                )
            else:
                outcome = run_once(cmd, env_overrides, timeout=timeout, device=device)
                joules, reason = None, "keine Energie-Sampler-Implementierung fuer diese Plattform"
            if not is_warmup:
                outcomes.append(outcome)
                energies.append((joules, reason))
        variant_outcomes[label] = outcomes
        variant_energy[label] = energies

    all_stderr = " ".join(o.stderr for outcomes in variant_outcomes.values() for o in outcomes)
    log_sig = has_log_signature(all_stderr)

    without_label, with_label = ENV_MATRIX[0][0], ENV_MATRIX[1][0]
    with_parsed = [parse_fn(o) for o in variant_outcomes[with_label]]
    without_parsed = [parse_fn(o) for o in variant_outcomes[without_label]]
    ab_diff = ab_diff_plausibility(with_parsed, without_parsed)

    sme2_available = fingerprint["features"].get("SME2")
    verdict, contradictions = determine_verdict(sme2_available, binary_has_marker, log_sig, ab_diff)

    fix_line = FIX_LINE_KLEIDIAI if verdict == "verfuegbar, aber ungenutzt" else None

    variants_summary = {
        label: _summarize_variant(variant_outcomes[label], variant_energy[label], parse_fn)
        for label, _ in ENV_MATRIX
    }

    planned_runs = runs * len(ENV_MATRIX)
    measured_runs = sum(len(v) for v in variant_outcomes.values())
    counted_tokens = 0
    runtime_tokens = 0
    failed_runs_total = 0
    for label, _ in ENV_MATRIX:
        for o in variant_outcomes[label]:
            if not o.ok:
                failed_runs_total += 1
        for p in (parse_fn(o) for o in variant_outcomes[label]):
            if p.get("prefill_tokens") is not None and p.get("decode_tokens") is not None:
                counted_tokens += p["prefill_tokens"] + p["decode_tokens"]
            if p.get("runtime_total_tokens") is not None:
                runtime_tokens += p["runtime_total_tokens"]

    sanity = {
        "planned_runs": planned_runs,
        "measured_runs": measured_runs,
        "failed_runs": failed_runs_total,
        "counted_tokens": counted_tokens,
        "runtime_reported_tokens": runtime_tokens,
    }

    if pulled_binary_path:
        import os

        try:
            os.unlink(pulled_binary_path)
        except OSError:
            pass

    return build_report_data(
        fingerprint, verdict, contradictions, variants_summary, sanity, fix_line=fix_line, cmd=cmd
    )
