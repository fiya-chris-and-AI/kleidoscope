"""Dispatch verification: does the optimized path really run, from three
independent pieces of evidence?

  1. Binary string scan       — is a KleidiAI marker compiled into the binary at all?
  2. Log signature             — did the run itself print CPU_KLEIDIAI (the
                                  officially documented — if thin — verification path)?
  3. A/B diff plausibility     — did toggling GGML_KLEIDIAI_SME actually change
                                  decode throughput by more than noise?

Contradictions between these three are surfaced, never smoothed over: this
tool's entire value is that its verdict can be checked against the raw
evidence, so silently picking a winner among conflicting signals would
defeat the point of measuring at all.
"""
import os
import shutil
import statistics
import subprocess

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


def _linked_library_paths(binary_path):
    """Best-effort discovery of a binary's dynamically linked libraries, so
    the marker scan doesn't miss code that lives in a shared library rather
    than the main executable. Confirmed necessary on this machine: a
    from-source llama.cpp build with -DGGML_CPU_KLEIDIAI=ON puts every
    KleidiAI symbol in libggml-cpu.dylib — the llama-cli executable itself
    has zero KleidiAI strings. Scanning only the main executable would
    therefore report "no KleidiAI" on a binary that actually has it
    compiled in. Returns [] on any failure; never raises, never blocks a
    verdict on tool availability.
    """
    otool = shutil.which("otool")
    if otool:
        try:
            out = subprocess.run([otool, "-L", binary_path], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return []
        if out.returncode != 0:
            return []
        bin_dir = os.path.dirname(os.path.abspath(binary_path))
        paths = []
        for line in out.stdout.splitlines()[1:]:  # first line is the binary's own install name
            token = line.strip().split(" (")[0].strip()
            if not token:
                continue
            # @rpath/@loader_path/@executable_path aren't literal filesystem
            # paths — resolving the full LC_RPATH chain is real work this
            # doesn't need; a local CMake build's dylibs sit next to the
            # executable in practice, which is the case that actually
            # matters here (see docstring). Falls through to "unreadable,
            # skip" via _scan_one if this guess is wrong.
            if token.startswith(("@rpath/", "@loader_path/", "@executable_path/")):
                token = os.path.join(bin_dir, os.path.basename(token))
            paths.append(token)
        return paths

    ldd = shutil.which("ldd")
    if ldd:
        try:
            out = subprocess.run([ldd, binary_path], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return []
        if out.returncode != 0:
            return []
        paths = []
        for line in out.stdout.splitlines():
            if "=>" in line:
                candidate = line.split("=>", 1)[1].strip().split(" (")[0].strip()
                if candidate:
                    paths.append(candidate)
        return paths

    return []


def scan_binary_for_markers(binary_path):
    """Returns (found: bool|None, matched: list[str]).
    None means neither the binary nor any of its linked libraries could be
    read at all — never reported as "absent". Scans the binary itself AND
    its dynamically linked libraries (best effort, see
    _linked_library_paths) — a marker can live entirely in a shared library.
    """
    if not binary_path:
        return None, []

    def _scan_one(path):
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            return None  # unreadable, distinct from "readable, no match"
        lowered = data.lower()
        return [m for m in MARKERS if m.encode() in lowered]

    any_readable = False
    all_matched = []

    main_matched = _scan_one(binary_path)
    if main_matched is not None:
        any_readable = True
        all_matched.extend(main_matched)

    if not all_matched:
        for lib_path in _linked_library_paths(binary_path):
            lib_matched = _scan_one(lib_path)
            if lib_matched is not None:
                any_readable = True
                if lib_matched:
                    all_matched.extend(lib_matched)
                    break

    if not any_readable:
        return None, []
    return (len(all_matched) > 0), all_matched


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
    non-significance-tested) difference. Flagging every nonzero delta
    between two medians as a "contradiction" would report run-to-run noise
    as a finding on almost every invocation at this sample size.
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
        "threshold_pct": threshold_pct,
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
            elif diff["ranges_overlap"] is False:
                confirmations.append(
                    f"{label}: Streuungen getrennt, aber die Differenz ({diff['delta_pct']:+.1f}%) liegt unter "
                    f"der Schwelle von {diff['threshold_pct']:.0f}%, ab der wir bei n={diff['n_with']}/"
                    f"{diff['n_without']} von einem belastbaren Unterschied sprechen — der Umschalter zeigt hier "
                    "keinen belastbaren Effekt."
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


VERDICT_BINARY_DIFFERENCE = "KleidiAI-Binary zeigt einen echten Unterschied"
VERDICT_BINARY_NO_DIFFERENCE = "kein messbarer Unterschied trotz kompiliertem KleidiAI-Pfad"
VERDICT_BINARY_PREMISE_BROKEN = "Vergleichsvoraussetzung nicht erfuellt"


def _direction_word(label, delta_pct):
    """"schneller"/"langsamer" (faster/slower) is a lie for an energy metric
    — a lower J/Tok is more efficient, not faster. Direction wording must
    match what the metric actually measures.
    """
    if "J/Tok" in label or "J/Lauf" in label:
        return "sparsamer" if delta_pct < 0 else "verbrauchsintensiver"
    return "schneller" if delta_pct < 0 else "langsamer"


def binary_compare_verdict(stock_has_marker, kleidiai_has_marker, metric_diffs):
    """For a stock-binary-vs-KleidiAI-binary comparison — not an env-var
    toggle on one binary (see determine_verdict), so there's no single
    dispatch True/False question the same way. Both binaries' marker status
    is verified up front (not assumed) — comparing GGML_KLEIDIAI_SME=0/1 on
    a binary that has no KleidiAI code either way measures nothing against
    nothing, exactly the mistake this function's caller exists to avoid.

    Returns (verdict, contradictions, confirmations) — same shape as
    determine_verdict() so report/generator.py needs no special case.
    "Contradictions" here means the comparison's premise itself is broken
    (wrong marker status found); a genuine measured speedup is the expected,
    sought-after result and goes under "confirmations," not
    "contradictions" — it isn't evidence conflicting with anything.
    """
    contradictions = []
    confirmations = []

    if stock_has_marker is not False or kleidiai_has_marker is not True:
        contradictions.append(
            f"Vergleichsvoraussetzung nicht bestaetigt: Stock-Binary-Marker={stock_has_marker}, "
            f"KleidiAI-Binary-Marker={kleidiai_has_marker} (erwartet: False / True). Der folgende "
            "A/B-Vergleich misst dann nicht, was der Name verspricht — Binary-Scan pruefen."
        )
        return VERDICT_BINARY_PREMISE_BROKEN, contradictions, confirmations

    any_real = False
    for label, diff in (metric_diffs or {}).items():
        if not diff.get("computable"):
            confirmations.append(f"{label}: nicht auswertbar ({diff.get('reason', 'keine Daten')}).")
            continue
        if diff.get("ranges_overlap") is None:
            confirmations.append(
                f"{label}: Streuung nicht bewertbar (n={diff['n_with']}/{diff['n_without']} pro Variante) "
                "— fuer eine belastbare Aussage `--full` verwenden."
            )
        elif diff["real_difference"]:
            any_real = True
            direction = _direction_word(label, diff["delta_pct"])
            confirmations.append(
                f"{label}: echter Unterschied gemessen — KleidiAI-Binary {direction} "
                f"({diff['delta_pct']:+.1f}%, Streuungen ueberlappen NICHT, n={diff['n_with']}/{diff['n_without']})."
            )
        elif diff.get("ranges_overlap") is False:
            confirmations.append(
                f"{label}: Streuungen getrennt, aber die Differenz ({diff['delta_pct']:+.1f}%) liegt unter "
                f"der Schwelle von {diff['threshold_pct']:.0f}%, ab der wir bei n={diff['n_with']}/"
                f"{diff['n_without']} von einem belastbaren Unterschied sprechen."
            )
        else:
            confirmations.append(
                f"{label}: kein messbarer Unterschied (Streuungen ueberlappen, "
                f"n={diff['n_with']}/{diff['n_without']}) — der kompilierte Pfad zeigt bei dieser Metrik "
                "keine Wirkung."
            )

    verdict = VERDICT_BINARY_DIFFERENCE if any_real else VERDICT_BINARY_NO_DIFFERENCE
    return verdict, contradictions, confirmations
