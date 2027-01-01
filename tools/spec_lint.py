#!/usr/bin/env python3
"""Mechanical checks for SPEC.md. Standard library only.

  python3 tools/spec_lint.py            # upstream clones optional
  python3 tools/spec_lint.py --strict   # fail if a cited upstream is not fetched

Checks:
  ids        requirement IDs are defined once (sections 3 and 4), every
             reference resolves, and every ID is placed in the section 7 cut
  evidence   `<upstream>:<path>:<line>` citations resolve in .upstream/ at the
             commit pinned in upstreams.lock (`<upstream>@<ref>:...` for another ref)
  sections   every "§N" / "§N.M" names an existing heading
  tables     every table row has as many cells as its header
  pins       a heading that names a pinned upstream names the pinned ref, and
             README.md and SPEC.md agree on the draft number and date
  smoke      a check cited as "smoke `name`" is one the smoke run records
  assets     smoke/assets.lock downloads the driver and Trino releases that
             upstreams.lock pins
"""

import argparse
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent

ID = r"[A-Z]-\d+[a-z]?"
# Not preceded by a letter, digit or hyphen, so "UTF-16" is not read as F-16.
ID_REF = re.compile(rf"(?<![A-Za-z0-9-])({ID})(?:\.\.({ID}))?(?![A-Za-z0-9])")
ID_DEF = re.compile(rf"^(?:\| |(?:- )?\*\*)({ID})\b")
HEADING = re.compile(r"^(#{2,3}) (\d+(?:\.\d+)?)\.? ")
SECTION_REF = re.compile(r"§(\d+(?:\.\d+)?)")
CODE_SPAN = re.compile(r"`[^`]*`")


def read_lock(path):
    """upstreams.lock -> {name: (url, ref, commit, sparse)}"""
    lock = {}
    for line in path.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        name, url, ref, commit, sparse = line.split()
        lock[name] = (url, ref, commit, sparse)
    return lock


def sections(lines):
    """Yield (number, first_line_index, end_line_index) for each ## N. heading."""
    starts = [(m.group(2), i) for i, l in enumerate(lines)
              if (m := HEADING.match(l)) and m.group(1) == "##"]
    for (num, start), nxt in zip(starts, starts[1:] + [(None, len(lines))]):
        yield num, start, nxt[1]


def expand(first, last):
    """'F-1', 'F-5' -> F-1 .. F-5; a single ID when last is None."""
    if last is None:
        return [first]
    prefix, lo = first.split("-")
    prefix2, hi = last.split("-")
    if prefix != prefix2 or not lo.isdigit() or not hi.isdigit() or int(lo) > int(hi):
        return [first, last]
    return [f"{prefix}-{n}" for n in range(int(lo), int(hi) + 1)]


def refs_in(text):
    out = []
    for m in ID_REF.finditer(text):
        out.extend(expand(m.group(1), m.group(2)))
    return out


def check_ids(lines):
    errors = []
    bounds = {num: (s, e) for num, s, e in sections(lines)}
    if not {"3", "5", "7", "8"} <= bounds.keys():
        return ["ids: sections 3, 5, 7 and 8 must exist"]
    defined = {}
    for i in range(bounds["3"][0], bounds["5"][0]):
        m = ID_DEF.match(lines[i])
        if m:
            if m.group(1) in defined:
                errors.append(f"SPEC.md:{i + 1}: {m.group(1)} is already defined "
                              f"on line {defined[m.group(1)]}")
            defined[m.group(1)] = i + 1
    prefixes = {d.split("-")[0] for d in defined}

    for i, line in enumerate(lines):
        for ref in refs_in(line):
            # Only prefixes the spec uses are requirement IDs ("P-256" is not).
            if ref.split("-")[0] in prefixes and ref not in defined:
                errors.append(f"SPEC.md:{i + 1}: {ref} is referenced but not defined")

    s, e = bounds["7"]
    cut = {r for line in lines[s:e] for r in refs_in(line)}
    for d in sorted(defined, key=lambda x: defined[x]):
        if d not in cut:
            errors.append(f"SPEC.md:{defined[d]}: {d} is in neither list of the §7 cut")
    return errors


