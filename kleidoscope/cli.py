"""Kleidoscope CLI entry point.

Usage:
    python3 kleidoscope probe [--device android]
    python3 kleidoscope run --preset llama-cpp -- <cmd...>
    python3 kleidoscope run --device android --preset llama-cpp -- <cmd...>
"""
import argparse
import os
import sys

from kleidoscope.probe import probe, FEATURE_NAMES

# Respect the explicit NO_COLOR convention, and also auto-disable color when
# stdout isn't a terminal (piped/redirected) — matches hyperfine/perf stat,
# the reference tools this project's Design Language section cites.
NO_COLOR = "NO_COLOR" in os.environ or not sys.stdout.isatty()

_GREEN = "" if NO_COLOR else "\033[32m"
_YELLOW = "" if NO_COLOR else "\033[33m"
_DIM = "" if NO_COLOR else "\033[2m"
_RESET = "" if NO_COLOR else "\033[0m"


def _fmt_feature(value):
    if value is True:
        return f"{_GREEN}ja{_RESET}"
    if value is False:
        return "nein"
    return f"{_DIM}nicht messbar{_RESET}"


def print_fingerprint(fp):
    label = fp.get("device_label") or "unbekanntes Geraet"
    print(f"Geraet:    {label}  ({fp['platform']})")
    if fp.get("source"):
        print(f"Quelle:    {fp['source']}")
    if fp.get("unavailable_reason"):
        print(f"{_YELLOW}Nicht verfuegbar:{_RESET} {fp['unavailable_reason']}")
        return
    width = max(len(name) for name in FEATURE_NAMES)
    for name in FEATURE_NAMES:
        value = fp["features"].get(name)
        print(f"  {name.ljust(width)}  {_fmt_feature(value)}")
    svl = fp.get("extra", {}).get("sme_max_svl_b")
    if svl:
        print(f"  {'SVL'.ljust(width)}  {svl} Byte")
    abi = fp.get("extra", {}).get("abi")
    if abi:
        print(f"  {'ABI'.ljust(width)}  {abi}")


def cmd_probe(args):
    fp = probe(device=args.device)
    print_fingerprint(fp)
    return 0


def build_parser():
    parser = argparse.ArgumentParser(prog="kleidoscope")
    sub = parser.add_subparsers(dest="command", required=True)

    p_probe = sub.add_parser("probe", help="Nur den ISA-Fingerabdruck ausgeben (kein Lauf).")
    p_probe.add_argument("--device", choices=["android"], default=None)
    p_probe.set_defaults(func=cmd_probe)

    p_run = sub.add_parser("run", help="A/B-Messlauf gegen ein Kommando.")
    p_run.add_argument("--device", choices=["android"], default=None)
    p_run.add_argument("--preset", choices=["llama-cpp"], default=None)
    p_run.add_argument("--runs", type=int, default=3, help="Anzahl Messlaeufe pro Env-Variante (Default 3).")
    p_run.add_argument("cmd", nargs=argparse.REMAINDER, help="-- <Kommando, das gemessen werden soll>")

    from kleidoscope.runner.cli_run import cmd_run
    p_run.set_defaults(func=cmd_run)

    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("\nAbgebrochen.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
