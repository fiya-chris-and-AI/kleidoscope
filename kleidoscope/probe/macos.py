"""macOS ISA fingerprint via sysctl. Verified against real hardware output
(Apple M4, macOS Darwin 25.4.0) during M0 — see docs/m0_verification.md.
"""
import subprocess

SYSCTL_KEYS = {
    "SME": "hw.optional.arm.FEAT_SME",
    "SME2": "hw.optional.arm.FEAT_SME2",
    "SME2p1": "hw.optional.arm.FEAT_SME2p1",
    "I8MM": "hw.optional.arm.FEAT_I8MM",
    "DotProd": "hw.optional.arm.FEAT_DotProd",
    "BF16": "hw.optional.arm.FEAT_BF16",
    "FP16": "hw.optional.arm.FEAT_FP16",
}


def _sysctl(key):
    try:
        out = subprocess.run(
            ["sysctl", "-n", key], capture_output=True, text=True, timeout=5
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0:
        return None
    return out.stdout.strip()


def probe_macos():
    features = {}
    for name, key in SYSCTL_KEYS.items():
        raw = _sysctl(key)
        features[name] = None if raw is None else (raw == "1")

    svl_raw = _sysctl("hw.optional.arm.sme_max_svl_b")
    svl = int(svl_raw) if svl_raw and svl_raw.isdigit() else None

    brand = _sysctl("machdep.cpu.brand_string") or "unbekannter Apple-Chip"

    return {
        "platform": "macos",
        "device_label": brand,
        "features": features,
        "extra": {"sme_max_svl_b": svl},
        "source": "sysctl",
    }