def check_sections(lines):
    known = {m.group(2) for l in lines if (m := HEADING.match(l))}
    return [f"SPEC.md:{i + 1}: §{m.group(1)} does not exist"
            for i, l in enumerate(lines)
            for m in SECTION_REF.finditer(l) if m.group(1) not in known]


def cells(row):
    """Number of cells in a table row; pipes in code spans or escaped do not count."""
    row = CODE_SPAN.sub("", row).replace("\\|", "")
    return row.strip().strip("|").count("|") + 1


def check_tables(lines):
    errors = []
    width = None
    for i, line in enumerate(lines):
        if not line.startswith("|"):
            width = None
            continue
        if width is None:
            width = cells(line)
        elif cells(line) != width:
            errors.append(f"SPEC.md:{i + 1}: table row has {cells(line)} cells, "
                          f"the header has {width}")
    return errors


def line_count(upstream_dir, ref, path):
    """Lines of path at ref (None = working tree), or None if it does not exist."""
    if ref is None:
        f = upstream_dir / path
        if not f.is_file():
            return None
        return len(f.read_bytes().splitlines())
    r = subprocess.run(["git", "-C", str(upstream_dir), "show", f"{ref}:{path}"],
                       capture_output=True)
    return len(r.stdout.splitlines()) if r.returncode == 0 else None


def check_evidence(lines, lock, upstream_root, strict):
    errors, notes = [], []
    names = "|".join(re.escape(n) for n in sorted(lock, key=len, reverse=True))
    cite = re.compile(rf"`({names})(?:@([^:`]+))?:([^:`]+)(?::(\d+)(?:-(\d+))?)?`")
    missing = set()
    for i, line in enumerate(lines):
        for m in cite.finditer(line):
            name, ref, path, lo, hi = m.groups()
            d = upstream_root / name
            if not (d / ".git").exists():
                missing.add(name)
                continue
            n = line_count(d, ref, path)
            where = f"{name}@{ref}" if ref else f"{name} {lock[name][1]}"
            if n is None:
                hint = ""
                if lock[name][3] != "-" and ref is None:
                    hint = " (sparse checkout: add the path to upstreams.lock?)"
                errors.append(f"SPEC.md:{i + 1}: {path} does not exist in {where}{hint}")
            elif lo and int(hi or lo) > n:
                errors.append(f"SPEC.md:{i + 1}: {path} has {n} lines in {where}, "
                              f"cited line {hi or lo}")
    for name in sorted(missing):
        msg = f"evidence: .upstream/{name} is not fetched; run tools/fetch-upstreams.sh"
        (errors if strict else notes).append(msg)
    return errors, notes


def check_pins(lines, lock, readme):
    errors = []
    for i, line in enumerate(lines):
        if not line.startswith("#"):
            continue
        for name, (_, ref, _, _) in lock.items():
            m = re.search(rf"(?<![\w/-]){re.escape(name)} (v?\d[\w.]*)", line)
            if m and m.group(1) != ref:
                errors.append(f"SPEC.md:{i + 1}: heading says {name} {m.group(1)}, "
                              f"upstreams.lock pins {ref}")
    status = re.compile(r"[Dd]raft (\d+), (\d{4}-\d{2}-\d{2})")
    spec = status.search("\n".join(lines[:10]))
    if not spec:
        errors.append("SPEC.md: no 'Status: draft N, YYYY-MM-DD' line near the top")
    else:
        other = status.search(readme)
        if not other or other.groups() != spec.groups():
            errors.append(f"README.md: status should read 'Draft {spec.group(1)}, "
                          f"{spec.group(2)}' to match SPEC.md")
    return errors


