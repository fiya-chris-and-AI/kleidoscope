"""Dispatch verification: does the optimized path really run, from three
independent pieces of evidence?

  1. Binary string scan       — is a KleidiAI marker compiled into the binary at all?
  2. Log signature             — did the run itself print CPU_KLEIDIAI (the
                                  officially documented — if thin — verification path)?
  3. A/B diff plausibility     — did toggling GGML_KLEIDIAI_SME actually change
                                  decode throughput by more than noise?

Contradictions between these three are surfaced, never smoothed over —
see project_brief.md Prinzip 1 and Messmethodik-Vertrag #3.
"""
import os
import shutil
import statistics

MARKERS = ("kleidiai",)
LOG_SIGNATURE = "CPU_KLEIDIAI"

VERDICT_USED = "genutzt"
VERDICT_AVAILABLE_UNUSED = "verfuegbar, aber ungenutzt"
VERDICT_UNAVAILABLE = "nicht verfuegbar"
VERDICT_UNKNOWN = "nicht pruefbar"


def resolve_binary_path(cmd):
    if not cmd:
        return None
    exe = cmd[0]
    if os.path.isabs(exe) or os.sep in exe:
        return exe if os.path.exists(exe) else None
    return shutil.which(exe)


def resolve_binary_path_android(cmd):
    """Resolves cmd[0] to an on-device path via `adb shell which`, then pulls
    it to a local temp file so scan_binary_for_markers can read it the same
    way as the local-execution path. Caller owns the returned temp file and
    should os.unlink() it when done. Returns None on any failure — never
    guesses a path. Not live-tested (no Android device connected during this
    build — see docs/m0_verification.md).
    """
    import subprocess
    import tempfile

    if not cmd:
        return None
    adb = shutil.which("adb")
    if not adb:
        return None

    exe = cmd[0]
    try:
        which_out = subprocess.run([adb, "shell", "which", exe], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None

    remote_path = (which_out.stdout or "").strip()
    if not remote_path:
        remote_path = exe if exe.startswith("/") else None
    if not remote_path:
        return None

    tmp = tempfile.NamedTemporaryFile(prefix="kleidoscope-android-bin-", delete=False)
    tmp.close()
    try:
        pulled = subprocess.run([adb, "pull", remote_path, tmp.name], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if pulled.returncode != 0:
        return None
    return tmp.name


def scan_binary_for_markers(binary_path):
    """Returns (found: bool|None, matched: list[str]).
    None means the binary couldn't be read — never reported as "absent".
    """
    if not binary_path:
        return None, []
    try:
        with open(binary_path, "rb") as f:
            data = f.read()
    except OSError:
        return None, []
    lowered = data.lower()
    matched = [m for m in MARKERS if m.encode() in lowered]
    return (len(matched) > 0), matched


def has_log_signature(text, signature=LOG_SIGNATURE):
    return signature.lower() in (text or "").lower()


def _decode_tps(parsed):
    if parsed.get("decode_ms") and parsed.get("decode_tokens"):
        return parsed["decode_tokens"] / (parsed["decode_ms"] / 1000.0)
    return None


def median_decode_tps(parsed_list):
    rates = [r for r in (_decode_tps(p) for p in parsed_list) if r is not None]
    return statistics.median(rates) if rates else None


def ab_diff_plausibility(with_parsed, without_parsed, threshold_pct=8.0):
    """with_parsed/without_parsed: lists of parsed dicts (from llama_parse or
    an equivalent generic parser) for the two env variants.
    """
    with_tps = median_decode_tps(with_parsed)
    without_tps = median_decode_tps(without_parsed)
    if with_tps is None or without_tps is None or without_tps == 0:
        return {"measurable": None, "delta_pct": None, "with_tps": with_tps, "without_tps": without_tps}
    delta_pct = (with_tps - without_tps) / without_tps * 100.0
    return {
        "measurable": abs(delta_pct) >= threshold_pct,
        "delta_pct": delta_pct,
        "with_tps": with_tps,
        "without_tps": without_tps,
    }


def determine_verdict(hw_feature_available, binary_has_marker, log_signature_found, ab_diff):
    """hw_feature_available: True/False/None from the F1 fingerprint (e.g. SME2).
    binary_has_marker: True/False/None from scan_binary_for_markers.
    log_signature_found: bool.
    ab_diff: dict from ab_diff_plausibility(), or None if no A/B data.

    Returns (verdict: str, contradictions: list[str]).
    """
    contradictions = []

    if binary_has_marker is None:
        return VERDICT_UNKNOWN, ["Binary konnte nicht gelesen werden — kein Belegquelle #1 verfuegbar."]

    if binary_has_marker is False:
        verdict = VERDICT_AVAILABLE_UNUSED if hw_feature_available else VERDICT_UNAVAILABLE
        if hw_feature_available is None:
            verdict = VERDICT_UNKNOWN
            contradictions.append("Hardware-Fingerabdruck kennt den Feature-Status nicht — Verdikt ohne Beleg #1x nicht abschliessend.")
        if log_signature_found:
            contradictions.append(
                f"Log meldet die Signatur '{LOG_SIGNATURE}', aber das Binary enthaelt keinen KleidiAI-Marker. "
                "Moeglich: Signatur stammt aus einer anderen Quelle im Log."
            )
        if ab_diff and ab_diff.get("measurable"):
            contradictions.append(
                f"A/B-Lauf zeigt einen messbaren Unterschied ({ab_diff['delta_pct']:+.1f}%), "
                "obwohl der Pfad laut Binary-Scan fehlt — Ursache ungeklaert, nicht geglaettet."
            )
        return verdict, contradictions

    # binary_has_marker is True
    if log_signature_found:
        return VERDICT_USED, contradictions

    if ab_diff and ab_diff.get("measurable") and (ab_diff.get("delta_pct") or 0) > 0:
        contradictions.append(
            "Log-Signatur fehlt, aber die A/B-Differenz deutet auf aktive Nutzung hin — "
            "als Widerspruch ausgewiesen, nicht aufgeloest."
        )
        return VERDICT_USED, contradictions

    contradictions.append(
        "Pfad ist im Binary vorhanden, aber weder Log-Signatur noch A/B-Differenz bestaetigen aktive Nutzung."
    )
    return VERDICT_AVAILABLE_UNUSED, contradictions
