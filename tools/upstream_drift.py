#!/usr/bin/env python3
"""Report upstreams that have released since the ref pinned in upstreams.lock.

  python3 tools/upstream_drift.py              # Markdown report, exit 0
  python3 tools/upstream_drift.py --exit-code  # exit 1 when anything drifted

A drifted pin means the spec's claims about that upstream may be stale: follow
.claude/skills/sync-upstream/SKILL.md. Standard library and git only.
"""

import pathlib
import re
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from spec_lint import ROOT, read_lock  # noqa: E402

RELEASE = re.compile(r"^v?(\d+(?:\.\d+)*)$")  # no pre-release suffixes


def version(tag):
    m = RELEASE.match(tag)
    return tuple(int(p) for p in m.group(1).split(".")) if m else None


def newest(tags):
    """The highest release tag, or None."""
    released = [t for t in tags if version(t) is not None]
    return max(released, key=version) if released else None


def remote_tags(url):
    out = subprocess.run(["git", "ls-remote", "--tags", "--refs", url],
                         check=True, capture_output=True, text=True).stdout
    return [line.split("refs/tags/", 1)[1] for line in out.splitlines()]


def main():
    drifted = []
    for name, (url, ref, _, _) in read_lock(ROOT / "upstreams.lock").items():
        latest = newest(remote_tags(url))
        if latest and version(ref) is not None and version(latest) > version(ref):
            drifted.append((name, ref, latest, url.removesuffix(".git")))
    if not drifted:
        print("All pinned upstreams are at their latest release.")
        return 0
    print("| Upstream | Pinned | Latest | Compare |")
    print("|---|---|---|---|")
    for name, ref, latest, url in drifted:
        print(f"| {name} | {ref} | {latest} | {url}/compare/{ref}...{latest} |")
    return 1 if "--exit-code" in sys.argv[1:] else 0


if __name__ == "__main__":
    sys.exit(main())
