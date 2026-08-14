"""Runs a command N times under different environment-variable overrides.
First run per variant is always a discarded warmup — measurement starts
from run 2. Generic: knows nothing about llama.cpp or tokens/sec, only
wall-clock time and raw stdout/stderr per run.

`device="android"` delegates execution to `adb shell` instead of running
locally — see _run_once_android. Not live-tested during this build (no
Android device connected — see docs/m0_verification.md); the local path
(device=None) IS tested against real hardware.
"""
import os
import shlex
import shutil
import subprocess
import time


class RunOutcome:
    __slots__ = ("wall_s", "returncode", "stdout", "stderr", "timed_out")

    def __init__(self, wall_s, returncode, stdout, stderr, timed_out=False):
        self.wall_s = wall_s
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.timed_out = timed_out

    @property
    def ok(self):
        """False for anything that isn't a clean, complete exit — a failed run
        must never be silently treated as a legitimate zero-token measurement.
        A crashed or timed-out run has no tokens to report, and counting it as
        a normal zero-token sample would quietly understate the real failure
        rate instead of surfacing it.
        """
        return self.returncode == 0 and not self.timed_out


def run_once(cmd, env_overrides, timeout=None, device=None):
    if device == "android":
        return _run_once_android(cmd, env_overrides, timeout=timeout)

    env = os.environ.copy()
    env.update(env_overrides)
    start = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd, env=env, capture_output=True, text=True, timeout=timeout, errors="replace"
        )
        wall_s = time.perf_counter() - start
        return RunOutcome(wall_s, proc.returncode, proc.stdout, proc.stderr)
    except subprocess.TimeoutExpired as exc:
        wall_s = time.perf_counter() - start
        stdout = exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode(errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return RunOutcome(wall_s, None, stdout, stderr + f"\n[Timeout nach {timeout}s]", timed_out=True)
    except OSError as exc:
        # Covers FileNotFoundError (no such command), PermissionError (not
        # executable), and any other launch-time OS failure — none of these
        # are a valid zero-token measurement, all must degrade visibly.
        return RunOutcome(0.0, None, "", f"[Kommando konnte nicht gestartet werden: {exc}]")


def _run_once_android(cmd, env_overrides, timeout=None):
    """Delegates the measured command to `adb shell` with env vars set inline
    (`VAR=value cmd ...`, POSIX-shell convention supported by Android's shell).
    Wall-clock is measured host-side around the whole `adb shell` round-trip,
    which includes adb's own overhead — acceptable for ms/token-scale runs,
    a real (if imperfect) source of noise Kleidoscope discloses rather than
    corrects for.
    """
    adb = shutil.which("adb")
    if not adb:
        return RunOutcome(0.0, None, "", "[adb nicht gefunden — brew install android-platform-tools]")

    env_prefix = " ".join(f"{k}={shlex.quote(v)}" for k, v in env_overrides.items())
    quoted_cmd = " ".join(shlex.quote(part) for part in cmd)
    shell_line = f"{env_prefix} {quoted_cmd}".strip()

    start = time.perf_counter()
    try:
        proc = subprocess.run(
            [adb, "shell", shell_line], capture_output=True, text=True, timeout=timeout, errors="replace"
        )
        wall_s = time.perf_counter() - start
        return RunOutcome(wall_s, proc.returncode, proc.stdout, proc.stderr)
    except subprocess.TimeoutExpired as exc:
        wall_s = time.perf_counter() - start
        stdout = exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode(errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return RunOutcome(wall_s, None, stdout, stderr + f"\n[Timeout nach {timeout}s]", timed_out=True)
    except (OSError, FileNotFoundError) as exc:
        return RunOutcome(0.0, None, "", f"[adb shell fehlgeschlagen: {exc}]")


def run_variant(cmd, env_overrides, runs, timeout=None, on_progress=None, device=None):
    """Run `cmd` `runs` times (plus one discarded warmup) under `env_overrides`."""
    outcomes = []
    total_with_warmup = runs + 1
    for i in range(total_with_warmup):
        is_warmup = i == 0
        if on_progress:
            on_progress(i, total_with_warmup, warmup=is_warmup)
        outcome = run_once(cmd, env_overrides, timeout=timeout, device=device)
        if not is_warmup:
            outcomes.append(outcome)
    return outcomes


def run_matrix(cmd, variants, runs=3, timeout=None, on_progress=None, device=None):
    """variants: list of (label, env_overrides) pairs.
    Returns an ordered dict {label: [RunOutcome, ...]} — one list per variant,
    length == `runs` (warmup already discarded).
    """
    results = {}
    for label, env_overrides in variants:
        def wrapped_progress(i, total, warmup, _label=label):
            if on_progress:
                on_progress(_label, i, total, warmup)

        results[label] = run_variant(
            cmd, env_overrides, runs, timeout=timeout, on_progress=wrapped_progress, device=device
        )
    return results
