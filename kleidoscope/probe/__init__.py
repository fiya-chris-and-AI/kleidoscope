"""ISA feature fingerprinting. Dispatches to the right platform backend and
returns a uniform fingerprint dict — never guesses a feature it can't measure.

A feature value is one of:
  True   — measured present
  False  — measured absent
  None   — not measurable on this platform/kernel (never reported as False)
"""
import platform

from kleidoscope.probe.macos import probe_macos
from kleidoscope.probe.linux import probe_linux
from kleidoscope.probe.android import probe_android

FEATURE_NAMES = ("SME", "SME2", "I8MM", "DotProd", "BF16", "FP16")


def probe(device=None):
    """Return a fingerprint dict for the current machine, or a remote Android device."""
    if device == "android":
        return probe_android()

    system = platform.system()
    if system == "Darwin":
        return probe_macos()
    if system == "Linux":
        return probe_linux()

    raise RuntimeError(
        f"Kleidoscope unterstuetzt {system} nicht direkt. "
        f"Fuer Android-Geraete: --device android."
    )
