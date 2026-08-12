import sys

from kleidoscope.report.generator import render_json, render_markdown
from kleidoscope.runner.session import run_session


def _strip_leading_separator(cmd):
    return cmd[1:] if cmd[:1] == ["--"] else cmd


def _progress_printer(label, i, total, warmup):
    tag = "Warmup" if warmup else f"Lauf {i}/{total - 1}"
    sys.stderr.write(f"\r[{label}] {tag}          ")
    sys.stderr.flush()
    if i == total - 1:
        sys.stderr.write("\n")


def cmd_run(args):
    user_cmd = _strip_leading_separator(args.cmd)
    try:
        data = run_session(
            preset=args.preset,
            device=args.device,
            user_cmd=user_cmd,
            runs=args.runs,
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
