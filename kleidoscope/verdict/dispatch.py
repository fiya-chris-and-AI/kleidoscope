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


def dispersion(values):
    """min/median/max over per-run values. A point estimate from n≤3 runs
    without a spread figure next to it is not defensible for a measurement
    tool — every metric this feeds must carry this alongside it, never just
    the median alone.

    Returns None for an empty list; for n=1, min/max are None and
    `computable` is False — a single run cannot show its own spread, and the
    report must say so explicitly rather than silently print one number that
    looks like every other (dispersion-backed) number in the same table.
    """
    if not values:
        return None
    if len(values) == 1:
        return {"n": 1, "median": values[0], "min": None, "max": None, "computable": False}
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    median = ordered[mid] if n % 2 else (ordered[mid - 1] + ordered[mid]) / 2.0
    return {"n": n, "median": median, "min": ordered[0], "max": ordered[-1], "computable": True}


def ab_diff_for_metric(with_values, without_values, threshold_pct=8.0):
    """Compares one metric's per-run values between the two A/B variants
    using median + range-overlap — NOT a percentage-of-medians threshold
    alone. With n≤3 samples, two medians can differ by 20%+ purely from
    run-to-run noise; only a difference where the two variants' observed
    ranges don't even overlap is treated as a real (if still small-n,
    non-significance-tested) difference. This directly replaces an earlier
    version of this function that flagged noise as a "contradiction" without
    checking dispersion at all — see revision_log.md Round 2.
    """
    if not with_values or not without_values:
        return {"computable": False, "reason": "keine geparsten Werte fuer eine oder beide Varianten"}

    with_median = statistics.median(with_values)
    without_median = statistics.median(without_values)
    delta_pct = ((with_median - without_median) / without_median * 100.0) if without_median else None

    ranges_overlap = None
    if len(with_values) >= 2 and len(without_values) >= 2:
        lo = max(min(with_values), min(without_values))
        hi = min(max(with_values), max(without_values))
        ranges_overlap = lo <= hi

    real_difference = (
        ranges_overlap is False and delta_pct is not None and abs(delta_pct) >= threshold_pct
    )

    return {
        "computable": True,
        "with_median": with_median,
        "without_median": without_median,
        "delta_pct": delta_pct,
        "n_with": len(with_values),
        "n_without": len(without_values),
        "ranges_overlap": ranges_overlap,
        "real_difference": real_difference,
    }


def determine_verdict(hw_feature_available, binary_has_marker, log_signature_found, metric_diffs):
    """hw_feature_available: True/False/None from the F1 fingerprint (e.g. SME2).
    binary_has_marker: True/False/None from scan_binary_for_markers.
    log_signature_found: bool.
    metric_diffs: dict[str, dict] — metric label -> result of ab_diff_for_metric(),
        e.g. {"Prefill ms/Tok": {...}, "Decode ms/Tok": {...}}.

    Returns (verdict: str, contradictions: list[str], confirmations: list[str]).
    A "contradiction" is evidence that conflicts with the verdict and is left
    unresolved. A "confirmation" is a null A/B result that's CONSISTENT with
    the verdict (e.g. "no code path in the binary" + "no measurable A/B
    difference" agree with each other) — it must not be reported as a
    contradiction just because two medians differ by more than X%.
    """
    contradictions = []
    confirmations = []

    if binary_has_marker is None:
        return VERDICT_UNKNOWN, ["Binary konnte nicht gelesen werden — kein Belegquelle #1 verfuegbar."], confirmations

    def _fold_metric_diffs(direction_note):
        for label, diff in (metric_diffs or {}).items():
            if not diff.get("computable"):
                continue
            if diff.get("ranges_overlap") is None:
                confirmations.append(
                    f"{label}: Streuung nicht bewertbar (n={diff['n_with']}/{diff['n_without']} Lauf/Laeufe pro "
                    "Variante) — fuer eine belastbare Aussage `--full` verwenden (mehr Laeufe pro Variante)."
                )
            elif diff["real_difference"]:
                contradictions.append(
                    f"A/B-Lauf zeigt einen Unterschied bei {label} ({diff['delta_pct']:+.1f}%, Streuungen "
                    f"ueberlappen NICHT, n={diff['n_with']}/{diff['n_without']}), {direction_note} "
                    "— Ursache ungeklaert, nicht geglaettet."
                )
            else:
                confirmations.append(
                    f"{label}: kein messbarer Unterschied zwischen den Varianten (Streuungen ueberlappen, "
                    f"n={diff['n_with']}/{diff['n_without']}) — der Umschalter ist bei dieser Metrik nachweislich "
                    "wirkungslos."
                )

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
        _fold_metric_diffs("obwohl der Pfad laut Binary-Scan fehlt")
        return verdict, contradictions, confirmations

    # binary_has_marker is True
    if log_signature_found:
        return VERDICT_USED, contradictions, confirmations

    any_real_diff = any(
        d.get("computable") and d.get("real_difference") and (d.get("delta_pct") or 0) > 0
        for d in (metric_diffs or {}).values()
    )
    if any_real_diff:
        contradictions.append(
            "Log-Signatur fehlt, aber eine A/B-Differenz (Streuungen ueberlappen nicht) deutet auf aktive Nutzung hin — "
            "als Widerspruch ausgewiesen, nicht aufgeloest."
        )
        return VERDICT_USED, contradictions, confirmations

    _fold_metric_diffs("obwohl der Pfad laut Binary-Scan vorhanden ist")
    if not confirmations and not contradictions:
        contradictions.append(
            "Pfad ist im Binary vorhanden, aber weder Log-Signatur noch A/B-Differenz bestaetigen aktive Nutzung."
        )
    return VERDICT_AVAILABLE_UNUSED, contradictions, confirmations
