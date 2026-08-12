"""Linux/Arm64 ISA fingerprint via getauxval(AT_HWCAP/AT_HWCAP2).

Bit positions are from the Linux kernel uapi header
arch/arm64/include/uapi/asm/hwcap.h (mainline, current as of kernel 6.x).
Not verified on real hardware during this build (build machine is macOS) —
cross-check against `cat /proc/cpuinfo` Features line if results look wrong.
"""
import ctypes
import ctypes.util
import platform

AT_HWCAP = 16
AT_HWCAP2 = 26

HWCAP_ASIMDDP = 1 << 20  # DotProd
HWCAP_ASIMDHP = 1 << 10  # FP16 (half-precision arithmetic)

HWCAP2_I8MM = 1 << 13
HWCAP2_BF16 = 1 << 14
HWCAP2_SME = 1 << 23
HWCAP2_SME2 = 1 << 37
HWCAP2_SME2P1 = 1 << 38


def _getauxval(at_type):
    libc_name = ctypes.util.find_library("c")
    if not libc_name:
        return None
    try:
        libc = ctypes.CDLL(libc_name, use_errno=True)
    except OSError:
        return None
    if not hasattr(libc, "getauxval"):
        return None
    libc.getauxval.restype = ctypes.c_ulong
    libc.getauxval.argtypes = [ctypes.c_ulong]
    try:
        return libc.getauxval(at_type)
    except Exception:
        return None


def _cpuinfo_text():
    try:
        with open("/proc/cpuinfo") as f:
            return f.read()
    except OSError:
        return ""


def _cpuinfo_feature_tokens(text):
    for line in text.splitlines():
        if line.lower().startswith("features"):
            return set(line.split(":", 1)[1].split())
    return None  # no Features line at all — cpuinfo unreadable/unusual


def _model_name(text):
    for line in text.splitlines():
        low = line.lower()
        if low.startswith("model name") or low.startswith("hardware"):
            return line.split(":", 1)[1].strip()
    return platform.machine() or "unbekanntes Arm64-Geraet"


def probe_linux():
    hwcap = _getauxval(AT_HWCAP)
    hwcap2 = _getauxval(AT_HWCAP2)
    cpuinfo_text = _cpuinfo_text()

    if hwcap is not None and hwcap2 is not None:
        features = {
            "SME": bool(hwcap2 & HWCAP2_SME),
            "SME2": bool(hwcap2 & HWCAP2_SME2),
            "SME2p1": bool(hwcap2 & HWCAP2_SME2P1),
            "I8MM": bool(hwcap2 & HWCAP2_I8MM),
            "DotProd": bool(hwcap & HWCAP_ASIMDDP),
            "BF16": bool(hwcap2 & HWCAP2_BF16),
            "FP16": bool(hwcap & HWCAP_ASIMDHP),
        }
        source = "getauxval(AT_HWCAP/AT_HWCAP2)"
    else:
        tokens = _cpuinfo_feature_tokens(cpuinfo_text)
        if tokens is None:
            features = {name: None for name in ("SME", "SME2", "I8MM", "DotProd", "BF16", "FP16")}
            source = None
        else:
            features = {
                "SME": "sme" in tokens,
                "SME2": "sme2" in tokens,
                "I8MM": "i8mm" in tokens,
                "DotProd": "asimddp" in tokens,
                "BF16": "bf16" in tokens,
                "FP16": ("fphp" in tokens) or ("asimdhp" in tokens),
            }
            source = "/proc/cpuinfo Features (Fallback — getauxval nicht verfuegbar)"

    return {
        "platform": "linux",
        "device_label": _model_name(cpuinfo_text),
        "features": features,
        "extra": {},
        "source": source,
    }