def check_smoke(lines, sources):
    """`smoke `a`, `b-*`` cites checks by the id the scripts in smoke/ record."""
    python = re.findall(r"""\brecord\(\s*["']([a-z0-9-]+)["'](\s*\+)?""", sources)
    python_ids = {name for name, plus in python if not plus}
    # The MSDASQL script appends the bitness of its process; "column-$(...)" is a prefix.
    shell = re.findall(r"""\bRecord ["']([a-z0-9-]+)(["']|\$)""", sources)
    exact = {name for name, end in shell if end != "$"}
    prefixes = {name for name, end in shell if end == "$"}
    # In Python a family is written record("connector-fold-" + name, ...).
    python_prefixes = {name for name, plus in python if plus}
    # Its members come from a table in the script: a dict key, the first item of a
    # tuple on a line of its own, or the first argument of the function that makes the check.
    members = set(re.findall(r"""^    \(?"([a-z0-9-]+)"[,:] |, \w+\("([a-z0-9-]+)", """, sources, re.M))
    members = {a or b for a, b in members}

    def known(name):
        if name.endswith("-*"):
            return name[:-1] in prefixes | python_prefixes
        stem = re.sub(r"-(32|64)$", "", name)
        return (name in python_ids or name in members or stem in exact or any(stem.startswith(p) for p in prefixes)
                or any(name.startswith(p) and name[len(p):] in members for p in python_prefixes))

    errors = []
    for i, line in enumerate(lines):
        for cited in re.findall(r"\bsmoke (`[^|]*)", line):
            for name in re.findall(r"`([^`:]+)`", cited):
                if not known(name):
                    errors.append(f"SPEC.md:{i + 1}: smoke check `{name}` is not recorded "
                                  "by any script in smoke/")
    return errors


# smoke/assets.lock name -> the upstream whose pinned ref its URL must carry.
ASSET_UPSTREAM = {"driver": "stackable-odbc-trino", "trino": "trino"}


def check_assets(assets_text, lock):
    """The smoke run must download the versions the spec describes."""
    errors = []
    for line in assets_text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = line.split()
        if len(parts) != 3 or not re.fullmatch(r"[0-9a-f]{64}", parts[2]):
            errors.append(f"smoke/assets.lock: expected 'name url sha256', got: {line}")
            continue
        upstream = ASSET_UPSTREAM.get(parts[0])
        if upstream in lock and f"/download/{lock[upstream][1]}/" not in parts[1]:
            errors.append(f"smoke/assets.lock: {parts[0]} is not the {lock[upstream][1]} release "
                          f"that upstreams.lock pins for {upstream}")
    return errors


def lint(spec_text, lock, readme, upstream_root, strict=False, assets="", smoke=""):
    lines = spec_text.splitlines()
    errors = check_ids(lines) + check_sections(lines) + check_tables(lines)
    ev_errors, notes = check_evidence(lines, lock, upstream_root, strict)
    errors += ev_errors + check_pins(lines, lock, readme) + check_assets(assets, lock)
    errors += check_smoke(lines, smoke)
    return errors, notes


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--strict", action="store_true",
                    help="fail when a cited upstream has not been fetched")
    args = ap.parse_args()
    assets = ROOT / "smoke" / "assets.lock"
    scripts = [*(ROOT / "smoke").rglob("*_observe.py"), *(ROOT / "smoke").rglob("*_observe.ps1")]
    errors, notes = lint((ROOT / "SPEC.md").read_text(),
                         read_lock(ROOT / "upstreams.lock"),
                         (ROOT / "README.md").read_text(),
                         ROOT / ".upstream", args.strict,
                         assets.read_text() if assets.exists() else "",
                         "\n".join(p.read_text() for p in scripts))
    for n in notes:
        print(f"note: {n}")
    for e in errors:
        print(e)
    print(f"spec_lint: {len(errors)} error(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
