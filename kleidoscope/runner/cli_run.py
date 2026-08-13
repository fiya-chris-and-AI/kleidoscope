import sys

from kleidoscope.report.generator import render_json, render_markdown
from kleidoscope.runner.session import run_binary_compare_session, run_session


def _strip_leading_separator(cmd):
    return cmd[1:] if cmd[:1] == ["--"] else cmd


def _progress_printer(label, i, total, warmup):
    tag = "Warmup" if warmup else f"Lauf {i}/{total - 1}"
    sys.stderr.write(f"\r[{label}] {tag}          ")
    sys.stderr.flush()
    if i == total - 1:
        sys.stderr.write("\n")


def _resolve_runs(args):
    if args.runs is not None:
        return args.runs
    return 3 if args.full else 1


def cmd_run(args):
    user_cmd = _strip_leading_separator(args.cmd)
    runs = _resolve_runs(args)
    try:
        if args.compare_binary:
            if not user_cmd:
                print(
                    "Fehler: --compare-binary braucht ein Stock-Kommando nach `--`, "
                    "z.B. `-- llama-cli -m modell.gguf -p \"...\"`.",
                    file=sys.stderr,
                )
                return 1
            data = run_binary_compare_session(
                device=args.device,
                stock_cmd=user_cmd,
                compare_binary=args.compare_binary,
                runs=runs,
                on_progress=_progress_printer,
            )
        else:
            data = run_session(
                preset=args.preset,
                device=args.device,
                user_cmd=user_cmd,
                runs=runs,
                on_progress=_progress_printer,
            )
    except ValueError as exc:
        print(f"Fehler: {exc}", file=sys.stderr)
        return 1

    md = render_markdown(data)
    js = render_json(data)

    with open("kleidoscope-report.md", "w") as f:
        f.write(md)
    with open("kleidoscope-report.json", "w") as f:
        f.write(js)

    print(md)
    print("Report geschrieben: kleidoscope-report.md, kleidoscope-report.json")
    return 0
