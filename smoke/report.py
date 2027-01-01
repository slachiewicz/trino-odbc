#!/usr/bin/env python3
"""Turn the smoke run's JSON results into one Markdown report.

  python smoke/report.py <results dir> [--out report.md]
  python smoke/report.py <results dir> --fail-on-difference --require odbc,msdasql-64

The report goes to --out, and to the job summary when GITHUB_STEP_SUMMARY is
set; both are written as UTF-8 whatever the console's code page. With
--fail-on-difference the exit status is 1 when a check DIFFERS from what
SPEC.md claims, when one could not run (ERROR), or when a required suite, or
every suite, left no results.
"""

import io
import json
import os
import pathlib
import sys


def cell(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def main():
    folder = pathlib.Path(sys.argv[1])
    strict = "--fail-on-difference" in sys.argv
    suites = [json.loads(p.read_text(encoding="utf-8-sig")) for p in sorted(folder.glob("*.json"))]
    rows = [(s["suite"], r) for s in suites for r in s["results"]]
    counts = {}
    for _, r in rows:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    lines = []
    emit = lines.append
    emit("## Windows smoke run: what the driver did\n")
    emit(", ".join(f"{n} {v}" for v, n in sorted(counts.items())) or "no results")
    emit("\n`agrees`: SPEC.md says it and the run observed it. `DIFFERS`: the spec or the driver "
          "changed. `info`: recorded, no claim to compare. `ERROR`: the check could not run.\n")
    emit("| Verdict | Spec ID | Check | Spec says | Observed |")
    emit("|---|---|---|---|---|")
    order = {"DIFFERS": 0, "ERROR": 1, "agrees": 2, "info": 3}
    for suite, r in sorted(rows, key=lambda x: order.get(x[1]["verdict"], 9)):
        emit(f"| {r['verdict']} | {cell(r['req'])} | {suite}: {cell(r['id'])} | {cell(r['claim'])} "
              f"| {cell(r['observed'])} |")
    text = "\n".join(lines) + "\n"
    targets = [(sys.argv[sys.argv.index("--out") + 1], "w")] if "--out" in sys.argv else []
    if os.environ.get("GITHUB_STEP_SUMMARY") and not strict:
        targets.append((os.environ["GITHUB_STEP_SUMMARY"], "a"))
    for target, mode in targets:
        with io.open(target, mode, encoding="utf-8") as out:
            out.write(text)
    sys.stdout.buffer.write(text.encode("ascii", "backslashreplace"))
    required = sys.argv[sys.argv.index("--require") + 1].split(",") if "--require" in sys.argv else []
    missing = set(required) - {s["suite"] for s in suites if s["results"]}
    for name in sorted(missing):
        print(f"no results from suite {name}", file=sys.stderr)
    bad = counts.get("DIFFERS", 0) + counts.get("ERROR", 0) + len(missing)
    return 1 if strict and (bad or not rows) else 0


if __name__ == "__main__":
    sys.exit(main())
