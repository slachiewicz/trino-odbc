# Trino ODBC driver for Windows: specification

A requirements specification and decision record for an ODBC driver that connects
Windows BI tools (Excel, Power BI Desktop and Gateway, Tableau, SSIS, Access) to
[Trino](https://trino.io). There is no driver code in this repository.

## Contents

- [`SPEC.md`](SPEC.md)
  - §1 survey of existing drivers: [trinodb/trino-odbc](https://github.com/trinodb/trino-odbc),
    [stackabletech/stackable-odbc-trino](https://github.com/stackabletech/stackable-odbc-trino),
    Starburst V3, Simba, CData
  - §3–§4 requirements with stable IDs: protocol (`F-`), authentication (`A-`), TLS
    (`T-`), ODBC surface (`O-`), SQL semantics (`S-`), type mapping (`M-`), connection
    parameters (`C-`), Windows integration (`W-`), Power BI connector (`P-`),
    non-functional (`N-`)
  - §6 open decisions, §7 the version 1 cut
  - §9 a source-level gap analysis of stackable-odbc-trino v0.4.0 against the spec
- [`upstreams.lock`](upstreams.lock): the upstream sources the spec cites, pinned to a
  commit each, so that every `<upstream>:<path>:<line>` citation can be re-read
- [`tools/`](tools): `fetch-upstreams.sh` clones the pinned sources into `.upstream/`,
  `spec_lint.py` checks IDs, references and citations, `upstream_drift.py` reports
  upstream releases newer than the pins
- [`smoke/`](smoke): an unattended run of the released Stackable driver on a hosted
  Windows runner, against Trino in WSL, that compares what the driver and its Power BI
  connector do with what §9 says; the [workflow](.github/workflows/windows-smoke.yml) runs it on pull requests
- [`AGENTS.md`](AGENTS.md): working rules for maintaining the spec, for people and for
  coding agents; [`.claude/`](.claude) holds two agent skills (`verify`,
  `sync-upstream`) and a session-start script that fetches the pinned sources

## Status

Draft 3, 2027-01-01. The recorded default is to adopt the Stackable driver and contribute
the gaps it has. Draft 3 found that list longer than draft 2 did: besides Kerberos/SSPI,
OAuth2 client credentials, `DefaultVarcharLength`, ANSI code-page conversion, a 32-bit
build and a signed MSI, the driver fetches one row at a time and has no prepare-time
metadata (`DESCRIBE OUTPUT`) and no update counts. The Windows run observed the last three,
and that a query returning a `varchar` without a length fails through MSDASQL. The default becomes final after the
driver has been run under Excel, Microsoft Query, an MSDASQL linked server and a Power BI
Gateway, and after upstream has been asked whether it wants the contributions; see
`SPEC.md` §6 and §9.3.

## Checking the spec

```bash
tools/fetch-upstreams.sh
```

```bash
python3 tools/spec_lint.py --strict
```

## License

[Apache License 2.0](LICENSE).
