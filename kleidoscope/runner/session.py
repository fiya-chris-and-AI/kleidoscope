"""Orchestrates a full `kleidoscope run`: fingerprint -> resolve command ->
dispatch verification -> A/B matrix (with energy sampling where available) ->
report data assembly. This is the module the CLI's `run` subcommand calls.
"""
import platform
import random

from kleidoscope.probe import probe
from kleidoscope.runner.llama_parse import parse_from_outcome
from kleidoscope.runner.matrix import run_once
from kleidoscope.runner.presets import ENV_MATRIX, build_llama_cpp_cmd
from kleidoscope.report.generator import build_report_data
from kleidoscope.verdict.dispatch import (
    ab_diff_for_metric,
    determine_verdict,
    dispersion,
    has_log_signature,
    resolve_binary_path,
    resolve_binary_path_android,
    scan_binary_for_markers,
)

FIX_LINE_KLEIDIAI = (
    "llama.cpp mit `-DGGML_CPU_KLEIDIAI=ON` neu bauen (cmake) "
    "oder eine Distribution installieren, die KleidiAI-Microkernel einkompiliert."
)


def run_verdict_only(device, cmd):
    """Fast path: fingerprint + binary scan only — no A/B run, no energy
    sampling, no model file needed at all (only `cmd[0]`, e.g. `llama-cli`,
    must resolve to a real binary). The verdict depends only on the binary
    and the hardware fingerprint, never on which model gets loaded, so this
    completes in well under a second. This is what a live Cold Open + Reveal
    should use — the full A/B `run` has a multi-minute floor against a
    multi-GB model (see project_brief.md Todesursachen-Status), which this
    sidesteps entirely for the demo's most important beat.
    """
    fingerprint = probe(device=device)

    pulled_binary_path = None
    if device == "android":
        pulled_binary_path = resolve_binary_path_android(cmd)
        binary_has_marker, _matched = scan_binary_for_markers(pulled_binary_path)
    else:
        binary_path = resolve_binary_path(cmd)
        binary_has_marker, _matched = scan_binary_for_markers(binary_path)

    sme2_available = fingerprint["features"].get("SME2")
    verdict, contradictions, confirmations = determine_verdict(sme2_available, binary_has_marker, False, {})
    fix_line = FIX_LINE_KLEIDIAI if verdict == "verfuegbar, aber ungenutzt" else None

    if pulled_binary_path:
        import os

        try:
            os.unlink(pulled_binary_path)
        except OSError:
            pass

    return build_report_data(
        fingerprint,
        verdict,
        contradictions,
        {},
        {"planned_runs": 0, "measured_runs": 0, "failed_runs": 0, "counted_tokens": 0, "runtime_reported_tokens": 0},
        fix_line=fix_line,
        cmd=cmd,
        confirmations=confirmations,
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


def _prefill_ms_per_token(p):
    if p.get("prefill_ms") is not None and p.get("prefill_tokens"):
        return p["prefill_ms"] / p["prefill_tokens"]
    return None


def _decode_ms_per_token(p):
    if p.get("decode_ms") is not None and p.get("decode_tokens"):
        return p["decode_ms"] / p["decode_tokens"]
    return None


def _decode_tokens_per_s(p):
    if p.get("decode_ms") and p.get("decode_tokens"):
        return p["decode_tokens"] / (p["decode_ms"] / 1000.0)
    return None


def _energy_per_token(joules, p):
    if joules is None:
        return None
    total_tok = (p.get("prefill_tokens") or 0) + (p.get("decode_tokens") or 0)
    return (joules / total_tok) if total_tok else None


def _metric_values(parsed_list, extractor):
    return [v for v in (extractor(p) for p in parsed_list) if v is not None]


def _summarize_variant(outcomes, energy_list, parse_fn):
    parsed_list = [parse_fn(o) for o in outcomes]
    failed_runs = sum(1 for o in outcomes if not o.ok)

    prefill_vals = _metric_values(parsed_list, _prefill_ms_per_token)
    decode_vals = _metric_values(parsed_list, _decode_ms_per_token)
    decode_tps_vals = _metric_values(parsed_list, _decode_tokens_per_s)

    energy_values = [j for j, _ in energy_list if j is not None]
    energy_reason = next((r for _, r in energy_list if r is not None), None)
    energy_per_tok_vals = [
        v
        for v in (
            _energy_per_token(joules, p)
            for (joules, _reason), p in zip(energy_list, parsed_list)
        )
        if v is not None
    ]

    return {
        "prefill_ms_per_token": dispersion(prefill_vals),
        "decode_ms_per_token": dispersion(decode_vals),
        "decode_tokens_per_s": dispersion(decode_tps_vals),
        "energy_j_total_per_run": dispersion(energy_values) if energy_values else None,
        "j_per_token_total": dispersion(energy_per_tok_vals) if energy_per_tok_vals else None,
        "energy_unavailable_reason": energy_reason,
        "failed_runs": failed_runs,
        "total_runs": len(outcomes),
        "failure_reason": _first_failure_reason(outcomes) if failed_runs else None,
        # raw per-run values, used for the with/without ab_diff comparison — not rendered directly
        "_prefill_vals": prefill_vals,
        "_decode_vals": decode_vals,
    }


def run_session(preset, device, user_cmd, runs=1, timeout=180, on_progress=None):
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

    def _do_one_run(env_overrides):
        if energy_mod:
            return energy_mod.measure_energy_j(
                lambda: run_once(cmd, env_overrides, timeout=timeout, device=device)
            )
        outcome = run_once(cmd, env_overrides, timeout=timeout, device=device)
        return outcome, None, "keine Energie-Sampler-Implementierung fuer diese Plattform"

    variant_outcomes = {label: [] for label, _ in ENV_MATRIX}
    variant_energy = {label: [] for label, _ in ENV_MATRIX}

    # Warmup once per variant, interleaved (order doesn't carry a systematic
    # confound risk here since these runs are discarded either way).
    warmup_order = list(ENV_MATRIX)
    random.shuffle(warmup_order)
    for i, (label, env_overrides) in enumerate(warmup_order):
        if on_progress:
            on_progress(label, i, runs + 1, True)
        _do_one_run(env_overrides)

    # Measured runs: interleaved AND per-round randomized order — running
    # every "ohne" measurement as one block followed by every "mit" block
    # confounds the comparison with anything that drifts over time (thermal
    # ramp, background load creeping up during a multi-minute --full run):
    # whichever variant runs second inherits that drift systematically, not
    # randomly. Alternating per round, with the pair order re-randomized
    # each round rather than fixed A-B-A-B, also guards against periodic
    # effects (e.g. an OS timer that happens to align with a fixed cadence).
    # See project_brief.md Todesursachen-Status / revision_log.md Round 3.
    for round_i in range(runs):
        round_order = list(ENV_MATRIX)
        random.shuffle(round_order)
        for label, env_overrides in round_order:
            if on_progress:
                on_progress(label, round_i + 1, runs + 1, False)
            outcome, joules, reason = _do_one_run(env_overrides)
            variant_outcomes[label].append(outcome)
            variant_energy[label].append((joules, reason))

    all_stderr = " ".join(o.stderr for outcomes in variant_outcomes.values() for o in outcomes)
    log_sig = has_log_signature(all_stderr)

    without_label, with_label = ENV_MATRIX[0][0], ENV_MATRIX[1][0]
    with_parsed = [parse_fn(o) for o in variant_outcomes[with_label]]
    without_parsed = [parse_fn(o) for o in variant_outcomes[without_label]]

    metric_diffs = {
        "Prefill ms/Tok": ab_diff_for_metric(
            _metric_values(with_parsed, _prefill_ms_per_token),
            _metric_values(without_parsed, _prefill_ms_per_token),
        ),
        "Decode ms/Tok": ab_diff_for_metric(
            _metric_values(with_parsed, _decode_ms_per_token),
            _metric_values(without_parsed, _decode_ms_per_token),
        ),
    }

    sme2_available = fingerprint["features"].get("SME2")
    verdict, contradictions, confirmations = determine_verdict(
        sme2_available, binary_has_marker, log_sig, metric_diffs
    )

    fix_line = FIX_LINE_KLEIDIAI if verdict == "verfuegbar, aber ungenutzt" else None

    variants_summary = {
        label: _summarize_variant(variant_outcomes[label], variant_energy[label], parse_fn)
        for label, _ in ENV_MATRIX
    }
    for v in variants_summary.values():
        v.pop("_prefill_vals", None)
        v.pop("_decode_vals", None)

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
        "runs_per_variant": runs,
    }

    if pulled_binary_path:
        import os

        try:
            os.unlink(pulled_binary_path)
        except OSError:
            pass

    return build_report_data(
        fingerprint,
        verdict,
        contradictions,
        variants_summary,
        sanity,
        fix_line=fix_line,
        cmd=cmd,
        confirmations=confirmations,
    )
