"""macOS energy sampling via `powermetrics --samplers cpu_power`.

Requires root. Degrades visibly (never crashes, never estimates) when sudo
isn't available non-interactively — this is the expected path for most runs
unless the operator has already cached credentials with `sudo -v`.

Not live-tested with real root access during this build session (no
interactive password entry available to the build agent) — the
non-interactive-sudo branch below IS tested (confirmed to correctly report
unavailable). The sampling branch is implemented per the documented
`powermetrics` output format and should be smoke-tested once by the human
operator (`sudo -v && python3 -m kleidoscope run ...`) before relying on it
for the demo — see docs/m0_verification.md for the verification log this
project keeps.
"""
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time

_POWER_LINE_RE = re.compile(r"^CPU Power:\s*([\d.]+)\s*mW", re.MULTILINE)
_COMBINED_POWER_RE = re.compile(
    r"^Combined Power \(CPU \+ GPU \+ ANE\):\s*([\d.]+)\s*mW", re.MULTILINE
)

UNAVAILABLE_NO_BINARY = "powermetrics nicht gefunden (nur macOS)"
UNAVAILABLE_NO_SUDO = "nicht verfuegbar (kein sudo — vorher `sudo -v` ausfuehren)"
UNAVAILABLE_NO_SAMPLES = "powermetrics lieferte keine auswertbaren Power-Samples"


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


def measure_energy_j(run_fn):
    """run_fn: zero-arg callable performing the measured work, returning an
    object with a `.wall_s` attribute (seconds).

    Returns (result, joules_or_None, unavailable_reason_or_None).
    joules is None exactly when unavailable_reason is set — never a guess.
    """
    available, reason = energy_sampling_available()
    if not available:
        return run_fn(), None, reason

    tmp = tempfile.NamedTemporaryFile(prefix="kleidoscope-pm-", suffix=".txt", delete=False)
    tmp.close()

    proc = subprocess.Popen(
        ["sudo", "-n", "powermetrics", "--samplers", "cpu_power", "-i", "200", "-n", "0", "-o", tmp.name],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    time.sleep(0.3)  # let sampling warm up before the measured run starts

    try:
        result = run_fn()
    finally:
        proc.send_signal(signal.SIGTERM)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

    try:
        with open(tmp.name, errors="replace") as f:
            text = f.read()
    except OSError:
        text = ""
    finally:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass

    powers_mw = [float(m) for m in _POWER_LINE_RE.findall(text)]
    if not powers_mw:
        powers_mw = [float(m) for m in _COMBINED_POWER_RE.findall(text)]
    if not powers_mw:
        return result, None, UNAVAILABLE_NO_SAMPLES

    avg_mw = sum(powers_mw) / len(powers_mw)
    joules = (avg_mw / 1000.0) * result.wall_s
    return result, joules, None
