"""Android ISA fingerprint via `adb shell cat /proc/cpuinfo`.

No native helper is pushed to the device (Kleidoscope stays dependency-free —
see Dealbreaker "keine eigenen SME2-Kernel" / "no extra toolchains"), so this
is read-only string parsing of the kernel-reported Features line. A midrange
Android device's kernel is very unlikely to expose "sme"/"sme2" tokens at
all, which is exactly the expected negative result for the demo's second
data point.
"""
import shutil
import subprocess

FEATURE_NAMES = ("SME", "SME2", "I8MM", "DotProd", "BF16", "FP16")


def _adb(*args, timeout=10):
    adb = shutil.which("adb")
    if not adb:
        return None
    try:
        out = subprocess.run(
            [adb, *args], capture_output=True, text=True, timeout=timeout
        )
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


def _unavailable(reason):
    return {
        "platform": "android",
        "device_label": None,
        "features": {name: None for name in FEATURE_NAMES},
        "extra": {},
        "source": None,
        "unavailable_reason": reason,
    }


def probe_android():
    if shutil.which("adb") is None:
        return _unavailable("adb nicht installiert (brew install android-platform-tools)")

    if not _connected_device():
        return _unavailable(
            "kein Android-Geraet ueber adb verbunden "
            "(USB-Debugging aktivieren, Kabel pruefen, `adb devices`)"
        )

    cpuinfo = _adb("shell", "cat", "/proc/cpuinfo") or ""

    tokens = None
    model = None
    for line in cpuinfo.splitlines():
        low = line.lower()
        if low.startswith("features"):
            tokens = set(line.split(":", 1)[1].split())
        if low.startswith("hardware") and model is None:
            model = line.split(":", 1)[1].strip()

    if not model:
        model = (_adb("shell", "getprop", "ro.product.model") or "").strip() or None

    if tokens is None:
        return _unavailable("/proc/cpuinfo auf dem Geraet ohne lesbare Features-Zeile")

    features = {
        "SME": "sme" in tokens,
        "SME2": "sme2" in tokens,
        "I8MM": "i8mm" in tokens,
        "DotProd": "asimddp" in tokens,
        "BF16": "bf16" in tokens,
        "FP16": ("fphp" in tokens) or ("asimdhp" in tokens),
    }

    abi = (_adb("shell", "getprop", "ro.product.cpu.abi") or "").strip()

    return {
        "platform": "android",
        "device_label": model or "unbekanntes Android-Geraet",
        "features": features,
        "extra": {"abi": abi} if abi else {},
        "source": "adb shell /proc/cpuinfo",
    }
