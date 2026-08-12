"""Preset `llama-cpp`: knows how to build a CPU-forced, perf-instrumented
llama-cli invocation and what env-matrix answers the KleidiAI/SME2 question.

Verified interactively against a real llama-cli (build b10360) on this
machine — see docs/m0_verification.md. The specific flags
(--single-turn, --simple-io, --perf, -lv 3) were needed to get a clean,
non-interactive run with parseable timing output; without them llama-cli's
newer chat-REPL defaults hang waiting on stdin.
"""
import glob
import os

DEFAULT_PROMPT = "Explain in a few sentences what makes Arm's CPU architecture different from x86."
DEFAULT_NUM_PREDICT = 200

ENV_MATRIX = [
    ("ohne KleidiAI-Umschalter (GGML_KLEIDIAI_SME=0)", {"GGML_KLEIDIAI_SME": "0"}),
    ("mit KleidiAI-Umschalter (GGML_KLEIDIAI_SME=1)", {"GGML_KLEIDIAI_SME": "1"}),
]

# Flags required for a clean, parseable, non-interactive run.
_REQUIRED_BARE_FLAGS = ["--no-warmup", "--single-turn", "--simple-io", "--perf"]


def _find_default_model():
    """Picks the SMALLEST .gguf in cwd when auto-detecting, not alphabetically
    first — serves the fast-by-default path (Prinzip 2) when a working
    directory happens to have both a small test model and a large one.
    """
    matches = glob.glob("*.gguf")
    if not matches:
        return None
    return min(matches, key=lambda path: os.path.getsize(path))


def build_llama_cpp_cmd(user_cmd):
    """user_cmd: list[str] as given after `--` on the CLI (possibly empty).
    Returns a finished cmd list. Raises ValueError with an actionable
    message if no model can be found or inferred.
    """
    if user_cmd:
        cmd = list(user_cmd)
    else:
        model = _find_default_model()
        if not model:
            raise ValueError(
                "Kein Kommando angegeben und kein .gguf-Modell im aktuellen Verzeichnis gefunden. "
                'Entweder `-- llama-cli -m <modell.gguf> -p "..."` angeben, '
                "oder eine .gguf-Datei ins Arbeitsverzeichnis legen."
            )
        cmd = ["llama-cli", "-m", model, "-p", DEFAULT_PROMPT, "-n", str(DEFAULT_NUM_PREDICT)]

    if "-ngl" not in cmd and "--gpu-layers" not in cmd and "--n-gpu-layers" not in cmd:
        cmd += ["-ngl", "0"]  # force CPU dispatch — see docs/m0_verification.md (Metal is offloaded by default)

    for flag in _REQUIRED_BARE_FLAGS:
        if flag not in cmd:
            cmd.append(flag)

    if not any(f in cmd for f in ("-lv", "--verbosity", "--log-verbosity", "-v", "--verbose")):
        cmd += ["-lv", "3"]  # needed for the `slot print_timing` lines Kleidoscope parses

    return cmd
