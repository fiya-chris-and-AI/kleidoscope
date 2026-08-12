"""Runs a command N times under different environment-variable overrides.
First run per variant is always a discarded warmup — measurement starts
from run 2. Generic: knows nothing about llama.cpp or tokens/sec, only
wall-clock time and raw stdout/stderr per run.
"""
import os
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


def run_once(cmd, env_overrides, timeout=None):
    env = os.environ.copy()
    env.update(env_overrides)
    start = time.perf_counter()
    try:
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout)
        wall_s = time.perf_counter() - start
        return RunOutcome(wall_s, proc.returncode, proc.stdout, proc.stderr)
    except subprocess.TimeoutExpired as exc:
        wall_s = time.perf_counter() - start
        stdout = exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode(errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return RunOutcome(wall_s, None, stdout, stderr + f"\n[Timeout nach {timeout}s]", timed_out=True)
    except FileNotFoundError as exc:
        return RunOutcome(0.0, None, "", f"[Kommando nicht gefunden: {exc}]")


def run_variant(cmd, env_overrides, runs, timeout=None, on_progress=None):
    """Run `cmd` `runs` times (plus one discarded warmup) under `env_overrides`."""
    outcomes = []
    total_with_warmup = runs + 1
    for i in range(total_with_warmup):
        is_warmup = i == 0
        if on_progress:
            on_progress(i, total_with_warmup, warmup=is_warmup)
        outcome = run_once(cmd, env_overrides, timeout=timeout)
        if not is_warmup:
            outcomes.append(outcome)
    return outcomes


def run_matrix(cmd, variants, runs=3, timeout=None, on_progress=None):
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
            cmd, env_overrides, runs, timeout=timeout, on_progress=wrapped_progress
        )
    return results
