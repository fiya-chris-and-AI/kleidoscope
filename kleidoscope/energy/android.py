"""Android energy sampling via `adb shell cat /sys/class/power_supply/battery/{current_now,voltage_now}`.

Samples on a background thread during the measured run and integrates
P(t) = I(t) * V(t) with the trapezoidal rule. No native helper is pushed to
the device (dependency-free, like the rest of Kleidoscope).

Known limitation, disclosed rather than silently absorbed: if the device is
on charge during the run, `current_now` reflects charging current, not
inference power draw, and the result would be meaningless — so this module
refuses to measure while charging rather than report a misleading Joule
value (measure, never claim).

Not live-tested with real Android hardware during this build session (no
device connected — see docs/m0_verification.md). The unavailable/degraded
path (no adb, no device, no sysfs node) is exercised by kleidoscope/probe's
Android backend, which uses the same adb plumbing and IS tested against the
"no device connected" case.
"""
import shutil
import subprocess
import threading
import time

BATTERY_PATH = "/sys/class/power_supply/battery"

UNAVAILABLE_NO_ADB = "adb nicht installiert (brew install android-platform-tools)"
UNAVAILABLE_NO_DEVICE = "kein Android-Geraet ueber adb verbunden"
UNAVAILABLE_NO_NODE = f"{BATTERY_PATH}/current_now oder voltage_now nicht lesbar (Geraet/Kernel unterstuetzt das nicht)"
UNAVAILABLE_CHARGING = "Geraet laedt gerade — current_now waere Ladestrom, nicht Verbrauch (Messung verweigert statt verfaelscht)"


def _adb(*args, timeout=10):
    adb = shutil.which("adb")
    if not adb:
        return None
    try:
        out = subprocess.run([adb, *args], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0:
        return None
    return out.stdout


def _connected_device():
    out = _adb("devices")
    if out is None:
        return False
    lines = out.splitlines()[1:]
    return any(line.strip() and line.split()[-1] == "device" for line in lines)


def _read_node(node):
    out = _adb("shell", "cat", f"{BATTERY_PATH}/{node}")
    if out is None:
        return None
    try:
        return int(out.strip())
    except ValueError:
        return None


def _is_charging():
    out = _adb("shell", "dumpsys", "battery")
    if out is None:
        return None
    for line in out.splitlines():
        stripped = line.strip().lower()
        if stripped.startswith("ac powered") or stripped.startswith("usb powered") or stripped.startswith("wireless powered"):
            if stripped.endswith("true"):
                return True
    return False


def energy_sampling_available():
    if shutil.which("adb") is None:
        return False, UNAVAILABLE_NO_ADB
    if not _connected_device():
        return False, UNAVAILABLE_NO_DEVICE
    if _read_node("current_now") is None or _read_node("voltage_now") is None:
        return False, UNAVAILABLE_NO_NODE
    if _is_charging():
        return False, UNAVAILABLE_CHARGING
    return True, None


def measure_energy_j(run_fn, sample_interval_s=0.3):
    """run_fn: zero-arg callable performing the measured work.
    Returns (result, joules_or_None, unavailable_reason_or_None, coverage).
    coverage is always None here — sampling runs continuously on one
    thread for the whole call (no chunk gaps to report), unlike the macOS
    backend's finite-chunk design (see energy/macos.py).
    """
    available, reason = energy_sampling_available()
    if not available:
        return run_fn(), None, reason, None

    samples = []
    stop_event = threading.Event()

    def sampler():
        while not stop_event.is_set():
            t = time.perf_counter()
            current_ua = _read_node("current_now")
            voltage_uv = _read_node("voltage_now")
            if current_ua is not None and voltage_uv is not None:
                amps = abs(current_ua) / 1_000_000.0
                volts = voltage_uv / 1_000_000.0
                samples.append((t, amps * volts))
            time.sleep(sample_interval_s)

    thread = threading.Thread(target=sampler, daemon=True)
    thread.start()
    try:
        result = run_fn()
    finally:
        stop_event.set()
        thread.join(timeout=sample_interval_s * 2 + 2)

    if len(samples) < 2:
        return result, None, "zu wenige Power-Samples waehrend des Laufs (Lauf kuerzer als das Sample-Intervall)", None

    joules = 0.0
    for (t0, p0), (t1, p1) in zip(samples, samples[1:]):
        joules += (p0 + p1) / 2.0 * (t1 - t0)

    return result, joules, None, None
