---
name: verify
description: Check a change to SPEC.md end to end before it is committed - run the lint, resolve every claim about an upstream driver or Trino against the pinned source, and have a fresh agent try to disprove what changed. Use it whenever SPEC.md, upstreams.lock or a requirement row was edited, when asked to "check", "cross-check", "review" or "verify" the spec, and before opening or updating a pull request in this repo.
---

# Verify a spec change

This repository's product is a document. A wrong sentence in it costs weeks later,
because the build-or-adopt decision and every contribution upstream are planned from
it. So a change is verified the way code would be: a mechanical check, evidence that
someone else can re-run, and a second reader who tries to break it.

## 1. Fetch the pinned sources

```bash
tools/fetch-upstreams.sh
```

This clones the commits pinned in `upstreams.lock` into `.upstream/<name>`. It is
idempotent, and in a cloud session the SessionStart hook may have run it already.

## 2. Run the mechanical checks

```bash
python3 tools/spec_lint.py --strict
python3 -m unittest discover -s tools -p 'test_*.py'
```

The lint checks requirement IDs (defined once, every reference resolves, every ID placed
in the §7 cut), `§` references, table shape, that headings name the pinned upstream
version, and that every evidence citation points at a file and line that exists at the
pinned commit. Fix what it reports; do not weaken the lint to get a pass.

## 3. Check the evidence for each changed claim

The lint proves a cited line exists, not that it says what the spec says. For each claim
you added or changed:

- A claim about a driver: open the cited file in `.upstream/` and read the whole
  function, not the matching line. A keyword hit in a comment, a test or a changelog is
  not evidence that a feature exists, and no hit is not evidence that it is absent
  (look for the mechanism under another name first).
- A claim about Trino: the grammar is
  `.upstream/trino/core/trino-grammar/src/main/antlr4/io/trino/grammar/sql/SqlBase.g4`,
  the protocol is under `.upstream/trino/client/trino-client`, and "since release N"
  comes from `.upstream/trino/docs/src/main/sphinx/release/release-N.md`. If the path
  you need is outside the sparse checkout, add it to the `trino` line of
  `upstreams.lock` and fetch again.
- A claim about ODBC, Windows or Power BI: find it on learn.microsoft.com. If you cannot,
  write "uncertain" next to the claim and list it in the §8 review log. An honest
  "uncertain" is worth more than a confident sentence from memory.
- A claim about what the driver does through the Windows Driver Manager or MSDASQL: add a
  check to `smoke/odbc_observe.py` or `smoke/windows/msdasql_observe.ps1`, push, read the
  report in the `observe` job's log, and cite it as "smoke `check-name`". For the Power BI
  connector the file is `smoke/connector_observe.py`; look at the SQL it reports, because
  the engine may fold the very step that was meant to measure something.
- A claim that needs a desktop application (what Excel calls, what a Gateway does): it
  stays "uncertain" until a person has run it.

Write evidence as `` `<upstream>:<path>:<line>` `` (or `<line>-<line>`), with the names
from `upstreams.lock`, for example `` `trino:core/trino-grammar/src/main/antlr4/io/trino/grammar/sql/SqlBase.g4:286` ``.
To cite another version, write `` `<upstream>@<tag>:<path>:<line>` ``.

## 4. Have a fresh agent try to disprove it

Spawn one subagent with no view of your reasoning. Give it the diff and the paths under
`.upstream/`, and ask it to find claims that are wrong, stale or unsupported, with file
and line. Do not give it your conclusions: an agent handed a hypothesis tends to confirm
it. Fix what survives your own check of its findings, and record the pass in the §8
review log (date, what was corrected, what remains uncertain).

Skip this step for changes that add no factual claim (wording, formatting, renumbering).

## 5. Report

Say what was run, what was read, and what was not checked. "Lint passes" and "evidence
read" are different statements; do not let the first stand in for the second.
