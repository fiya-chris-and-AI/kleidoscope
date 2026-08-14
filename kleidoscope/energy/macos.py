"""macOS energy sampling via `powermetrics --samplers cpu_power`.

Requires root. Degrades visibly (never crashes, never estimates) when sudo
isn't available non-interactively — this is the expected path for most runs
unless the operator has already cached credentials with `sudo -v`.

Sampling design note: the obvious approach — one `powermetrics -n 0`
(run-until-killed) process, killed when the measured work finishes — is
measured to lose ALL samples on every kill, regardless of signal (SIGTERM
and SIGINT, sent to `sudo` and to the powermetrics child directly, all four
tested and all four flushed 0 bytes of sample data). `-n 0` buffers to its
`-o` file and only flushes on a clean, self-initiated exit. So this module
instead runs finite chunks (`-i 200`, doubling in length) back-to-back on a
background thread: each chunk exits and flushes on its own, and the regexes
run once over the concatenation of every completed chunk. See
docs/m0_verification.md for the measurement table that established this,
and the chunk-loss/discard behavior documented on `_sample_chunks` below.

Chunk sizing (see `_next_chunk_samples`): every completed chunk costs a
fixed ~0.8s of unsampled process-start overhead (measured live — see
docs/m0_verification.md), and the chunk in flight when the measured work
ends is discarded whole (never killed-and-parsed — that reproduces the
bug above). For a fixed chunk length T, both costs matter: too short and
the per-chunk overhead dominates; too long and the average discarded tail
grows with it. There's no single T that's good for both a 2-second run
and a 2-minute run, and this module has no a-priori estimate of run
length to size around. So chunk length doubles each round (1s, 2s, 4s,
5s, 5s, ...capped at 5s): short runs get the same fine-grained ~1s
coverage as a fixed small chunk (no regression), while runs that keep
going quickly amortize the per-chunk overhead down instead of paying it
at a fixed, possibly-too-fine granularity for their whole length. The
resulting coverage improvement is modeled arithmetic, not yet a live
measurement — see docs/m0_verification.md for the worked example and the
open line waiting for the next real `sudo` run's actual number.
"""
import os
import re
import shutil
import subprocess
import tempfile
import threading

_POWER_LINE_RE = re.compile(r"^CPU Power:\s*([\d.]+)\s*mW", re.MULTILINE)
_COMBINED_POWER_RE = re.compile(
    r"^Combined Power \(CPU \+ GPU \+ ANE\):\s*([\d.]+)\s*mW", re.MULTILINE
)

UNAVAILABLE_NO_BINARY = "powermetrics nicht gefunden (nur macOS)"
UNAVAILABLE_NO_SUDO = "nicht verfuegbar (kein sudo — vorher `sudo -v` ausfuehren)"
UNAVAILABLE_NO_SAMPLES = "powermetrics lieferte keine auswertbaren Power-Samples"

_CHUNK_INTERVAL_MS = 200
_MIN_CHUNK_SAMPLES = 5   # 1s — matches the original fixed chunk size
_MAX_CHUNK_SAMPLES = 25  # 5s cap — bounds the worst-case discarded tail


def _next_chunk_samples(prev_samples):
    if prev_samples is None:
        return _MIN_CHUNK_SAMPLES
    return min(prev_samples * 2, _MAX_CHUNK_SAMPLES)


def sudo_noninteractive_available():
    if shutil.which("sudo") is None:
        return False
    try:
        result = subprocess.run(["sudo", "-n", "true"], capture_output=True, timeout=5)
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def energy_sampling_available():
    if shutil.which("powermetrics") is None:
        return False, UNAVAILABLE_NO_BINARY
    if not sudo_noninteractive_available():
        return False, UNAVAILABLE_NO_SUDO
    return True, None


def _run_one_chunk(chunk_samples):
    """Runs a single self-terminating powermetrics chunk and returns its
    flushed text, or "" if the chunk failed/hung (caller treats that chunk
    as contributing no samples, never as a reason to guess)."""
    tmp = tempfile.NamedTemporaryFile(prefix="kleidoscope-pm-", suffix=".txt", delete=False)
    tmp.close()
    try:
        subprocess.run(
            [
                "sudo", "-n", "powermetrics",
                "--samplers", "cpu_power",
                "-i", str(_CHUNK_INTERVAL_MS),
                "-n", str(chunk_samples),
                "-o", tmp.name,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=(chunk_samples * _CHUNK_INTERVAL_MS / 1000.0) + 5,
        )
        with open(tmp.name, errors="replace") as f:
            return f.read()
    except (OSError, subprocess.TimeoutExpired):
        return ""
    finally:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass


def _sample_chunks(buffer, stop_event):
    """Background-thread body: loops finite, doubling-length powermetrics
    chunks and appends each one's flushed text to `buffer` as it completes
    (see `_next_chunk_samples` for the doubling rationale). Checks
    `stop_event` only between chunks, never during one — a chunk in flight
    is always let to finish naturally (never killed, which is exactly the
    behavior that loses all its samples). Once `stop_event` is set (the
    measured work has finished), the chunk that was in flight at that
    moment is discarded instead of appended: it was sampling time outside
    the measurement window, not a chunk to kill-and-parse.
    """
    chunk_samples = None
    while not stop_event.is_set():
        chunk_samples = _next_chunk_samples(chunk_samples)
        text = _run_one_chunk(chunk_samples)
        if stop_event.is_set():
            break
        if text:
            buffer.append(text)


def measure_energy_j(run_fn):
    """run_fn: zero-arg callable performing the measured work, returning an
    object with a `.wall_s` attribute (seconds).

    Returns (result, joules_or_None, unavailable_reason_or_None, coverage).
    joules is None exactly when unavailable_reason is set — never a guess.

    coverage is {"samples": int, "sampled_s": float, "wall_s": float}
    describing how much of run_fn's wall-clock time actually fell inside a
    completed, flushed chunk (chunk boundaries cost ~50-100ms of
    unsampled process-start time each, and the in-flight chunk at
    stop time is discarded entirely — see _sample_chunks). coverage is
    None only when sampling was never attempted (the unavailable path).
    A caller that cares about the sampling gap compares sampled_s to
    wall_s itself; this module reports the raw numbers rather than judging
    what counts as an acceptable gap.
    """
    available, reason = energy_sampling_available()
    if not available:
        return run_fn(), None, reason, None

    buffer = []
    stop_event = threading.Event()
    thread = threading.Thread(target=_sample_chunks, args=(buffer, stop_event), daemon=True)
    thread.start()

    try:
        result = run_fn()
    finally:
        stop_event.set()
        # Margin covers the largest possible in-flight chunk (_MAX_CHUNK_SAMPLES)
        # finishing naturally before it gets discarded.
        thread.join(timeout=(_MAX_CHUNK_SAMPLES * _CHUNK_INTERVAL_MS / 1000.0) + 10)

    text = "".join(buffer)
    powers_mw = [float(m) for m in _POWER_LINE_RE.findall(text)]
    if not powers_mw:
        powers_mw = [float(m) for m in _COMBINED_POWER_RE.findall(text)]
    if not powers_mw:
        return result, None, UNAVAILABLE_NO_SAMPLES, None

    avg_mw = sum(powers_mw) / len(powers_mw)
    joules = (avg_mw / 1000.0) * result.wall_s
    coverage = {
        "samples": len(powers_mw),
        "sampled_s": len(powers_mw) * (_CHUNK_INTERVAL_MS / 1000.0),
        "wall_s": result.wall_s,
    }
    return result, joules, None, coverage
