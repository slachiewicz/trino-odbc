# trino-odbc

Requirements and decision record for an ODBC driver for Trino on Windows. There is no code
here yet; the deliverable so far is `SPEC.md`.

## State

- `SPEC.md` is the single source of truth: market survey (§1), requirements with stable
  IDs `F-`, `A-`, `T-`, `O-`, `S-`, `M-`, `C-`, `W-`, `P-`, `N-` (§3–§4), test strategy
  (§5), open decisions (§6), the v1 cut (§7), sources and review log (§8), and a
  source-level gap analysis of stackabletech/stackable-odbc-trino (§9).
- `upstreams.lock` pins the upstream sources the spec cites to one commit each. Draft 3
  reads Stackable v0.4.0, stackable-odbc-core v0.1.2, trinodb/trino-odbc v0.0.8 and
  Trino 484.
- Decision pending: adopt Stackable and contribute the gaps, contribute to
  trinodb/trino-odbc, or build new. The spec's recorded default is "adopt Stackable";
  it becomes final only after the §5 application smoke run on a Windows host and after
  upstream has been asked whether it wants the contributions (§6).
- Next step, the part that needs a person: install Stackable v0.4.0 and run it under
  Excel, Microsoft Query, an MSDASQL linked server and a Power BI Gateway; record what
  fails. The part that does not is the unattended Windows run in `smoke/` (§5): it
  installs the released driver on a hosted Windows runner and compares it with §9.2. Its
  Power BI connector runs there too, in Microsoft's `PQTest.exe`, which is not Desktop.

## Working rules for this repo

- Refer to requirements by ID. When a requirement changes, edit its row; do not add a
  second row with the same intent. A new requirement gets the next free number of its
  prefix and a place in the §7 cut.
- Claims about an existing driver come from its source, not its README. Name the file
  and line in the spec's Evidence column. A keyword grep is not evidence; read the
  function body.
- Write evidence as `` `<upstream>:<path>:<line>` `` (or `<line>-<line>`), where
  `<upstream>` is a name in `upstreams.lock`; the citation then means that file at the
  pinned commit. For another ref write `<upstream>@<ref>:<path>:<line>`. Sources outside
  the lock (web pages, the client crate) are named in §8 with the date they were read.
- Trino behaviour is checked against Trino's own source (grammar in
  `core/trino-grammar/.../SqlBase.g4`, protocol in `client/trino-client`) or a running
  server, at both ends of the supported version range.
- ODBC behaviour is checked against the Microsoft ODBC reference, and marked
  "uncertain" in the spec when it was not.
- Type-mapping rows in §3.6 (`M-`) are a compatibility contract; changing one after a
  release needs a migration note.
- A finding that corrects the spec goes into the row it corrects and into the review
  log in §8. Do not add separate analysis or planning documents.
- Commit messages follow the Trino convention: imperative subject ≤ 50 characters, no
  trailing period, body wrapped at 72, no AI attribution trailers.

## Checking a change

```bash
tools/fetch-upstreams.sh                          # pinned sources into .upstream/
python3 tools/spec_lint.py --strict               # IDs, §7 cut, §-refs, tables, citations
python3 -m unittest discover -s tools -p 'test_*.py'
python3 tools/upstream_drift.py                   # upstream releases newer than the pins
```

`.github/workflows/windows-smoke.yml` runs on a pull request that touches `smoke/`,
`upstreams.lock` or the workflow, and on demand. It fails when the driver does something
other than what a check says §9.2 claims. That is a finding, not a flaky test: read the
report in the job log, decide whether the spec or the check is wrong, and correct that
one. Never loosen a check only to make it pass. The ODBC half also runs on Linux:
`smoke/start-trino.sh`, the driver's Linux build in `odbcinst.ini`, then
`python3 smoke/odbc_observe.py`.

The lint proves that a citation points at a line that exists at the pinned commit, not
that the line says what the spec claims. For that, follow `.claude/skills/verify`: read
the cited function, then have a reviewer with no context of the edit try to disprove
each new claim. When an upstream releases, follow `.claude/skills/sync-upstream`. CI
(`.github/workflows/spec.yml`) runs the same lint on every pull request and opens an
"Upstream drift" issue once a week when a pin is behind.

## What an agent can do alone, and what it cannot

- Alone: add or change a smoke check and read what the Windows run observed, re-check any
  claim against the pinned sources, move a pin and re-verify §9,
  keep the lint green, draft the text of an upstream issue or pull request.
- Needs the maintainer: anything that runs Excel, Microsoft Query, Access or a Power BI
  Gateway; every row of §6; opening issues or pull requests in another project;
  changing an `M-` row after a release.

## Related

- Upstream candidates: https://github.com/trinodb/trino-odbc,
  https://github.com/stackabletech/stackable-odbc-trino,
  https://github.com/stackabletech/stackable-odbc-core,
  https://github.com/nudibranches-tech/trino-rust-client (the client crate Stackable
  uses from crates.io since v0.4.0; before that a fork at stackabletech/trino-rust-client).
- Reference commercial driver: https://docs.starburst.io/clients/odbc/odbc-v3/index.html
- The author maintains trinodb/trino-go-client; protocol lessons from it are cited in
  the spec as `trino-go-client #NNN`.
