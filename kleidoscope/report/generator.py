"""Renders the canonical report data structure to Markdown and JSON.

Known, disclosed limitation: energy is sampled as one total-run number
(prefill+decode combined), not split by phase — the power sampler runs
alongside the whole subprocess and can't be cleanly correlated to the
prefill/decode boundary inside it without guessing a timestamp offset,
and measuring rather than estimating rules that out. Every energy value in
the report is therefore explicitly labeled "gesamt" (combined) rather than
presented as a prefill/decode split. See README Methodik section.

Every per-run metric (prefill/decode/energy) is a dispersion dict —
{n, median, min, max, computable} from verdict.dispatch.dispersion() — never
a bare float. A point estimate from a handful of runs without a spread
figure next to it is not defensible for a measurement tool: a single number
invites treating run-to-run noise as a real result.
"""
import json

FEATURE_ORDER = ("SME", "SME2", "SME2p1", "I8MM", "DotProd", "BF16", "FP16")


def _fmt_bool_feature(v):
    if v is True:
        return "ja"
    if v is False:
        return "nein"
    return "nicht messbar"


def _fmt_dispersion(d, digits=2, suffix=""):
    if d is None:
        return "nicht verfuegbar"
    if not d.get("computable"):
        return f"{d['median']:.{digits}f}{suffix} (n=1, Streuung nicht berechenbar — `--full` fuer mehr Laeufe)"
    return f"{d['median']:.{digits}f}{suffix} ({d['min']:.{digits}f}–{d['max']:.{digits}f}{suffix}, n={d['n']})"


def build_report_data(
    fingerprint, verdict, contradictions, variants, sanity, fix_line=None, cmd=None, confirmations=None
):
    """variants: ordered dict {label: variant_summary_dict} — see runner/session.py."""
    return {
        "device": {
            "label": fingerprint.get("device_label"),
            "platform": fingerprint.get("platform"),
            "features": fingerprint.get("features"),
            "extra": fingerprint.get("extra") or {},
            "source": fingerprint.get("source"),
        },
        "command": cmd,
        "verdict": verdict,
        "contradictions": contradictions,
        "confirmations": confirmations or [],
        "variants": variants,
        "sanity": sanity,
        "fix_line": fix_line,
    }


