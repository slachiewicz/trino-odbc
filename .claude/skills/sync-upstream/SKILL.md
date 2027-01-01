---
name: sync-upstream
description: Bring the spec back in line after an upstream driver or Trino has released - bump upstreams.lock, re-check every gap-analysis row and survey claim against the new source, and update SPEC.md. Use it when tools/upstream_drift.py or the "Upstream drift" issue reports a newer release, when someone says the Stackable or trinodb driver "released", "fixed" or "added" something, at the start of any session where the spec's status date is more than a month old, and before relying on §9 for a decision.
---

# Sync the spec with upstream

§1 and §9 of `SPEC.md` describe other people's code at a pinned version. Those projects
release every few weeks, so the description goes stale on its own: a gap the spec calls
"Large" may have been closed upstream, and a contribution planned from a stale row wastes
everyone's time. This is the routine that keeps the two in step.

## 1. See what moved

```bash
python3 tools/upstream_drift.py
```

For each drifted upstream, read its `CHANGELOG.md` between the pinned tag and the new
one (`git -C .upstream/<name> fetch --tags`, then `git log <old>..<new>`), and note which
requirement IDs each entry touches.

## 2. Move the pin

Edit the upstream's line in `upstreams.lock`: the new tag and the commit it points at
(`git ls-remote <url> 'refs/tags/<tag>^{}'`, or the plain tag line for a lightweight
tag). For the Stackable driver or Trino, move `smoke/assets.lock` too: the new release's
URL and the SHA-256 of the file (Stackable publishes `sha256sums.txt`; check it against
your own download). The `pqtest` line there follows Microsoft's releases, not an upstream;
move it only on purpose, and re-read the licence in the new package. Then:

```bash
tools/fetch-upstreams.sh
python3 tools/spec_lint.py --strict
```

The lint now fails wherever a cited file or line no longer exists, and on any heading
that still names the old version. That list is the minimum to re-check, not the whole
job: a line that still exists may say something different now.

## 3. Re-check every row

Go through §9.2 row by row, and the §1 table row, against the new source. For each, read
the code (see the `verify` skill for what counts as evidence) and decide:

- still true: update the evidence to the new file and line;
- closed upstream: move it to §9.1 with the release that closed it;
- changed shape: rewrite the row, keeping its requirement ID.

The Windows run does part of this for you: pushing the moved pin to a pull request runs
the new release against what §9.2 says, and each `DIFFERS` in its report is a row to
re-read. A row without a smoke check in its Evidence still has to be read in source.

Then look for what is new: features or regressions in the changelog that touch a
requirement the spec marks as present. A row is edited, never duplicated.

If §9.3 or the §6 assessment rested on a gap that has closed, rewrite them too. The point
of the sync is the decision, not the table.

## 4. Record and verify

Bump the status line (draft number and date) in `SPEC.md` and `README.md`, add a line to
the §8 review log naming the versions compared, and run the `verify` skill on the result.

## What needs a person

Opening issues or pull requests in the upstream repositories, and anything that speaks
for the project there, is the maintainer's call. Draft the text, put it in the pull
request description here, and stop.
