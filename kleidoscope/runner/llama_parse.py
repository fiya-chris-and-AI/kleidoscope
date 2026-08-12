"""Parses llama.cpp's `slot print_timing` lines (stderr, requires -lv 3 or
higher, added by the llama-cpp preset). Verified against real output from
llama.cpp build b10360 on this machine (see docs/m0_verification.md) —
not parsed from documentation, parsed from an actual run.

Example matched text (whitespace and prefix vary by version):
    prompt eval time =       1.65 ms /    46 tokens (...)
           eval time =       3.23 ms /    20 tokens (...)
          total time =       4.89 ms /    66 tokens
"""
import re

_PROMPT_EVAL_RE = re.compile(
    r"prompt eval time\s*=\s*([\d.]+)\s*ms\s*/\s*(\d+)\s*(?:tokens|runs)"
)
_EVAL_RE = re.compile(
    r"(?<!prompt )eval time\s*=\s*([\d.]+)\s*ms\s*/\s*(\d+)\s*(?:tokens|runs)"
)
_TOTAL_RE = re.compile(
    r"total time\s*=\s*([\d.]+)\s*ms\s*/\s*(\d+)\s*tokens"
)


def parse_llama_perf(text):
    """Returns a dict with prefill/decode ms+token counts, or None fields for
    whatever wasn't found — never guesses a missing value.
    """
    prompt_m = _PROMPT_EVAL_RE.search(text)
    eval_m = _EVAL_RE.search(text)
    total_m = _TOTAL_RE.search(text)

    result = {
        "prefill_ms": float(prompt_m.group(1)) if prompt_m else None,
        "prefill_tokens": int(prompt_m.group(2)) if prompt_m else None,
        "decode_ms": float(eval_m.group(1)) if eval_m else None,
        "decode_tokens": int(eval_m.group(2)) if eval_m else None,
        "runtime_total_tokens": int(total_m.group(2)) if total_m else None,
    }
    return result


def parse_from_outcome(outcome):
    """Try stderr first (where llama.cpp prints timings), fall back to stdout."""
    parsed = parse_llama_perf(outcome.stderr or "")
    if parsed["decode_tokens"] is None and outcome.stdout:
        stdout_parsed = parse_llama_perf(outcome.stdout)
        if stdout_parsed["decode_tokens"] is not None:
            return stdout_parsed
    return parsed