def render_markdown(data):
    lines = []
    dev = data["device"]
    lines.append(f"# Kleidoscope Report — {dev.get('label') or 'unbekanntes Geraet'}")
    lines.append("")
    lines.append(f"- **Plattform:** {dev.get('platform')}")
    if dev.get("source"):
        lines.append(f"- **Fingerprint-Quelle:** {dev['source']}")
    if data.get("command"):
        lines.append(f"- **Kommando:** `{' '.join(data['command'])}`")
    lines.append("")

    sanity = data["sanity"]
    if sanity.get("failed_runs"):
        lines.append(
            f"## ⚠️ ACHTUNG: {sanity['failed_runs']} von {sanity['planned_runs']} "
            "Messlaeufen sind fehlgeschlagen"
        )
        lines.append("")
        lines.append(
            "Das gemessene Kommando ist nicht in jedem Lauf erfolgreich durchgelaufen. "
            "Verdikt und Zahlen unten beruhen entsprechend NICHT auf vollstaendigen Messungen — "
            "siehe die Fehlerdetails je Variante unter A/B-Messung und die Sanity-Row."
        )
        lines.append("")

    lines.append("## ISA-Fingerabdruck")
    lines.append("")
    lines.append("| Feature | Verfuegbar |")
    lines.append("|---|---|")
    for name in FEATURE_ORDER:
        if name in dev["features"]:
            lines.append(f"| {name} | {_fmt_bool_feature(dev['features'][name])} |")
    extra = dev.get("extra") or {}
    if extra.get("sme_max_svl_b"):
        lines.append(f"| SVL | {extra['sme_max_svl_b']} Byte |")
    if extra.get("abi"):
        lines.append(f"| ABI | {extra['abi']} |")
    lines.append("")

    lines.append("## Verdikt")
    lines.append("")
    lines.append(f"**{data['verdict']}**")
    lines.append("")
    if data.get("contradictions"):
        lines.append("### Widersprueche (nicht geglaettet)")
        lines.append("")
        for c in data["contradictions"]:
            lines.append(f"- {c}")
        lines.append("")
    if data.get("confirmations"):
        lines.append("### Bestaetigungen (A/B-Ergebnis konsistent mit dem Verdikt)")
        lines.append("")
        for c in data["confirmations"]:
            lines.append(f"- {c}")
        lines.append("")
    if data.get("fix_line"):
        lines.append(f"**Behebung:** {data['fix_line']}")
        lines.append("")

    if sanity.get("runs_per_variant") == 1:
        lines.append(
            "> ⚠️ Nur 1 Lauf pro Variante (`--runs 1`, Standard fuer schnelle Ergebnisse) — "
            "Streuung ist unten mit \"n=1\" gekennzeichnet und NICHT bewertbar. "
            "Fuer eine belastbare Aussage `--full` verwenden (3 Laeufe pro Variante)."
        )
        lines.append("")

    if not data["variants"]:
        # verdict-only path (kleidoscope verdict / run_verdict_only) — no A/B
        # run happened at all, so there's nothing to tabulate or sanity-check.
        return "\n".join(lines) + "\n"

    lines.append("## A/B-Messung")
    lines.append("")
    lines.append(
        "> Werte sind Median (Min–Max, n=Laeufe) je Zelle — ein Einzelwert ohne Streuung ist bei einem "
        "Messwerkzeug nicht vertretbar. Energie ist eine Gesamtlauf-Zahl (Prefill+Decode kombiniert) — "
        "siehe README Methodik."
    )
    lines.append("")
    lines.append("| Variante | Prefill ms/Tok | Decode ms/Tok | Decode Tok/s | J/Lauf (gesamt) | J/Tok (gesamt) |")
    lines.append("|---|---|---|---|---|---|")
    for label, v in data["variants"].items():
        lines.append(
            f"| {label} "
            f"| {_fmt_dispersion(v.get('prefill_ms_per_token'), 3)} "
            f"| {_fmt_dispersion(v.get('decode_ms_per_token'), 3)} "
            f"| {_fmt_dispersion(v.get('decode_tokens_per_s'), 1)} "
            f"| {_fmt_dispersion(v.get('energy_j_total_per_run'), 3)} "
            f"| {_fmt_dispersion(v.get('j_per_token_total'), 5)} |"
        )
    lines.append("")
    for label, v in data["variants"].items():
        if v.get("energy_unavailable_reason"):
            lines.append(f"- **{label}:** Energie nicht verfuegbar ({v['energy_unavailable_reason']})")
        if v.get("failed_runs"):
            lines.append(
                f"- **{label}:** {v['failed_runs']} von {v['total_runs']} Laeufen fehlgeschlagen "
                f"— letzter Fehler: {v.get('failure_reason') or 'unbekannt'}"
            )
    lines.append("")

    lines.append("## Sanity-Row")
    lines.append("")
    s = data["sanity"]
    runs_ok = "OK" if (s["planned_runs"] == s["measured_runs"] and not s.get("failed_runs")) else "Abweichung"
    tok_ok = "OK" if (s["counted_tokens"] == s["runtime_reported_tokens"] and not s.get("failed_runs")) else "Abweichung"
    lines.append(f"- Geplante Laeufe: {s['planned_runs']} | Gemessene Laeufe: {s['measured_runs']} | {runs_ok}")
    if s.get("failed_runs"):
        lines.append(f"- Davon fehlgeschlagen: {s['failed_runs']} (siehe A/B-Messung fuer Details je Variante)")
    lines.append(
        f"- Gezaehlte Token (Kleidoscope, Prefill+Decode): {s['counted_tokens']} "
        f"| Runtime-gemeldete Token: {s['runtime_reported_tokens']} | {tok_ok}"
    )
    coverage_runs = s.get("energy_coverage_runs", 0)
    if coverage_runs:
        sampled_s = s["energy_sampled_s"]
        wall_s = s["energy_wall_s"]
        gap_pct = (1 - sampled_s / wall_s) * 100 if wall_s else 0.0
        # Chunk boundaries cost ~50-100ms of unsampled process-start time each
        # (see energy/macos.py) — 15% is a generous margin above that expected
        # cost, not a hard spec; a bigger gap signals something is actually
        # wrong (chunks failing, hanging, or too short) rather than normal
        # sampling overhead, so it's flagged instead of smoothed away.
        coverage_ok = "OK" if gap_pct <= 15 else "Abweichung"
        lines.append(
            f"- Energie-Sample-Abdeckung: {sampled_s:.1f}s erfasst | {wall_s:.1f}s Laufzeit "
            f"({gap_pct:.0f}% Luecke ueber {coverage_runs} Laeufe) | {coverage_ok}"
        )
    lines.append("")
    return "\n".join(lines) + "\n"


def render_json(data):
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"
