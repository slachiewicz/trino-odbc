# Trino ODBC driver for Windows: requirements specification

Status: draft 3, 2027-01-01. Market survey and feature collection. Draft 1 was reviewed by
a fresh-context reviewer; draft 2 was cross-checked claim by claim against the upstream
sources pinned in `upstreams.lock` and the Microsoft reference (corrections in §8). No
implementation decision taken.

Evidence is written `<upstream>:<path>:<line>` against the commits in `upstreams.lock`
(`tools/fetch-upstreams.sh` fetches them, `tools/spec_lint.py` resolves the citations).

## 1. What already exists

Before writing a new driver, know that at least seven open-source drivers and three
commercial ones already target Trino. Two of the open-source ones have been read in source
and are usable on Windows today.

| Driver | Language | Windows | Status (2027-01-01) | Auth | Notes |
|---|---|---|---|---|---|
| [trinodb/trino-odbc](https://github.com/trinodb/trino-odbc) | C++ (libcurl, nlohmann-json) | x64, x86 MSI (unsigned) | v0.0.8 (2026-11-27), 22 stars, 5 open issues and 5 open PRs, 6 commits in 2026. No maintainer roadmap: issue [#30](https://github.com/trinodb/trino-odbc/issues/30) holds a contributor's proposal | None (user hardcoded to `TestUser`, `trino-odbc:src/trinoAPIWrapper/authProvider/noAuthProvider.cpp:15-17`), OAuth2 external (browser), OIDC client credentials, device code (v0.0.7); basic auth has been an open PR since 2026-02 ([#33](https://github.com/trinodb/trino-odbc/pull/33)) | Official trinodb org (Corteva donation). Source read at v0.0.8: ANSI only, no `SQL*W` function is defined and `SQL_C_CHAR` is a raw copy of the UTF-8 bytes (`trino-odbc:src/util/rowToBuffer.cpp:19-48`); `SQLEndTran` returns success without doing anything (`trino-odbc:src/driver/endTran.cpp:7-19`); single-row fetch only (`SQL_ATTR_ROW_ARRAY_SIZE` is an error, `trino-odbc:src/driver/setStmtAttr.cpp:19-39`); result-set columns are all reported nullable (`trino-odbc:src/driver/describeCol.cpp:77-84`) while `SQLColumns` passes the real value; no user, catalog or schema in the DSN; no ARM64. 18 of 57 entry points are stubs (body is a bare `return`) and twelve that this spec names are not defined at all: `SQLGetDiagField`, `SQLDescribeParam`, `SQLPrimaryKeys`, `SQLForeignKeys`, `SQLSpecialColumns`, `SQLProcedures`, `SQLProcedureColumns`, `SQLTablePrivileges`, `SQLColumnPrivileges`, `SQLSetPos`, `SQLBulkOperations`, `SQLBrowseConnect`. Client secret and token cache are DPAPI-protected (`trino-odbc:src/util/cryptUtils.cpp:100-130`). Runs under Excel, Power BI Desktop and, since v0.0.6, a Power BI Gateway with client credentials (release notes). |
| [stackabletech/stackable-odbc-trino](https://github.com/stackabletech/stackable-odbc-trino) on [stackable-odbc-core](https://github.com/stackabletech/stackable-odbc-core) | Rust | x64 zip + `install.bat` (unsigned); Linux x64 tarball | v0.4.0 (2026-12-18), three releases since draft 2; 2 stars; single-vendor; Apache-2.0, no CLA | Basic (over HTTPS), JWT, mTLS (PEM), OAuth2 browser flow in the driver (refused under `SQL_DRIVER_NOPROMPT`) and, since v0.3.0, OAuth2 sign-in in the Power BI connector | ODBC 3.80 Unicode driver. Source read at v0.4.0 with core v0.1.2 (§9): W-only exports (31 `SQL*W` and `ConfigDSNW`, 29 unsuffixed, none A-suffixed), `01S02` substitution, cross-thread `SQLCancel`, transactions, escape sequences, spooled protocol, intervals as `SQL_WVARCHAR`, Power BI `.mez` with DirectQuery folding, fuzzing. It fetches one row at a time: `SQL_ATTR_ROW_ARRAY_SIZE` is substituted to 1 (`stackable-odbc-core:src/ffi/stmt_attr.rs:718-738`) and `SQLSetPos` returns `HYC00` (`stackable-odbc-core:src/ffi/cursor.rs:1135-1192`), so there are no block cursors and `SQL_GD_BLOCK` is not claimed; `SQL_OV_ODBC2` is stored and changes nothing; unbounded varchar reports `SQL_NO_TOTAL` (no `DefaultVarcharLength`). Tested by its authors with Power BI Desktop, pyodbc and ctypes against Trino 483 only. Not yet run by us under Excel, MS Query or MSDASQL. |
| [skilld-labs/trino-odbc](https://github.com/skilld-labs/trino-odbc) | C++ | dll | No release; 15 stars; issues ask "support non-Amazon Trino" | Azure AD, Okta | Fork of the Amazon Timestream ODBC driver retargeted at "Amazon Trino"; not general-purpose. |
| [facebookarchive/presto-odbc](https://github.com/facebookarchive/presto-odbc) | D | — | Archived | — | Historical only. |
| Simba/insightsoftware Trino ODBC | C++ (SimbaEngine) | 32/64 | Commercial | Kerberos, OAuth2, LDAP, JWT | ODBC 3.8, Unicode, full metadata, SQL passthrough; licensed per seat or OEM. |
| [Starburst ODBC V3](https://docs.starburst.io/clients/odbc/odbc-v3/index.html) | Starburst's own (V2 was Simba/Magnitude) | Windows; macOS and Linux packages since 3.2.2 (2026-04) | Commercial (free download, Starburst-branded) | None, Password, Windows Integrated (Kerberos/NTLM via SSPI), Windows Password (user/password → Kerberos TGT), JWT, OAuth2 | Reference for the option set enterprise users expect. Tested by Starburst with Power BI, Tableau, SQL Server linked servers and Excel (import only). V3 dropped mTLS and the `Min_TLS` knob that V2 had; keytabs are "not implemented yet"; revocation is always checked (the `CheckCertRevocation` switch is obsolete). Works against open-source Trino. |
| [CData Trino ODBC](https://www.cdata.com/drivers/trino/) | C++ | 32/64 | Commercial | Various | Adds SQL-92 rewriting, caching, write support. |

Other hits, not viable: `MinervaDB/Trino-ODBC-Driver-for-.NET` (a .NET client, not an ODBC
driver despite the name), `iscsrwm/trino-odbc` (C, one commit), `VargaFoundation/argus`
(generic lakehouse ODBC, early), `HaiTrieu0902/trino-odbc` (copy of trinodb's).

Appeared since draft 2; READMEs only, source not read, so none of their claims is evidence
yet: `FreakingMind/odbc-for-trino` (C++, 2026-11, presents itself as a continuation of
trinodb's with password auth and macOS), `AhmetFurkanDEMIR/TrinoODBC` (C++17, 2026-11,
claims Kerberos, spooling and a Power Query connector), `flex-connect/flex-odbc-trino`
(a JDBC sidecar behind a generic ODBC driver, 2026-12).

Implication: the gap the trinodb driver was written for (Excel and Power BI on Windows,
OAuth2) is now covered twice, and three more attempts appeared in late 2026. The problem is
no longer that no open-source driver exists; it is that effort is spread over several
incomplete ones. What the most complete one lacks is listed row by row in §9.2. Three
things are missing from the only Unicode option, Stackable (trinodb has a 32-bit build
and nothing else on this list), and all three are deliverable as contributions to it as
well as by a new driver:

- Windows-native auth: Kerberos/SSPI "Windows Integrated" and "Windows Password", which
  AD-joined desktops need (Excel, Tableau, SSIS, Power BI Desktop). It does not give
  Power BI Gateway SSO: Microsoft does not support Kerberos for custom connectors through
  the gateway (P-11).
- Excel/Access/MSDASQL compatibility: `DefaultVarcharLength` (M-6), ANSI code-page
  conversion for `SQL_C_CHAR`, a 32-bit build.
- Governance: a driver that trinodb ships and lists on trino.io, rather than a
  vendor-owned repo. This is a hope, not an entitlement: trino.io's client-driver page
  lists only the Simba and Starburst ODBC drivers today, and trinodb's own driver is not
  on it.

ARM64 and 32-bit are not differentiators: for a Rust driver they are CI-matrix targets
(`aarch64-pc-windows-msvc`, `i686-pc-windows-msvc`); the ARM64 PR to trinodb
([#34](https://github.com/trinodb/trino-odbc/pull/34)) was withdrawn by its author a day
after opening, without review. "Reuse an existing client library" is an implementation
preference, not a user-visible benefit.

Sections 2 to 7 collect the requirements regardless of which path is chosen: build new,
contribute to trinodb/trino-odbc, or adopt and contribute to Stackable.

## 2. Goals and non-goals

Goals:

- Let Windows BI and analytics tools (Excel, Power BI Desktop, Power BI Gateway, Tableau,
  Qlik, SSIS, Access linked tables, pyodbc, R/odbc, Alteryx) read from Trino through the
  Windows ODBC Driver Manager.
- Support the authentication mechanisms an enterprise Trino deployment uses: password
  (LDAP/file), JWT, OAuth2 browser flow, OAuth2 client credentials, Kerberos/SSPI,
  mutual TLS.
- Behave as a well-formed ODBC 3.8 Unicode driver so that generic tools work without a
  custom connector.

Non-goals (version 1):

- macOS and Linux builds (design for them, do not ship them).
- SQL dialect translation. The driver passes SQL through; Trino SQL is the contract.
  The one exception is ODBC escape sequences (S-3), which the ODBC contract requires the
  driver to translate.
- Bulk load, array-bound parameter insert, updatable cursors.
- Stored procedures, primary/foreign key metadata (Trino has none).

The v1 cut is in §7; §3 to §5 are the full inventory.

## 3. Functional requirements

### 3.1 Connectivity and protocol

| ID | Requirement | Source |
|---|---|---|
| F-1 | Implement the Trino client REST protocol: `POST /v1/statement`, `GET nextUri` polling loop, `DELETE` for cancel. Treat `status` as informational; completion is the absence of `nextUri`. | trino.io client-protocol |
| F-2 | Retry on 502/503/504 with backoff; honour `Retry-After` on 429; any other status but 200 is a query failure (401 is an authentication challenge, A-4). Retry budget configurable (`MaxAttempts`). The Java client retries only 502/503/504 and uses a time budget, so 429 handling follows the protocol document, not the reference client. Do not blindly retry the initial `POST` of a statement that is not a query: the Java client does, which can submit DML twice. | `trino:docs/src/main/sphinx/develop/client-protocol.md:28-37`; trino-go-client experience |
| F-3 | Send `X-Trino-User`, `X-Trino-Source`, `X-Trino-Catalog`, `X-Trino-Schema`, `X-Trino-Time-Zone`, `X-Trino-Language`, `X-Trino-Client-Info`, `X-Trino-Client-Tags`, `X-Trino-Trace-Token`, `X-Trino-Session`, `X-Trino-Role`, `X-Trino-Extra-Credential`, `X-Trino-Resource-Estimate`, `X-Trino-Transaction-Id` (the literal `NONE` when no transaction is open; without the header `START TRANSACTION` fails), `X-Trino-Prepared-Statement`, `X-Trino-Path`, `X-Trino-Client-Capabilities`, `X-Trino-Original-User` (A-9), `X-Trino-Original-Roles`, and `X-Trino-Query-Data-Encoding` when spooling is requested (F-6). Session, role, extra-credential, resource-estimate and prepared-statement values are URL-encoded. | `trino:client/trino-client/src/main/java/io/trino/client/ProtocolHeaders.java:63-82`, `trino:client/trino-client/src/main/java/io/trino/client/StatementClientV1.java:216` |
| F-4 | Apply response headers to connection state: `Set-Catalog`, `Set-Schema`, `Set-Path`, `Set-Session`, `Clear-Session`, `Set-Role`, `Set-Authorization-User`, `Reset-Authorization-User`, `Added-Prepare`, `Deallocated-Prepare`, `Started-Transaction-Id`, `Clear-Transaction-Id`, `Set-Original-Roles`. Multi-valued headers must be merged, not overwritten (trino-go-client #189). A prepared statement of 2048 characters or more (the server's configurable threshold) may come back in `Added-Prepare` as `$zstd:` plus base64url; treat the value as opaque and send it back unchanged. | `trino:client/trino-client/src/main/java/io/trino/client/ProtocolHeaders.java:83-96`, `trino:core/trino-main/src/main/java/io/trino/server/protocol/PreparedStatementEncoder.java:28` |
| F-5 | Advertise `X-Trino-Client-Capabilities: PATH, PARAMETRIC_DATETIME, SESSION_AUTHORIZATION`; make the list extensible (`ClientCapabilities`). Trino 484 defines four more: `NUMBER` (480), `VARIANT` and `VARIANT_BINARY` (481), `PARAMETRIC_INTERVAL` (484). Advertise one only when §3.6 has a mapping for what it unlocks; without it the server downgrades (`number` to `varchar`, `variant` to `json`, intervals to the millisecond form). The JDBC driver advertises all of them. | `trino:client/trino-client/src/main/java/io/trino/client/ClientCapabilities.java:16-59`, `trino:core/trino-main/src/main/java/io/trino/server/protocol/ProtocolUtil.java:139-144` |
| F-6 | Spooled protocol: opt-in via `Encoding=json`, `json+zstd`, `json+lz4`; handle inline and spooled segments, fetch from the segment URI with the segment headers, acknowledge each with a `GET` on its `ackUri`. Segment and acknowledge URIs are opaque and may point at another host (a worker or pre-signed object storage): they need proxy reach, and Trino credentials must not be sent there. The server side is opt-in (`protocol.spooling.enabled`; the field has no initialiser, so false, in `trino:core/trino-main/src/main/java/io/trino/server/protocol/spooling/SpoolingEnabledConfig.java:22`, while the property page `trino:docs/src/main/sphinx/admin/properties-client-protocol.md:11-14` says the default is `true`: uncertain until run); the client asks per query with `X-Trino-Query-Data-Encoding` and the server answers with the encoding it chose, so falling back when the coordinator does not spool is built into the protocol. Off by default here is this spec's choice; the JDBC driver asks for `json+zstd,json+lz4,json` by default. | `trino:docs/src/main/sphinx/develop/client-protocol.md:75-123`, `trino:docs/src/main/sphinx/release/release-466.md:9-10` |
| F-7 | HTTP compression on by default (`DisableCompression` to turn off). | trinodb #3 |
| F-8 | System proxy by default (WinHTTP/IE settings); explicit HTTP proxy with optional basic credentials and a bypass list; SOCKS optional. | Starburst, JDBC |
| F-9 | Follow redirects only when `AllowHttpRedirect=true`; never forward auth headers to a different host. | Starburst; trino-go-client #207 |
| F-10 | Three distinct timeouts, not aliased: `LoginTimeout` → `SQL_ATTR_LOGIN_TIMEOUT` (connect only), `ConnectionTimeout` → `SQL_ATTR_CONNECTION_TIMEOUT` (per HTTP request), `QueryTimeout` → `SQL_ATTR_QUERY_TIMEOUT` (wall clock from execute to last row, then cancel). | ODBC spec; Stackable |
| F-11 | Metadata queries (`SQLTables`, `SQLColumns`, `SQLGetTypeInfo`) run against `system.jdbc.tables`, `system.jdbc.columns`, `system.jdbc.catalogs`, `system.jdbc.schemas`, `system.jdbc.table_types`, `system.jdbc.types`, as the JDBC driver does; the server then handles `%`/`_` patterns, broken catalogs and nullability. `system.jdbc.columns.data_type` is a JDBC type code and must be remapped to the ODBC code. There is no privileges table in `system.jdbc` and the JDBC driver answers "privileges not supported": `SQLTablePrivileges` and `SQLColumnPrivileges` return an empty result set, or query the catalog's `information_schema.table_privileges` when a catalog is given. | `trino:core/trino-main/src/main/java/io/trino/connector/system/jdbc/ColumnJdbcTable.java:112-125`, `trino:client/trino-jdbc/src/main/java/io/trino/jdbc/TrinoDatabaseMetaData.java:1037` |
| F-12 | Prepare-time metadata: `SQLPrepare` followed by `SQLNumResultCols`/`SQLDescribeCol` before `SQLExecute` (SSIS, MSDASQL, Power BI do this) is answered with `DESCRIBE OUTPUT`; `SQLDescribeParam` with `DESCRIBE INPUT`. Since Trino 481 `DESCRIBE OUTPUT (query)` takes the query inline, one round trip; before 481, and always for `DESCRIBE INPUT`, the statement must be `PREPARE`d first and described by name. The result has `Column Name, Catalog, Schema, Table, Type, Type Size, Aliased`: the type is the full display name (`varchar(25)`, `timestamp(6) with time zone`), `Type Size` is a byte width (0 for variable-width types), not a character length, and there is no nullability (§3.6). A statement with no visible output fields describes as zero rows (`trino:core/trino-main/src/main/java/io/trino/sql/rewrite/DescribeOutputRewrite.java:141-144`); DML is expected to describe as one `rows bigint` column, which was not confirmed in source. | `trino:core/trino-grammar/src/main/antlr4/io/trino/grammar/sql/SqlBase.g4:218-220`, `trino:core/trino-main/src/main/java/io/trino/sql/rewrite/DescribeOutputRewrite.java:160-170`, `trino:docs/src/main/sphinx/release/release-481.md:9-11` |

### 3.2 Authentication

| ID | Requirement | Notes |
|---|---|---|
| A-1 | None (plain HTTP, user only) for dev clusters. | |
| A-2 | Password (HTTP Basic over TLS): LDAP, file, or Salesforce authenticators. Refuse to send a password over `http` unless an explicit `AllowInsecurePassword` flag is set. | trino-go-client #205 |
| A-3 | JWT bearer token (`AccessToken`). | |
| A-4 | OAuth2 external authentication (browser flow): parse `WWW-Authenticate: Bearer x_redirect_server=..., x_token_server=...`; open the system browser; poll the token server; cache the token per process so ten Power BI connections open one browser tab; token refresh for long queries. A challenge that carries only `x_token_server` is a refresh: poll it without opening a browser. Trino 484 adds `x_token_endpoint` and `scope` to the challenge. Poll the token URI without credentials and `DELETE` it once the token has arrived. Handle multiple `WWW-Authenticate` headers (trinodb #39). In this flow the **coordinator** is the OAuth client and the IdP redirects to `https://<coordinator>/oauth2/callback`; the driver never sees the IdP. Desktop only: no browser exists on a Gateway host. | trinodb, Stackable; `trino:core/trino-main/src/main/java/io/trino/server/security/oauth2/OAuth2Authenticator.java:100-117` |
| A-5 | OAuth2 client credentials for unattended use: Power BI Gateway, Report Server, scheduled refresh. Use the JDBC names Trino 484 introduced, `oauth2ClientId`, `oauth2ClientSecret`, `oauth2TokenEndpoint`, `oauth2Scope`; from 484 the coordinator advertises the token endpoint and scope in its challenge, so the last two become optional. | trinodb #21, #11, PR #47 (v0.0.8); `trino:client/trino-client/src/main/java/io/trino/client/uri/PropertyName.java:57-60`, `trino:docs/src/main/sphinx/release/release-484.md:304-306` |
| A-6 | OAuth2 device code flow for headless hosts. | trinodb PR #27 (v0.0.7) |
| A-7 | Kerberos via Windows SSPI ("Windows Integrated"): `AcquireCredentialsHandle(NULL, "Kerberos")` on the **calling thread** so it picks up the thread's impersonation token (Power BI Desktop alternate credentials and Gateway SSO via constrained delegation both impersonate); use the `Kerberos` SSPI package, not the `Negotiate` package, so an NTLM downgrade cannot happen (Trino answers NTLM with 401 "Invalid Token"). The HTTP scheme on the wire is still `Authorization: Negotiate <token>`, matched case-sensitively. Trino accepts the Kerberos 5 and SPNEGO mechanisms, requires the context to be established by the first token and never sends a reply token, so send the first `InitializeSecurityContext` output and do not wait for a continuation. That the token the Windows `Kerberos` package emits is accepted unwrapped is uncertain until tested. `KrbServiceName` (default `HTTP`), principal pattern, canonical hostname toggle. Optional MIT GSSAPI path with keytab and credential cache. | Starburst, JDBC `Kerberos*`, review; `trino:core/trino-main/src/main/java/io/trino/server/security/KerberosAuthenticator.java:57`, `trino:core/trino-main/src/main/java/io/trino/server/security/KerberosAuthenticator.java:105-108`, `trino:core/trino-main/src/main/java/io/trino/server/security/KerberosAuthenticator.java:173-180` |
| A-7b | "Windows Password": `KerberosUsername`/`KerberosPassword` acquire a TGT through SSPI (`AcquireCredentialsHandle` with explicit `SEC_WINNT_AUTH_IDENTITY`) so a service account or gateway can use Kerberos without an interactive logon. | Starburst V3 `WindowsPassword` |
| A-8 | Mutual TLS: client certificate from a PEM/PKCS#12 file or the Windows certificate store. | JDBC `SSLKeyStore*` |
| A-9 | `SessionUser` impersonation sends the target in `X-Trino-User`. `X-Trino-Original-User` (Trino 426) carries the session's original user; the Java client sends it on every request (`trino:client/trino-client/src/main/java/io/trino/client/StatementClientV1.java:389`), and it differs from `X-Trino-User` once `SET SESSION AUTHORIZATION` has run; the statement fails with "not supported by client" unless the `SESSION_AUTHORIZATION` capability is advertised (F-5). | JDBC; `trino:core/trino-main/src/main/java/io/trino/execution/SetSessionAuthorizationTask.java:69`, `trino:docs/src/main/sphinx/release/release-426.md:5` |
| A-10 | `ExtraCredentials` for connector-level credentials. | JDBC |
| A-11 | Credential storage: DSN passwords and client secrets encrypted with DPAPI; machine scope for System DSNs so services can read them (trinodb #24); user scope needs a loaded profile, which `NT SERVICE\PBIEgwService` does not have. Machine-scope DPAPI can be decrypted by any process on the machine, so it is obfuscation: the protection of a System DSN secret is the ACL on its registry key. | trinodb (`trino-odbc:src/util/cryptUtils.cpp:100-130`), review |

### 3.3 TLS

| ID | Requirement |
|---|---|
| T-1 | `TlsVerify` = `full` (default), `ca` (skip hostname match), `none`. |
| T-2 | Trust anchors: Windows certificate store by default; `Certificate` PEM path overrides. |
| T-3 | `HostnameInCertificate` override for load balancers. |
| T-4 | TLS 1.2 minimum; TLS 1.3 where the TLS library allows. Revocation checking follows the TLS stack default. |

### 3.4 ODBC API surface

**O-1** Target ODBC 3.80 as a Unicode driver. The Driver Manager detects a Unicode driver by the
presence of the `SQLConnectW` export; there is no registration flag. Export the W set plus
the unsuffixed functions (`SQLAllocHandle`, `SQLBindCol`, `SQLFetch`, `SQLGetData`, ...).
Do not export A-suffixed functions: the Driver Manager converts ANSI *call arguments* (SQL
text, names) to W calls itself. It does **not** convert *bound data*: `SQL_C_CHAR` buffers
are the driver's job whenever a column is bound as `SQL_C_CHAR`, whether the application
is ANSI or Unicode. The reference says "ANSI" without naming the code page; the active
code page (`CP_ACP`, 65001 when the process runs under the UTF-8 code page) is the working
assumption, uncertain until tested. `SQL_ATTR_ANSI_APP` only tells the driver which kind
of application connected; a driver that behaves the same for both answers it with
`SQL_ERROR`, because answering success makes the Driver Manager pool ANSI and Unicode
connections separately. Provide a `CharEncoding=utf8` override.

**O-2** ODBC 2.x applications: with `SQL_ATTR_ODBC_VERSION = SQL_OV_ODBC2` on the environment the
driver returns the 2.x date/time codes 9/10/11 (instead of 91/92/93) in the `DATA_TYPE`
column of `SQLGetTypeInfo`, `SQLColumns`, `SQLProcedureColumns` and `SQLSpecialColumns`,
and posts ODBC 2.x SQLSTATEs from `SQLGetDiagRec`/`SQLGetDiagField`. Neither is done for
it by the Microsoft Driver Manager: the smoke run (§5) saw a 91 from `SQLColumns` and an
`HY000` reach a 2.x application unchanged (unixODBC maps the SQLSTATE). The Driver Manager
does the rest: it maps the 2.x codes in the arguments of `SQLBindCol`, `SQLGetData`,
`SQLBindParameter` and `SQLGetTypeInfo`, and, as the same run observed, in what
`SQLDescribeCol` and `SQLColAttribute` report for a result column. `SQLDescribeParam` was
not observed; uncertain. In 2.x mode the catalog argument of `SQLTables` is not a
search pattern. The Driver Manager maps the deprecated 2.x functions
(`SQLSetConnectOption`, `SQLColAttributes`, ...) onto their 3.x equivalents, so the
attribute handlers must accept the legacy option values; it does not map
`SQLExtendedFetch` or `SQL_ROWSET_SIZE`, which the driver implements itself if 2.x
applications that use block cursors are to work. MS Query (Excel "From Microsoft Query")
and Access are assumed to be 2.x applications; that, and which of these paths they
exercise, is uncertain until the §5 smoke run.

Core level (all required; O-3 to O-12):

- **O-3** Handles: `SQLAllocHandle`, `SQLFreeHandle`, `SQLSetEnvAttr`, `SQLGetEnvAttr`. Under
  connection pooling the Driver Manager reuses a driver environment whose attributes
  match and creates another when they differ; `SQL_ATTR_RESET_CONNECTION`
  (3.8) on return to the pool; `CPTimeout` in ODBCINST.INI; no ODBC or thread work in
  `DllMain`; the Driver Manager may `FreeLibrary` the driver and load it again.
- **O-4** Connect: `SQLConnectW`, `SQLDriverConnectW` (with `SQL_DRIVER_PROMPT` and
  `SQL_DRIVER_COMPLETE` opening the DSN dialog), `SQLDisconnect`. `SQLBrowseConnect`
  optional.
- **O-5** Attributes: `SQLSetConnectAttrW`, `SQLGetConnectAttrW`, `SQLSetStmtAttrW`,
  `SQLGetStmtAttrW`. Must support `SQL_ATTR_AUTOCOMMIT`, `SQL_ATTR_CURRENT_CATALOG`,
  `SQL_ATTR_LOGIN_TIMEOUT`, `SQL_ATTR_CONNECTION_TIMEOUT`, `SQL_ATTR_QUERY_TIMEOUT`,
  `SQL_ATTR_MAX_ROWS`, `SQL_ATTR_ROW_ARRAY_SIZE`, `SQL_ATTR_ROW_BIND_TYPE`,
  `SQL_ATTR_ROWS_FETCHED_PTR`, `SQL_ATTR_ROW_STATUS_PTR`, `SQL_ATTR_METADATA_ID`,
  `SQL_ATTR_ANSI_APP`. Option substitution, not error: `SQL_ATTR_CURSOR_TYPE` (anything
  but forward-only), `SQL_ATTR_CONCURRENCY`, `SQL_ATTR_TXN_ISOLATION` return
  `SQL_SUCCESS_WITH_INFO` with SQLSTATE `01S02` and the substituted value; Excel and MS
  Query set `SQL_CURSOR_STATIC` and expect this. The reference documents `01S02` for
  cursor type and concurrency; for the isolation level it is uncertain.
  `SQL_ATTR_ASYNC_ENABLE`: report `SQL_AM_NONE` in `SQLGetInfo(SQL_ASYNC_MODE)` and
  `HYC00` if it arrives anyway. Unknown attributes (`SQL_ATTR_TRACE`,
  `SQL_ATTR_ENLIST_IN_DTC`, vendor ones) return `HY092` or `HYC00`, never crash.
- **O-6** Execute: `SQLExecDirectW`, `SQLPrepareW`, `SQLExecute`, `SQLNativeSqlW`,
  `SQLNumParams`, `SQLBindParameter`, `SQLDescribeParam` (F-12), `SQLCancel`,
  `SQLCancelHandle`, `SQLCloseCursor`, `SQLFreeStmt`, `SQLMoreResults`, `SQLRowCount`,
  `SQLEndTran`. The Core level also lists data-at-execution (`SQLParamData`,
  `SQLPutData`), cursor names (`SQLGetCursorName`, `SQLSetCursorName`) and input
  parameter arrays, which §2 excludes: the `SQL_OIC_CORE` claim needs them or a
  documented exception (§6).
- **O-7** Results: `SQLNumResultCols`, `SQLDescribeColW`, `SQLColAttributeW`,
  `SQLBindCol`, `SQLFetch`, `SQLFetchScroll` (`SQL_FETCH_NEXT` only), block fetching with
  `SQL_ATTR_ROW_ARRAY_SIZE` > 1 in column-wise and row-wise binding, and
  `SQLSetPos(SQL_POSITION)` so `SQLGetData` can address a row of a block cursor
  (advertised as `SQL_GD_BLOCK`; the update/delete/add operations of `SQLSetPos` return
  `HYC00`). Uncertain: the reference says `SQLGetData` "should never be called for a
  forward-only cursor when the rowset size is greater than 1" and gives `SQLSetPos` the
  state `HY109` on a forward-only cursor, yet lists `SQL_CA1_POS_POSITION` among the
  forward-only cursor attributes; which applications need it is a smoke-run question.
  `SQLGetData`: `SQL_GD_ANY_COLUMN | SQL_GD_ANY_ORDER | SQL_GD_BLOCK | SQL_GD_BOUND`,
  chunked retrieval of long varchar/varbinary with `01004` on truncation and re-call
  semantics, `SQL_NO_TOTAL` only when the remaining length is genuinely unknown.
  `SQL_C_NUMERIC` output honours `SQL_DESC_PRECISION`/`SQL_DESC_SCALE` set on the ARD
  (default scale 0 truncates).
- **O-8** Descriptors: `SQLGetDescFieldW`, `SQLSetDescFieldW`, `SQLGetDescRecW`, `SQLSetDescRec`,
  `SQLCopyDesc` (minimum viable; Excel and Power BI call `SQLGetDescField`).
- **O-9** Diagnostics: `SQLGetDiagRecW`, `SQLGetDiagFieldW`, with correct SQLSTATEs, Trino
  error code as native error, Trino message text and query ID, and `SQL_DIAG_ROW_NUMBER`
  where known.
- **O-10** Info: `SQLGetInfoW` (O-16 for the minimum list), `SQLGetFunctions`,
  `SQLGetTypeInfoW` (also with an ODBC 2 type code as argument).
- **O-11** Catalog: `SQLTablesW` (including the `SQL_ALL_CATALOGS` / `SQL_ALL_SCHEMAS` /
  `SQL_ALL_TABLE_TYPES` enumerations), `SQLColumnsW`, `SQLPrimaryKeysW` (empty),
  `SQLForeignKeysW` (empty), `SQLStatisticsW` (empty), `SQLSpecialColumnsW` (empty),
  `SQLTablePrivilegesW`, `SQLColumnPrivilegesW`, `SQLProceduresW` (empty),
  `SQLProcedureColumnsW` (empty). Pattern arguments honour `_` and `%` and the
  `SQL_ATTR_METADATA_ID` identifier mode (F-11); provide
  `AssumeLiteralUnderscoreInMetadataCalls` for tools that pass raw names.
- **O-12** Setup DLL: `ConfigDSNW`, `ConfigDriverW`, so the ODBC Data Source Administrator can
  add, edit and remove DSNs with a native dialog.

**O-13** Threading: `SQLCancel` is called from a **different thread** while `SQLExecDirect` or
`SQLFetch` is blocked on the same statement handle; this is how Power BI cancels a
refresh. Every other call on one handle is serialised by the application; different
handles run concurrently. This rule constrains the runtime choice more than any other
(§6).

**O-14** Explicitly unsupported, never silently ignored: positioned updates,
`SQLBulkOperations`, `SQLFetchScroll` with any orientation but `SQL_FETCH_NEXT`, and
async execution return `HYC00` (`HY092` for a bad option). *Setting* a scrollable cursor
type, a concurrency or an isolation level is not an error: it is substituted with
`01S02` (O-5).

### 3.5 SQL execution semantics

| ID | Requirement |
|---|---|
| S-1 | Pass SQL through unchanged apart from S-3. Do not strip comments or rewrite quoting. |
| S-2 | Parameters: implement `?` markers via Trino `PREPARE`/`EXECUTE ... USING` (explicit prepare) or `EXECUTE IMMEDIATE` (in the engine since Trino 418; 431 is the release in which the JDBC driver started using it). Serialise each C type to a Trino literal with the correct type (typed literals for decimal, date, timestamp, varbinary, interval; escape strings; reject NaN/Inf for numeric unless as `nan()`/`infinity()`). Numeric-to-string conversions always use `.` as the decimal separator regardless of locale. This is where trino-go-client had wrong-results bugs (#202, #203, #206); test every type at both ends of the supported Trino version range. |
| S-3 | ODBC escape sequences: `{d '...'}`, `{t '...'}`, `{ts '...'}` and `{fn ...}` for the function set advertised in `SQLGetInfo` are required (Excel, Access and Power BI folding emit them); `{oj ...}`, `{escape '...'}`, `{call ...}` (reject) in a later release. `SQLNativeSql` returns the translated text. |
| S-4 | `SQLRowCount` from `updateCount` for DML; `-1` for SELECT. A statement is an update when `updateType` is present; `updateCount` may then still be absent (report 0, as the JDBC driver does). |
| S-5 | Transactions: `SQL_ATTR_AUTOCOMMIT=OFF` starts a Trino transaction on the next statement via `START TRANSACTION`; `SQLEndTran` issues `COMMIT`/`ROLLBACK`; carry `X-Trino-Transaction-Id` (`NONE` when idle, F-3). If a statement fails inside a transaction, roll back and report, do not report commit success. Only one isolation level. Until implemented, report `SQL_TC_NONE` and treat `SQL_ATTR_AUTOCOMMIT=OFF` as `01S02`. |
| S-6 | Cancel: `SQLCancel` sends `DELETE nextUri` so the cluster stops the query; closing a statement with unfetched rows also cancels. Do not use `partialCancelUri`: it cancels one leaf stage and the query carries on with partial results (`trino:core/trino-main/src/main/java/io/trino/server/protocol/Query.java:295-298`). |
| S-7 | Session management: `USE catalog.schema`, `SET SESSION`, `RESET SESSION`, `SET ROLE`, `SET PATH`, `SET TIME ZONE`, `SET SESSION AUTHORIZATION` all work through header propagation (F-4). |
| S-8 | Warnings from `QueryResults.warnings` surface as `SQL_SUCCESS_WITH_INFO` with SQLSTATE `01000`, unless `MuteServerWarnings`. |
| S-9 | `SQL_ATTR_MAX_ROWS`: implemented client-side (stop fetching and cancel), not by rewriting SQL. |

### 3.6 Type mapping

Every Trino type must map to an ODBC SQL type, an accurate `SQLDescribeCol` (size,
decimal digits, nullability, unsigned, searchable), and correct conversions to every
reasonable C type. This table is a compatibility contract from the first release:
Starburst changed the `with time zone` and `interval` mappings between V2 and V3 and had
to warn users that refreshing existing Excel workbooks changes values and layout.

**M-17** Nullability is two different answers: result sets (`SQLDescribeCol`) report
`SQL_NULLABLE_UNKNOWN` because Trino gives no nullability for query output; `SQLColumns`
reports the real value from `system.jdbc.columns.NULLABLE`, which is what Power BI and
Access read.

| ID | Trino | ODBC SQL type | Notes |
|---|---|---|---|
| M-1 | boolean | SQL_BIT | |
| M-2 | tinyint, smallint, integer, bigint | SQL_TINYINT (signed), SQL_SMALLINT, SQL_INTEGER, SQL_BIGINT | Trino tinyint is signed (trinodb #5). |
| M-3 | real, double | SQL_REAL, SQL_DOUBLE | JSON `NaN`, `Infinity`, `-Infinity` arrive as strings; parse them. |
| M-4 | decimal(p,s) | SQL_DECIMAL with p,s | Deliver as string and as SQL_NUMERIC_STRUCT; p up to 38. |
| M-5 | varchar(n), char(n) | SQL_WVARCHAR(n), SQL_WCHAR(n) | UTF-8 to UTF-16; column size in characters, octet length in bytes. |
| M-6 | varchar (unbounded), json, array, map, row, other text-rendered types | SQL_WVARCHAR(`DefaultVarcharLength`), default 2048 | **Not** SQL_WLONGVARCHAR: Access refuses long types in WHERE, Power BI folding disables comparisons on them, SSIS and MSDASQL allocate from the reported size. Values longer than the reported size are still delivered in full through `SQLGetData` chunking; `SQLBindCol` truncates with `01004`. Starburst V3 does the same; Stackable reports `SQL_NO_TOTAL`, which is correct by the spec and worse in practice. |
| M-7 | varbinary | SQL_VARBINARY / SQL_LONGVARBINARY | Base64 in JSON. |
| M-8 | date | SQL_TYPE_DATE | Years outside 1..9999 must not crash. |
| M-9 | time(p), time(p) with time zone | SQL_TYPE_TIME (fractional seconds lost) | Deliver full precision as string too. Offset preserved as string for the tz variant. |
| M-10 | timestamp(p) | SQL_TYPE_TIMESTAMP | p up to 12; SQL_TIMESTAMP_STRUCT holds nanoseconds; beyond 9 truncates. |
| M-11 | timestamp(p) with time zone | SQL_TYPE_TIMESTAMP, converted to the session time zone; original text available via SQL_C_WCHAR | trinodb #7/#14; Starburst V3 mapping; Stackable since v0.2.0. The value arrives with an IANA zone name or an offset, so the conversion needs a time-zone database on Windows. |
| M-12 | interval year to month, interval day to second | SQL_WVARCHAR carrying Trino's text form | Starburst V3 moved intervals from BINARY to VARCHAR and Stackable maps them to WVARCHAR because BI tools cannot consume `SQL_INTERVAL_*`. Offer `SQL_C_INTERVAL_*` conversions on request. Sign handling for sub-second (trino-go-client #203). Trino 484 gave intervals a field range and up to 12 fractional digits, sent only to clients that advertise `PARAMETRIC_INTERVAL` (F-5); others get the millisecond form. |
| M-13 | uuid | SQL_GUID and SQL_WCHAR(36) | Names two types; a contract row must name one (§6). Stackable reports SQL_WVARCHAR (`stackable-odbc-trino:src/type_conversion.rs:157`). |
| M-14 | number (Trino 480), variant (481) | as the server downgrades them: varchar and json, so SQL_WVARCHAR | Native mappings need the `NUMBER` and `VARIANT` capabilities (F-5) and a row here first. |
| M-15 | ipaddress | SQL_WVARCHAR(45) | |
| M-16 | HyperLogLog, P4HyperLogLog, SetDigest, QDigest, TDigest, KdbTree, BingTile, Geometry, SphericalGeography, Color, unknown | SQL_WVARCHAR(`DefaultVarcharLength`) where the JSON carries text or an object, SQL_LONGVARBINARY where it carries Base64 | Never fail a `SELECT *` because of an unknown type. On the wire Geometry, SphericalGeography and Color are strings, KdbTree and BingTile are JSON objects, and the digests and every type the client does not know are Base64 (`trino:client/trino-client/src/main/java/io/trino/client/JsonDecodingUtils.java:152-165`). |

**O-15** `SQLGetTypeInfo` must list the same set with `CREATE_PARAMS`, `LITERAL_PREFIX/SUFFIX`,
`SEARCHABLE` and `UNSIGNED_ATTRIBUTE` filled in, because Power BI and Tableau build
their SQL generation from it. `SQLColumns.TYPE_NAME` reports the bare name (`varchar`,
not `varchar(20)`) unless `TypeNameParameters=true`.

**O-16** `SQLGetInfo` minimum list, because Power BI folding, Excel, MS Query and MSDASQL read
these before issuing any SQL: `SQL_DRIVER_NAME` (DLL file name), `SQL_DRIVER_VER`,
`SQL_DRIVER_ODBC_VER = "03.80"`, `SQL_DBMS_NAME = "Trino"`, `SQL_DBMS_VER`,
`SQL_SERVER_NAME`, `SQL_USER_NAME`, `SQL_DATA_SOURCE_NAME`,
`SQL_ODBC_INTERFACE_CONFORMANCE = SQL_OIC_CORE`, `SQL_SQL_CONFORMANCE`, `SQL_SQL92_*`,
`SQL_IDENTIFIER_QUOTE_CHAR = "\""`, `SQL_IDENTIFIER_CASE`, `SQL_QUOTED_IDENTIFIER_CASE`,
`SQL_SPECIAL_CHARACTERS`, `SQL_CATALOG_TERM = "catalog"`, `SQL_SCHEMA_TERM = "schema"`,
`SQL_CATALOG_NAME_SEPARATOR = "."`, `SQL_CATALOG_USAGE`, `SQL_SCHEMA_USAGE`,
`SQL_CATALOG_LOCATION`, `SQL_OJ_CAPABILITIES`, `SQL_GROUP_BY`,
`SQL_ORDER_BY_COLUMNS_IN_SELECT`, the `SQL_*_FUNCTIONS` bitmasks (numeric, string,
timedate, system, aggregate, `SQL_TIMEDATE_ADD_INTERVALS`), `SQL_CONVERT_*`,
`SQL_DATETIME_LITERALS`, `SQL_MAX_*` (identifier, column name, table name, statement
length, columns in select/group by/order by), `SQL_TXN_CAPABLE`,
`SQL_DEFAULT_TXN_ISOLATION`, `SQL_TXN_ISOLATION_OPTION`,
`SQL_CURSOR_COMMIT_BEHAVIOR`/`ROLLBACK_BEHAVIOR`, `SQL_GETDATA_EXTENSIONS`,
`SQL_FORWARD_ONLY_CURSOR_ATTRIBUTES1/2`, `SQL_SCROLL_OPTIONS`, `SQL_DESCRIBE_PARAMETER`,
`SQL_MULT_RESULT_SETS`, `SQL_NEED_LONG_DATA_LEN`, `SQL_ASYNC_MODE = SQL_AM_NONE`,
`SQL_CONCAT_NULL_BEHAVIOR`, `SQL_NULL_COLLATION`, `SQL_LIKE_ESCAPE_CLAUSE`.

### 3.7 Connection parameters

Use the JDBC names where one exists so users can copy from a JDBC URL, plus the ODBC
conventional aliases (`UID`, `PWD`, `Server`, `Database`).

**C-1** Core: `Host`/`Server`, `Port`, `Protocol` (`https` default), `User`/`UID`,
`Password`/`PWD`, `Catalog`/`Database`, `Schema`, `Source`, `ClientTags`, `ClientInfo`,
`TraceToken`, `TimeZone`, `Locale`, `Path`, `SessionProperties`, `ResourceEstimates`,
`ExtraCredentials`, `ExtraHeaders`, `Roles`, `SessionUser`, `ClientCapabilities`.

**C-2** Auth: `AuthType` (`none`, `password`, `jwt`, `oauth2`, `clientcredentials`,
`devicecode`, `kerberos`, `kerberospassword`, `mtls`), `AccessToken`,
`ExternalAuthentication`, `ExternalAuthenticationTimeout`,
`ExternalAuthenticationTokenCache` (`none`, `memory`, `dpapi`), `oauth2ClientId`,
`oauth2ClientSecret`, `oauth2TokenEndpoint`, `oauth2Scope` (A-5), `KrbServiceName`,
`KerberosPrincipal`,
`KerberosServicePrincipalPattern`, `KerberosUseCanonicalHostname`, `KerberosDelegation`,
`KerberosUsername`, `KerberosPassword`, `ClientCertificate`, `ClientCertificatePassword`.

**C-3** TLS and network: `TlsVerify`/`SSLVerification`, `Certificate`, `HostnameInCertificate`,
`UseSystemProxy` (default true), `Proxy`, `ProxyUser`, `ProxyPassword`, `ProxyBypass`,
`AllowHttpRedirect`, `DisableCompression`, `MaxAttempts`, `LoginTimeout`,
`ConnectionTimeout`, `QueryTimeout`.

**C-4** Behaviour: `Encoding`, `AssumeLiteralUnderscoreInMetadataCalls`, `IgnoreBrokenCatalog`
(default true; Starburst V3 changed the default because one dead connector otherwise
hides every table), `AllowMetadataFromMultipleCatalogs` (Starburst V3, default true;
false restricts `SQLTables`/`SQLColumns` to the connection catalog so a 40-catalog
cluster does not take a minute to open in Power BI), `DefaultVarcharLength` (Starburst
V3, default 2048; see M-6), `TypeNameParameters`, `CharEncoding`, `ExplicitPrepare`,
`ValidateConnection`, `DatabaseAsSchema` (report schemas of the default catalog as
databases for tools with a two-level model), `RowsPerFetch`, `MuteServerWarnings`
(Starburst V2; some tools turn every `SQL_SUCCESS_WITH_INFO` into a dialog).

**C-5** Knobs Starburst V2 shipped and V3 dropped, listed so the decision is deliberate:
`ClientCert`/`ClientPrivateKey`/`TwoWaySSL` (mTLS: keep, Stackable has it),
`KerberosKeytab` (drop; SSPI covers Windows; V3 calls it "not implemented yet" rather
than dropped), `CheckCertRevocation` and `Min_TLS` (fold into TLS defaults; V3 always
checks revocation), `MaxCatalogNameLen`/`MaxColumnNameLen`/`MaxTableNameLen`/
`MaxSchemaNameLength`/`MaxComplexTypeColumnLength`/`MaxPreparedStatementLength`
(`SQLGetInfo` answers; do not make them tunable), `UseEqualInMetadataFilters`
(same as `AssumeLiteralUnderscoreInMetadataCalls`), `UseDSNSchemaForMetadata`,
`RemoveTypeNameParameters` (inverted into `TypeNameParameters`), `ConnectionTest`,
`AutoIPD`. On the V3 keyword page as of 2026-12-30 and not yet evaluated here:
`SchemaFilter`, `SegmentQueueThreadPoolSize` (parallel download of spooled segments),
`SendTrinoUserInsecure`, `AllowCrossOriginRedirectAuth`.

**C-6** Defaults worth copying from Starburst V3: `ApplicationName`/`Source` defaults to the
calling process executable name, with the caveat that under Power BI, Excel Get Data and
the Gateway the calling process is the mashup container
(`Microsoft.Mashup.Container.NetFX45.exe`), so the Power BI connector must set `Source`
explicitly; `KrbServiceName` defaults to `HTTP`; log files default to `%USERPROFILE%`,
50 files × 20 MB; `CacheOAuthToken` defaults to true.

**C-7** Logging: `LogLevel` (off, error, warn, info, debug, trace), `LogPath`, `LogMaxFiles`,
`LogMaxSizeMB`; driver-wide, also settable through the registry and an environment
variable so support can ask a user to turn it on without editing the DSN (trinodb #16).
Secrets redacted at every level.

**C-8** Values containing `;` use `{...}` in connection strings and are stored bare in DSNs;
document this explicitly (Stackable's README shows the confusion it causes).

### 3.8 Windows integration

| ID | Requirement |
|---|---|
| W-1 | Deliverables: 64-bit driver DLL for everything; 32-bit driver DLL for 32-bit Excel, Access and MS Query only (Power BI Desktop has shipped 64-bit only since August 2025 and its Report Server edition since September 2025; the Gateway installs on 64-bit Windows); ARM64 DLL as a CI target. Setup DLL combined or separate. |
| W-2 | Signed MSI per architecture, built with WiX. Two ways to register the driver, to be decided by test: the native `ODBCDriver` element (MSI `ODBCDriver` table, which calls the ODBC installer API), or plain registry rows under `ODBCINST.INI`, which is what trinodb's MSI does (`trino-odbc:install/TrinoODBC_x64.wxs:28-39`). Known limits of the `ODBCDriver` table: the file name must be in 8.3 form, and on upgrade the installer API keeps the previously registered path. Either way the existing drivers list is never rewritten wholesale (trinodb #36 is a development script that did). 64-bit registration lands under `HKLM\SOFTWARE\ODBC\ODBCINST.INI`, 32-bit under `HKLM\SOFTWARE\WOW6432Node\ODBC\ODBCINST.INI`. Registration through MSI is per-machine, so admin rights are a documented prerequisite. Whether the Driver Manager honours a driver registered under `HKCU\Software\ODBC\ODBCINST.INI`, which would allow a per-user install, is uncertain: the reference names only HKLM. Silent install (`/qn`) with properties for Intune/SCCM. `winget` manifest later. |
| W-3 | DSN dialog: all parameters from §3.7 grouped in tabs (Connection, Authentication, TLS, Advanced, Logging), a Test button that executes `SELECT 1`, and a "copy connection string" button. Must render correctly at 150% and 200% DPI. |
| W-4 | Runs under a service account with no interactive desktop: Power BI Gateway (`NT SERVICE\PBIEgwService`, no loaded user profile), Power BI Report Server, SSIS on SQL Agent, Tableau Server. No browser flow attempted when `AuthType` is not `oauth2`; System DSN secrets readable by services (trinodb #21, #11, #24). |
| W-5 | Static-link or private-copy all dependencies (TLS, JSON, compression); no dependency on a system OpenSSL or a redistributable the user has to install separately. Server certificates are verified against the Windows certificate store with revocation checking, without configuration. That does not require SChannel: rustls with `rustls-platform-verifier`, which Stackable uses, verifies through the Windows API. What only SChannel or WinHTTP add is a client certificate whose private key stays in the Windows store (A-8). Proxy discovery (F-8) belongs to the HTTP stack, not to TLS (§6). |
| W-6 | Power BI custom connector; requirements in 3.9. Note that Excel does not load custom connectors at all: Excel's folding depends solely on the driver's `SQLGetInfo`/`SQLGetTypeInfo` answers. |
| W-7 | Tableau `.tdc` file to tune SQL generation; Starburst certifies Desktop, Server, Cloud and Prep Builder, so the SQL Tableau generates for each is a test fixture. |
| W-8 | Excel Get Data > From ODBC and From Microsoft Query both work with a System and a User DSN and with a connection string only, and refresh with saved credentials. |
| W-9 | File logging mandatory; ETW optional. |
| W-10 | SQL Server linked server (`sp_addlinkedserver` over MSDASQL) works for four-part-name queries and `OPENQUERY`; this exercises `SQLGetInfo` catalog-usage flags, `SQLColumns` and prepare-time metadata (F-12) more strictly than BI tools do. |
| W-11 | Code signing: Authenticode with timestamp on every DLL, the MSI and the `.pqx`; expect SmartScreen reputation warnings for a new publisher until it accrues; an EV certificate no longer bypasses them. Certificate private keys must sit on certified hardware since June 2023, so signing in CI means a signing service. Routes for an open-source project: SignPath Foundation (free; the publisher shown is SignPath Foundation, and a fork is signed only if its upstream publishes signed builds, which matters on the adopt path), or Azure Artifact Signing (organisations in listed regions including the EU; individuals only in the United States and Canada). |
| W-12 | Microsoft Store (MSIX) Office: a packaged application sees the machine registry merged with its own, so a driver registered under HKLM should be visible to Store-installed Excel; its writes under HKCU are private to the package, so a User DSN created inside it is not visible outside. Uncertain; test and document. |

### 3.9 Power BI connector

Power BI is the tool every existing driver was written for, and Starburst's connector
history ([docs](https://docs.starburst.io/clients/powerbi.html), versions 3.0 to 5.4)
is a list of what users hit in practice. Starburst's connector is built into Power BI
Desktop 2.122+ and shows up as "Starburst connector" and "Starburst secured by Entra
ID"; a Trino connector starts as a `.mez` in the Custom Connectors folder (needs the
"allow any extension" security setting) and in production ships as a signed `.pqx`
(MakePQX) trusted via `TrustedCertificateThumbprints`.

| ID | Requirement | Source |
|---|---|---|
| P-1 | Own entry in Get Data with Import and DirectQuery modes; DirectQuery is the recommended mode. Import is bounded by the Power BI dataset limit (1 GB for Pro workspaces), not by the driver. | Starburst docs |
| P-2 | Query folding for filters, joins, group-by, top-N and timestamp comparisons, via `Odbc.DataSource` overrides (`SqlCapabilities`, `SQLGetInfo`, `SQLGetTypeInfo`, `SQLGetFunctions`). Row limiting needs an `AstVisitor` `LimitClause` override that emits Trino's order, `OFFSET m LIMIT n` (`trino:core/trino-grammar/src/main/antlr4/io/trino/grammar/sql/SqlBase.g4:283-290`); Microsoft's sample for the override uses the same order, and Stackable's connector has it. `LimitClauseKind.Limit` alone folds top-N and gives up skip. Timestamp folding was a Starburst bug fix (5.2.1), so it needs a test. | Starburst 5.2.1; Power Query `odbc-parameters`; review |
| P-3 | Credential kinds: Basic (password), Key (JWT), Windows (Kerberos/SSPI through thread impersonation, A-7), and OAuth2 in one of two distinct flows: (a) driver-side Trino external authentication (A-4), Desktop only; (b) connector-side OAuth implemented in M (`StartLogin`/`FinishLogin`) with the IdP redirect `https://oauth.powerbi.com/views/oauthredirect.html`, which is what works in the Power BI Service and is what the "secured by Entra ID" variant does. Through a gateway, OAuth for a custom connector works for gateway admins only, and Entra ID SSO needs a Microsoft-certified connector. | Starburst 5.0, 5.4; review; Power Query `handling-gateway-support` |
| P-4 | Lazy metadata: do not enumerate every catalog, schema and table when the navigator opens; fetch children on expand. A Catalog field in the dialog to scope the tree. | Starburst 5.2.1 "Lazy Evaluation of Metadata" |
| P-5 | Broken-catalog tolerance: a connector that fails `SHOW SCHEMAS` must not blank the whole navigator. | Starburst 4.0.0 |
| P-6 | Regex filter for catalogs and schemas shown in the navigator. | Starburst 5.0.0 |
| P-7 | Native query (custom SQL as source) with the Power BI "native database queries" approval flow. | Starburst 5.2.1 |
| P-8 | Connection-string passthrough field for extra keywords, rejecting confidential ones (`PWD`, `AccessToken`, `oauth2ClientSecret`). | Starburst 5.2.1 |
| P-9 | Role and session properties fields; a "use system proxy" toggle. | Starburst 5.3 |
| P-10 | Query cancellation when the user cancels a refresh or navigates away (cross-thread `SQLCancel`, O-13). | Starburst 5.3 |
| P-11 | On-premises data gateway: same connector and driver installed on the gateway host, custom-connector folder configured in the gateway settings, connection created under Settings > Manage connections and gateways, credentials stored by the gateway. The connector must implement `TestConnection`. No browser is available. Credential kinds that work for a custom connector: password, key, and OAuth for gateway admins only. Microsoft states that Kerberos through Windows authentication is not supported for custom connectors via the gateway, so there is no Kerberos SSO on this path; whether the generic ODBC connector with stored Windows credentials reaches the driver's SSPI code (A-7) is uncertain. DirectQuery needs a standard-mode gateway and allows one custom-connector source per model. | Starburst docs; Power BI `service-gateway-custom-connectors` |
| P-12 | Certificate handling exposed in the dialog: system trust store (default), custom PEM, and an explicit "accept self-signed" that maps to `TlsVerify=none`. | Starburst docs |

## 4. Non-functional requirements

| ID | Requirement |
|---|---|
| N-1 | Memory safety: the driver runs inside Excel and Power BI; a crash takes the host down. Buffer-overflow bugs already occurred in the C++ driver (trinodb #22, #43). Either use a memory-safe language or fuzz every buffer-writing path (`SQLGetData`, `SQLBindCol`, diagnostics, `SQLGetInfo` string returns). |
| N-2 | Threading: `SQLCancel` from another thread against a blocked statement (O-13); connection pooling compatible; multiple statements per connection sequentially; multiple connections in parallel from one process (Power BI opens several). |
| N-3 | Throughput: stream rows from the JSON pages without materialising the full result; block fetch of 10 M rows of 10 columns should be bounded by network, not driver CPU. Publish a benchmark against the same query via the CLI. |
| N-4 | Startup: `SQLDriverConnect` to first row of `SELECT 1` under 500 ms on a warm cluster (excluding OAuth login). |
| N-5 | Supported Trino versions: the latest release (484 today) and a stated floor, tested against both. Trino has no LTS line (that is a Starburst Enterprise concept), so the floor is a number this project picks (§6). It decides real behaviour: inline `DESCRIBE OUTPUT` needs 481 (F-12), spooling 466 (F-6), `EXECUTE IMMEDIATE` 418 (S-2); the JDBC documentation says "Versions before 350 are not supported" (`trino:docs/src/main/sphinx/client/jdbc.md:23-25`), without saying whether it means driver or server versions. |
| N-6 | Diagnostics: every failure has an SQLSTATE, the Trino error code, the Trino query ID, and the message; the log at `debug` records every request and header (secrets redacted). |
| N-7 | Supply chain: reproducible build in CI, Authenticode signing (W-11), dependency audit; SBOM and OpenSSF Scorecard later. |
| N-8 | License: Apache-2.0, matching Trino. |

## 5. Test strategy

- Unit tests for type conversion (every Trino type × every C type) and literal
  serialisation, including negative sub-second intervals, decimal(38,0), timestamp(12),
  timezones with historical offsets, empty strings, NULL in every type, `SQL_OV_ODBC2`
  type codes.
- Integration tests in CI against Trino in Docker on Linux runners, at both ends of the
  version range. GitHub-hosted Windows runners cannot run service or job containers, and
  Trino does not start on Windows
  (`trino:core/trino-main/src/main/java/io/trino/server/TrinoSystemRequirements.java:104`),
  so a Windows job needs a Trino it can reach. WSL 2 on the `windows-2025` image does
  it: a distribution imported from an Ubuntu root filesystem runs Trino 484 and answers
  on `localhost` (observed 2027-01-01, WSL 3.0.5; whether GitHub supports WSL on
  hosted runners is uncertain, so the image can change under it).
- The unattended Windows run, `.github/workflows/windows-smoke.yml` with its checks in
  `smoke/`, needs no desktop application and takes about three minutes. It installs the
  released driver with the release's own `install.bat`, then observes it in three ways:
  through the Windows Driver Manager, calling the ODBC API from Python `ctypes` and asking
  the coordinator's `system.runtime.queries` what SQL arrived; through MSDASQL and ADO
  in 64-bit and 32-bit PowerShell, which ship with Windows; and through the Power BI
  connector of the same release, which `PQTest.exe` from the Power Query SDK tools loads
  into the mashup engine. There `--failOnFoldingFailure` refuses what does not fold, as
  DirectQuery does, and the SQL is again read back from the coordinator. PQTest is not
  Power BI Desktop: the Get Data dialog, the OAuth sign-in, report visuals and the Gateway
  stay untested. Its licence allows automated connector tests and forbids redistribution,
  so the job downloads it and uploads nothing from it. Most checks carry the claim
  they test, and a difference, or a check that cannot run, fails the job; the rest only
  record. The claims are copied into the scripts by hand, so editing §9 alone turns
  nothing red, and a new driver release is seen once the pin moves. Every download is
  pinned by SHA-256 in `smoke/assets.lock`. The ODBC half also runs on Linux under
  unixODBC, which is how the two Driver Managers were compared (O-2, O-7).
- Not in that run yet: a SQL Server linked server (W-10); a 32-bit driver, once
  one exists (a 32-bit Python or PowerShell on the same host loads it).
- Stackable's Windows suite is the model to start from: pyodbc and ctypes through the
  Windows Driver Manager on a Windows Server VM, Trino on the Linux host, run by hand,
  not in CI (`stackable-odbc-trino:integration-tests/windows/WINDOWS.md`). The only
  GUI it drives is the DSN dialog in the ODBC Data Source Administrator
  (`stackable-odbc-trino:integration-tests/windows/dsn_dialog_test.py:1-12`); no Excel,
  Power BI or Access. Its CI does run the unit tests on `windows-2022`
  (`stackable-odbc-trino:.github/workflows/build.yaml:112-115`).
- ODBC conformance: run the driver through `odbctest` from the Windows ODBC SDK and
  Microsoft's ODBC Test tool scripts; pyodbc test suite; `isql`.
- Application smoke tests, recorded manually per release: Excel 365 (32 and 64-bit,
  Get Data and Microsoft Query), Power BI Desktop import and DirectQuery, Power BI
  Gateway refresh under `PBIEgwService`, MSDASQL via a SQL Server linked server, Access
  linked table, Tableau Desktop, SSIS ODBC source.
- Fuzzing of the JSON response parser and the connection-string parser.
- Crash-free run under Application Verifier and PageHeap.

## 6. Open decisions

| Decision | Options | Assessment |
|---|---|---|
| Build, contribute, or adopt | (a) new driver; (b) contribute to trinodb/trino-odbc; (c) adopt Stackable, contribute the §9.2 gaps, and negotiate a trinodb home | (b) needs a rewrite of the fetch and Unicode layers, which is most of a driver, but it is the one with client credentials, device code, DPAPI, an x86 MSI and a Gateway deployment today. (c) is still the most complete base, and draft 2 overstated it: at v0.4.0 it fetches one row at a time and has no prepare-time metadata and no update counts, and a column without a size stops MSDASQL, next to the auth and packaging gaps (§9.2). The honest description is "vendor-owned, single-vendor-maintained, five months old, six releases between August and December 2026, Apache-2.0, no CLA, forkable". It has been run through the Driver Manager and MSDASQL, and its connector through PQTest (§5), not yet under Excel, MS Query or a Gateway host, and nobody has asked upstream whether it wants the §9.2 contributions. (a) only wins if (c) fails that run or upstream declines. |
| Language | C++ (trinodb, Simba), Rust (Stackable), Go via `-buildmode=c-shared` on top of trino-go-client | The Go option carries five independent risks that a spike under `isql` would not surface: a Go runtime inside a 32-bit Excel process (address-space reservation, GC threads); a DLL the Driver Manager may `FreeLibrary` (a Go DLL cannot be unloaded); a process-wide vectored exception handler inside a .NET host (the mashup container); cgo cross-toolchains for 386 and ARM64; and no CNG/Windows-store client-certificate support in `crypto/tls`. The spike must run under 32-bit Excel and the Gateway. Reusing trino-go-client is a development convenience, not a user benefit. |
| HTTP and TLS stack | WinHTTP on SChannel, reqwest on rustls (Stackable), reqwest on native-tls, libcurl (trinodb) | The choice is the HTTP stack, not only TLS. rustls with the platform verifier already gives the Windows store and revocation (W-5). WinHTTP adds proxy discovery (F-8), client certificates from the Windows store (A-8) and built-in Negotiate, but its Negotiate can fall back to NTLM, which A-7 forbids. Kerberos is its own SSPI package: it works over any stack by building the `Authorization: Negotiate` header by hand, so it does not decide this row. |
| Governance | trinodb org, own org, Stackable org | trinodb membership carries the "official" label users search for. A listing on trino.io is not automatic with it: the client-driver page lists only the Simba and Starburst ODBC drivers, not trinodb's own. |
| Power BI connector | ship with driver or separate repo | Stackable ships it in the driver archive. |
| Kerberos in v1 | keep A-7 and A-7b in v1; or move them behind client credentials | Draft 2 justified the largest v1 item with Gateway SSO, which Microsoft does not support for custom connectors (P-11). What remains is the AD-joined desktop: Excel, Tableau, SSIS, Power BI Desktop. Decide from who the first users are. |
| Interactive OAuth under Power BI | (a) driver-side browser flow (A-4); or (b) connector-side flow in M (P-3) | Draft 3 first kept (a) and deferred (b). Stackable does the opposite: its driver refuses (a) when the application connects with `SQL_DRIVER_NOPROMPT`, which its connector says is how Power BI connects (`stackable-odbc-trino:connector/StackableTrinoODBC.pq:32-34`), and it ships (b) (`stackable-odbc-trino:connector/StackableTrinoODBC.pq:526-535`). trinodb's driver opens the browser under Power BI regardless. On the adopt path (b) exists and (a) means changing an upstream design decision; (b) also is the flow the Power BI Service needs. That the engine passes `SQL_DRIVER_NOPROMPT` was Stackable's statement; the §5 run observed it in the mashup engine under PQTest (smoke `connector-noprompt`), not in Power BI Desktop itself. |
| Trino version floor | 350 (the number the JDBC documentation names), 418, 466, 481 | N-5. 481 allows prepare-time metadata in one round trip; a lower floor needs the `PREPARE` path as well (F-12). |
| Conformance claim | `SQL_OIC_CORE` with documented exceptions; or implement the missing Core items | O-6: data-at-execution, cursor names, input parameter arrays. |
| Type rows that name two types | uuid, varbinary | M-7, M-13. §3.6 is a contract: each row names one reported type before the first release. |

Next step before any of these is decided: run Stackable v0.4.0 through the §5 smoke tests
and record which fail. That turns §9 from "read in source" into "observed". It has two
parts:

- Needs desktop applications and a person at a Windows host: Excel 64-bit (Get Data and
  Microsoft Query), Power BI Desktop, a Gateway refresh, a SQL Server linked server.
  32-bit Excel cannot load today's x64-only build; that failure is known without running
  it.
- Runs unattended on a hosted Windows runner (§5): the release zip, the ODBC API through
  the Driver Manager, MSDASQL through ADO, and the Power BI connector through PQTest. Done
  2027-01-01; what it observed is in §9.1 and §9.2.

Also before deciding: ask upstream. Of the §9.2 gaps only MSI with signing (Stackable
issue #20) and native query (#19) have an issue in Stackable's tracker.

## 7. Version 1 cut

Target: about three months of work from the decision; Excel, Power BI Desktop, Power BI
Gateway; password, JWT, OAuth2 (one interactive flow on the desktop, client credentials
on the Gateway), Kerberos/SSPI (its place in v1 is open, §6). How the connector hands a
client id and secret to the driver on a Gateway is not specified by any kept `P-` row
(P-8 is deferred); that is a gap in this cut. Draft 2 wrote "ships in about
three months" on 2026-09-18; no work has started, and §9.2 lists more to do than it did
then, so the three months are unverified.

Stays: F-1..F-5, F-7, the system-proxy part of F-8, F-9, F-10, F-11, F-12; A-1..A-5, A-7,
A-7b, A-9, A-10, and of A-11 the machine-scope storage that W-4 depends on; T-1..T-4;
S-1..S-4, S-6..S-9 (S-5 as `SQL_TC_NONE`); O-1..O-16 less `SQLBrowseConnect` and
`ConfigDriverW`; M-1..M-17; C-1..C-8, each keyword arriving with the requirement it
configures; W-1 (x64 and x86, ARM64 only if the toolchain gives it for free), W-2 (MSI,
silent install; no winget), W-3, W-4, W-5, W-6, W-8, W-9 (file only), W-11; P-1, P-2, P-3
with one OAuth flow (which one is open, §6), P-4, P-5, P-7, P-10, P-11, P-12; N-1, N-2,
N-3 and N-7 apart from the parts named below, N-5, N-6, N-8.

Goes to a later release: F-6 (spooled protocol), F-8 beyond system proxy, A-6, A-8, the
rest of A-11, the other OAuth flow of P-3, S-5 transactions, the `{oj}`/`{escape}`/`{call}` part of
S-3, W-7, W-10, W-12, P-6, P-8, P-9, N-3 benchmark publication, N-4, N-7 SBOM and
Scorecard, `SQLBrowseConnect` and `ConfigDriverW`.

## 8. Sources and review

- https://github.com/trinodb/trino-odbc (README, issues 1–48, PRs 2–48; source read at
  v0.0.8: 57 entry points in 50 files under `src/driver`, `curl`, `nlohmann-json`, `gtest`
  via vcpkg)
- https://github.com/stackabletech/stackable-odbc-trino v0.4.0 and
  https://github.com/stackabletech/stackable-odbc-core v0.1.2 (source read 2027-01-01,
  §9), with `trino-rust-client` 0.13.0 from crates.io
  (https://github.com/nudibranches-tech/trino-rust-client)
- https://github.com/trinodb/trino at release 484: grammar, `client/trino-client`,
  `client/trino-jdbc`, the server's protocol and security packages, release notes
- https://github.com/skilld-labs/trino-odbc
- https://github.com/facebookarchive/presto-odbc
- https://docs.starburst.io/clients/odbc/odbc-v3/index.html
- https://docs.starburst.io/clients/odbc/odbc-v3/configuration.html
- https://docs.starburst.io/clients/odbc/odbc-v3/connection-string-keywords.html
- https://docs.starburst.io/clients/odbc/odbc-v3/mapping-v2-keywords.html
- https://docs.starburst.io/clients/powerbi.html
- https://insightsoftware.com/drivers/trino-odbc-jdbc/
- https://www.cdata.com/drivers/trino/
- https://trino.io/docs/current/develop/client-protocol.html
- https://trino.io/docs/current/client/jdbc.html
- https://trino.io/ecosystem/client-driver.html
- https://learn.microsoft.com/en-us/sql/odbc/reference (Unicode drivers, backward
  compatibility appendixes, `SQLSetStmtAttr`, `SQLGetData`, `SQLSetPos`, `SQLGetInfo`,
  connection pooling, Core interface conformance, registry entries; "Datetime Data Type
  Changes" and "SQLSTATE Mappings" and "Transfer Octet Length" read 2027-01-01)
- Smoke run of 2027-01-01 (§5): Stackable v0.4.0 x64 from its release zip on a hosted
  `windows-2025` runner against Trino 484 in WSL 2,
  https://github.com/slachiewicz/trino-odbc/actions/runs/53163567707, and with the Power BI
  connector under PQTest 2.160.2
  https://github.com/slachiewicz/trino-odbc/actions/runs/53175883726 (GitHub
  deletes old logs; a new run reproduces them); the ODBC checks also
  under unixODBC 2.3.12 on Linux
- https://learn.microsoft.com/en-us/power-bi/connect-data/service-gateway-custom-connectors
- https://learn.microsoft.com/en-us/power-query/handling-gateway-support
- https://learn.microsoft.com/en-us/power-query/odbc-parameters
- https://learn.microsoft.com/en-us/power-query/sdk-tools/pqtest-overview
- Power Query SDK tools 2.160.2 from NuGet (`Microsoft.PowerQuery.SdkTools`): the PQTest
  manual and the licence in the package, read 2027-01-01
- https://learn.microsoft.com/en-us/windows/msix/desktop/desktop-to-uwp-behind-the-scenes
- https://github.com/rustls/rustls-platform-verifier (README)
- https://signpath.org/terms and https://learn.microsoft.com/en-us/azure/trusted-signing/quickstart

Draft 1 was reviewed 2026-09-18 by a fresh-context reviewer; the corrections folded in
here are: Unicode driver detection and the `SQL_C_CHAR` conversion responsibility (O-1);
`01S02` option substitution (O-5); `SQLSetPos(SQL_POSITION)` with `SQL_GD_BLOCK` (O-7);
`SQL_OV_ODBC2` type codes (O-2); `DESCRIBE OUTPUT`/`INPUT` and `system.jdbc.*` (F-11,
F-12); cross-thread `SQLCancel` (O-13, N-2); the three timeouts (F-10); unbounded varchar
and interval mappings, and the nullability split (M-6, M-12, M-17); the mashup-container
process name (C-6); WiX `ODBCDriver`, `WOW6432Node`, per-machine only (W-2); 32-bit scope
(W-1); the two Power BI OAuth flows and SSPI thread impersonation (A-7, P-3);
`LimitClauseKind` (P-2); the 1 GB figure (P-1); Go runtime risks and the Stackable
assessment (§6); the v1 cut (§7). Claims the reviewer marked uncertain and which remain
unverified: Driver Manager gating of `SQL_ATTR_ASYNC_ENABLE` on `SQL_ASYNC_MODE`; MSIX
Office registry virtualisation (W-12).

Draft 2 was cross-checked 2027-01-01 by four fresh-context passes (Stackable source,
trinodb source, Trino source at 484, Microsoft and vendor documentation), each asked to
disprove rather than confirm; the findings that change a decision were then re-read in
source by the editor. Corrections folded into draft 3:

- Stale by three Stackable releases and one trinodb release: §1 and §9 moved from
  Stackable v0.1.2 to v0.4.0 and from trinodb v0.0.7 to v0.0.8; three new open-source
  drivers listed.
- Draft 2 errors about Stackable, from keyword searches taken as evidence: block
  cursors, `SQLSetPos(SQL_POSITION)`, `SQL_GD_BLOCK`, `SQL_OV_ODBC2` type codes,
  `SQLCancelHandle`, `SQL_ATTR_MAX_ROWS`, update counts (S-4), server warnings (S-8),
  cancel on close (S-6), batched parameters and `system.jdbc` metadata were listed as
  present and are not; the `LimitClauseKind` "bug" is not one, because the connector
  has had an `AstVisitor` override since before v0.1.0; "37 W exports", "35 k lines" and
  "3 076 unit tests" could not be reproduced.
- Draft 2 errors about trinodb: "38 of 57 entry points are stubs" (18 are); "targets
  Excel and Power BI Desktop only" (a Gateway deployment exists since v0.0.6); issue #30
  is not empty; PR #34 was withdrawn by its author, not closed by trinodb; issue #36 is
  about a development script, not the MSI.
- Trino: `partialCancelUri` is not a way to cancel (S-6); there is no privileges table
  in `system.jdbc` (F-11); `EXECUTE IMMEDIATE` dates from 418, not 431 (S-2); inline
  `DESCRIBE OUTPUT` since 481 (F-12); the capability and header lists were incomplete
  (F-3..F-5); Trino has no LTS line (N-5).
- Microsoft: Kerberos and non-admin OAuth do not work for custom connectors through the
  gateway (P-11, P-3), which removes draft 2's main reason for Kerberos in v1 (§6); the
  ODBC 2.x division of work between driver and Driver Manager (O-2); Power BI Desktop
  went 64-bit only in August 2025, not 2021 (W-1); hosted Windows runners cannot run
  Linux containers (§5); `LimitClauseKind` is not documented on the page draft 2 cited
  (P-2).
- Reasoning: "SChannel gives Kerberos for free" was wrong, and the Windows store and
  revocation do not need SChannel (W-5, §6); machine-scope DPAPI is not protection
  (A-11); Starburst V3 ships macOS and Linux and always checks revocation (§1, C-5).
- Internal: W-4 stayed in the v1 cut while A-11, which it depends on, was deferred; P-3
  stayed whole while the target named only the driver-side flow (§7). §3.4, §3.6 and
  §3.7 had no requirement IDs, so neither the cut nor the gap analysis could name
  their items; they are now `O-`, `M-` and `C-`.

Draft 3 itself was then read by one more fresh-context reviewer (2027-01-01), given only
the diff and the pinned sources and asked to disprove it. It found no §9.2 row wrong
about the source. Corrected after re-reading each finding in source: §9.3's work list
omitted kept rows, among them S-2, F-11 and W-3; the cut kept the driver-side OAuth flow
that Stackable refuses under Power BI and deferred the connector-side one it ships (now
an open decision, §6); "missing from every open-source option" was wrong for 32-bit
(§1); the limit-clause override was never a fix (§9.3); the `QueryTimeout` key is a
per-request timeout (F-10); Stackable cancels through the query-management endpoint
(§9.1); the retry split by request kind (F-2); twelve, not ten, entry points absent from
trinodb (§1); O-14 contradicted O-5; the spooling default (F-6), non-query
`DESCRIBE OUTPUT` (F-12) and the "350" floor (N-5) were stated more firmly than the
source allows.

Still uncertain after this pass, each marked where it stands: the code page for
`SQL_C_CHAR`; `01S02` for the isolation level; forward-only `SQLSetPos` with
`SQL_GD_BLOCK`; whether MS Query and Access are ODBC 2.x applications; per-user driver
registration under HKCU (W-2); Store Office (W-12); whether the `Kerberos` package's
token is accepted unwrapped (A-7); the generic ODBC connector with Windows credentials
on a gateway (P-11); the server default of `protocol.spooling.enabled` (F-6);
what `DESCRIBE OUTPUT` returns for DML (F-12); environment-variable proxies in Stackable
(F-8); whether `DELETE /v1/query/{id}` is open to every user (§9.1). The three new drivers in §1
were not read in source.

The unattended Windows run (2027-01-01, §5) then put the released v0.4.0 binary behind
some of the §9.2 rows. It agreed with A-2, F-11, O-1, O-6, O-7, S-2, S-4, S-6, S-8, S-9
and W-1, and with these parts of §9.1: cancel, the transaction capability (S-5), the
interval and `timestamp with time zone` types (M-11, M-12), and `01S02` substitution. It
corrected or added four things. O-2: the Microsoft Driver Manager does map the date and
time codes of `SQLDescribeCol` and `SQLColAttribute` for a 2.x application, which this
draft had left to the driver. M-6: a column without a size does not merely make MSDASQL
allocate badly, it fails the query; more types are affected, and the octet length is
wrong. F-12: a prepared ADO command over MSDASQL works without prepare-time metadata.
O-9 is a new gap row.

A fresh-context reviewer then read that change, the run log and the checks. It found
sentences that said more than was observed (O-2, O-9, M-6, linked servers, the list of
what was run), the octet-length error in M-6, and checks that could agree for the wrong
reason: any failure counted as the expected one, and a missing result file went
unnoticed. Both were corrected and the run repeated; the run cited above is the repeat.

The Power BI connector joined that run later the same day, under PQTest. It settled the
`SQL_DRIVER_NOPROMPT` question (§6, for the mashup engine, not for Desktop) and corrected
two rows: the `Catalog` field does not scope the navigator (P-4), and `TestConnection`
exists but fails with an anonymous credential and never uses `http` (P-3, P-11). P-2 is a
new gap row, for timestamps with microseconds. The first version of the long-value check
agreed for the wrong reason, because the engine folded the length into SQL; it now
measures the value that arrived. A fresh-context reviewer then read the change and found
no wrong citation, but checks that proved less than they said: several compared row counts
instead of values, the native query was tried on the navigator only, and the refused time
slicer had no control that folds. The checks were tightened and the run repeated. Its
worry that the engine compares every number as `DOUBLE`, and so confuses neighbours above
2^53, did not hold: there it casts to `BIGINT` (smoke `connector-bigint-filter`). The
`TIME` constant (P-2), which that run left open, was then tried in SQL on Trino 484 and
rounds like the `TIMESTAMP` one; a later run saw the connector return the wrong row for it
(https://github.com/slachiewicz/trino-odbc/actions/runs/53183117055).

Not run against a driver build: the rest of §9.1, the §9.2 rows without a smoke check,
the connector's OAuth sign-in, a linked server, and every desktop application.

## 9. Gap analysis: stackable-odbc-trino v0.4.0 against this spec

Source read 2027-01-01 at the commits in `upstreams.lock`: `stackable-odbc-trino` v0.4.0
(23 k lines of Rust), `stackable-odbc-core` v0.1.2 (98 k lines), and the protocol layer,
which since v0.4.0 is `trino-rust-client` 0.13.0 from crates.io: the third-party upstream
that Stackable had forked, and which took the fork's changes in that release. It runs
`reqwest` 0.13 on rustls with `rustls-platform-verifier`. The client crate's repository
has no tag for 0.13.0, so it is not in `upstreams.lock` and citations of it below are not
machine-checked. Fuzz targets, SBOMs, attested release assets, a Python integration suite
that CI runs on Linux against Trino 483 only, and a Windows VM suite that is run by hand
(`stackable-odbc-trino:integration-tests/windows/WINDOWS.md`). Toolchain: Rust 1.97.1; the
Windows release is cross-built for `x86_64-pc-windows-gnu` (MinGW), not MSVC.

Draft 2 of this section described v0.1.2 and was partly built on keyword searches; what
it got wrong is listed in §8.

### 9.1 Present, read in source

- Protocol: F-1; F-3 and F-4 except the session-authorization headers; F-5 with `PATH`
  and `PARAMETRIC_DATETIME`; F-6 spooling with json, zstd and lz4 (segments were never
  acknowledged until v0.4.0 fixed the HTTP method).
- Timeouts: the three ODBC attributes are distinct, as F-10 asks (login bounds the
  connect-time validation query, connection the per-request HTTP timeout, query a
  wall-clock timer that cancels); only the `LoginTimeout` connection-string key is an
  alias (§9.2).
- Auth: A-3 JWT; Basic over HTTPS; A-8 from one PEM file; a process-shared token for A-4.
- TLS: T-1 (`ca` mode needs an explicit PEM, documented), T-2 (platform roots and
  revocation through the Windows API), T-4.
- SQL: S-3 (`{fn}`, `{d}`, `{t}`, `{ts}`, `{oj}`, `{escape}`; `{call}` rejected with
  `HYC00`), S-5 transactions (`SQL_TC_DML`,
  `stackable-odbc-trino:src/backend.rs:2331-2344`), cancel through `SQLCancel`
  (`stackable-odbc-trino:src/backend/execute.rs:431-481`), which sends `DELETE
  /v1/query/{id}`, the query-management endpoint, not the `DELETE nextUri` of S-6
  (`trino-rust-client` 0.13.0 `src/client/mod.rs:938-948`); whether a user without
  kill-query rights on a secured cluster may call it was not checked.
- ODBC surface: Unicode-only exports; `01S02` substitution used consistently, including
  for what it does not implement; `SQL_ATTR_LOGIN_TIMEOUT`, `SQL_ATTR_CONNECTION_TIMEOUT`,
  `SQL_ATTR_QUERY_TIMEOUT`; a panic guard in the entry points read.
- Types: intervals as `SQL_WVARCHAR` carrying Trino's text; `timestamp with time zone` in
  the session zone since v0.2.0.
- Power BI connector: `SqlCapabilities`, `SQLGetInfo` and `SQLGetTypeInfo` overrides; an
  `AstVisitor` `LimitClause` that emits `OFFSET m LIMIT n`
  (`stackable-odbc-trino:connector/StackableTrinoODBC.pq:374-391`; the comment on line 68
  still says the opposite); OAuth2 sign-in in M since v0.3.0 (authorization code with
  PKCE, redirect to `oauth.powerbi.com`, verified by its authors in Desktop against
  Keycloak only); a `TestConnection` handler; a folding contract test. Observed under
  PQTest (§5): a password over HTTPS, with an authority that only the Windows store knows
  (smoke `connector-password`; before it is in the store the driver refuses it, smoke
  `untrusted-authority`) and with the host name checked (smoke `connector-certificate`); P-2 folding of filters on
  numbers, text, dates, timestamps to the millisecond, decimals, booleans and `time`, of
  `IN`, prefix, group, sum, inner join, top-N, skip and distinct, each with the right rows
  (smoke `connector-fold-*`, `connector-time-filter`). The connector refuses on purpose to
  compare a `time` column with a datetime, which is how its authors say Power BI writes a
  time slicer (`stackable-odbc-trino:connector/StackableTrinoODBC.pq:354-367`; smoke
  `connector-time-slicer`).
- Non-functional: N-1 (Rust, fuzzing), N-7 (SBOM, `cargo audit`, attestations), N-8.

Exported, bodies not read in this pass: `SQLDescribeParam` through `DESCRIBE INPUT`
(the other half of F-12), `SQLBrowseConnect`, `SQLMoreResults`,
`SQLNativeSql`, `SQLCopyDesc`, `SQL_C_NUMERIC` from the ARD, `SQL_ATTR_RESET_CONNECTION`,
`SQL_ATTR_METADATA_ID`, row-wise binding (moot with a one-row rowset), A-9, A-10, S-1,
S-7, N-2.

### 9.2 Missing or wrong, by impact

The word "smoke" and a check name in the Evidence column refer to the unattended Windows
run (§5): that part of the row was observed on the released v0.4.0 binary. A row without
one rests on the source alone.

| Spec ID | Gap | Evidence | Effort |
|---|---|---|---|
| A-7, A-7b | No Kerberos at all: no SSPI, SPNEGO or GSSAPI code in driver, core or client. The client's auth type has Basic, JWT and OAuth2 only, so this is a new auth path in a third-party crate plus a Windows-only SSPI module. | `trino-rust-client` 0.13.0 `src/auth/mod.rs:17-21`; `stackable-odbc-trino:src/backend.rs:1416-1457` | Large |
| O-7 | No block cursors: `SQL_ATTR_ROW_ARRAY_SIZE` other than 1 is substituted to 1 with `01S02`, `SQLSetPos` returns `HYC00` for every operation, `SQL_GD_BLOCK` is not claimed. Every application fetches row by row, which is the limit draft 2 held against trinodb and the opposite of N-3. Observed, with one difference: under the Microsoft Driver Manager the substitution returns `SQL_SUCCESS_WITH_INFO` and no diagnostic record can be read; under unixODBC the record is `01S02`. | `stackable-odbc-core:src/ffi/stmt_attr.rs:718-738`, `stackable-odbc-core:src/ffi/cursor.rs:1135-1192`, `stackable-odbc-trino:src/backend/info.rs:404-409`; smoke `row-array-size`, `block-fetch`, `setpos`, `getdata-extensions` | Large (core) |
| F-12 | `SQLPrepare` stores the SQL and runs nothing; `SQLNumResultCols` before `SQLExecute` returns success with a count of 0, so a query looks like a statement without a result. No `DESCRIBE OUTPUT`. Presumably breaks SSIS, linked servers, Access and any other tool that describes before executing; none of them was run. ADO over MSDASQL is not one of them: a prepared `ADODB.Command` with a bound parameter returned its row in the smoke run. | `stackable-odbc-trino:src/backend/execute.rs:321-324`, `stackable-odbc-trino:src/ffi_integration_tests.rs:2598`; smoke `prepare-metadata`, `prepare-on-server`, `prepared` | Medium |
| A-5 | No OAuth2 client-credentials flow in the driver; the v0.3.0 OAuth is interactive and lives in the Power BI connector. Blocks unattended Gateway and Report Server refresh with OAuth. | `stackable-odbc-trino:src/backend/types/connect_params.rs` (key list), `stackable-odbc-trino:src/backend.rs:1416-1457` | Medium |
| A-4, P-3 | The driver's browser flow is refused under `SQL_DRIVER_NOPROMPT`, which is how the mashup engine connects (observed under PQTest; the connector's own comments say the same of Power BI), so it serves only applications that prompt; v0.3.0 removed it from the connector and put the flow in M instead (§9.1). Which of the two v1 keeps is open (§6). | `stackable-odbc-trino:src/backend.rs:1434-1442`, `stackable-odbc-trino:connector/StackableTrinoODBC.pq:32-34`; smoke `connector-noprompt` | Design question |
| A-6 | No device-code flow. | same | Small |
| O-2 | ODBC 2.x: `SQL_OV_ODBC2` is stored and echoed and changes no answer; the authors took the mapping to be the Driver Manager's. Observed, that holds for the codes `SQLDescribeCol` and `SQLColAttribute` report, under the Microsoft Driver Manager as under unixODBC. It does not hold for the result set of `SQLColumns`, where a date column's `DATA_TYPE` stays 91 under both, nor for the one SQLSTATE tried under the Microsoft one, which passed `HY000` through where unixODBC gave `S1000`. Unreleased core maps the date/time codes in catalog result sets. | `stackable-odbc-core:src/types/odbc_version.rs:18-24`; smoke `odbc2-type-codes`, `odbc2-colattribute-codes`, `odbc2-catalog-codes`, `odbc2-sqlstate` | Small |
| M-6 | Unbounded `varchar`, `json`, `array`, `map`, `row`, and also `varbinary`, `uuid`, `ipaddress` and the intervals, have no column size: `SQLDescribeCol` reports 0 and, for the types tried, `SQL_DESC_LENGTH` reports `SQL_NO_TOTAL`; no `DefaultVarcharLength`. Those two answers are correct by the ODBC spec. `SQL_DESC_OCTET_LENGTH` is not: it multiplies the "no size" sentinel and reports 17179869180 (4294967295 for `varbinary`) where ODBC asks for `SQL_NO_TOTAL`. Observed through MSDASQL and ADO: executing a query that returns one such column fails with `E_FAIL` and an empty error collection (tried: `varchar`, `json`, `array`, `uuid`, `varbinary`). Integer, bigint, double, decimal, boolean, date and both timestamp types read, and so does `varchar(n)` for every n tried, 2048 and 1073741823 among them, so the missing size is what MSDASQL cannot take (the mashup engine under PQTest can: unbounded and bounded `varchar`, `json`, `array`, `uuid` and `varbinary` columns read, a 40000-character value whole), and a `DefaultVarcharLength` of 2048 should cure it. A table with a `varchar` column without a length therefore fails before F-12 matters, and a linked server (W-10), which goes through MSDASQL, presumably fails too. Excel, Access and SSIS also allocate from the reported size; not observed. | `stackable-odbc-trino:src/type_conversion.rs:462-486`, `stackable-odbc-core:src/types/column_size.rs:88-94`, `stackable-odbc-core:src/types/col_attr.rs:396-398`; smoke `unbounded-size`, `unbounded-octet-length`, `type-table`, `column-*`, `length-*`, `connector-read-*`, `connector-long-text` | Small |
| O-1 | `SQL_C_CHAR` is delivered as UTF-8 bytes regardless of the process code page. Non-ASCII text in ANSI applications (MS Query, Access, VBA, 32-bit ODBC apps) is mojibake unless the machine runs the UTF-8 code page. | `stackable-odbc-core:src/column_value.rs:237`; smoke `sql-c-char` | Medium |
| S-2 | Parameters are rendered into the SQL text as literals on the client; no `EXECUTE ... USING` or `EXECUTE IMMEDIATE`. `SQL_ATTR_PARAMSET_SIZE` above 1 is substituted to 1. | `stackable-odbc-trino:src/backend/params.rs:1-6`, `stackable-odbc-core:src/ffi/stmt_attr.rs:753`; smoke `parameters`, `paramset-size` | Medium |
| S-4 | `SQLRowCount` is always -1, for DML too: the update count is never read. | `stackable-odbc-trino:src/backend/execute.rs:770-774`; smoke `row-count` | Small |
| S-6 | Closing a cursor with unfetched rows drains every remaining page instead of cancelling, so a preview that stops early waits for the whole result. | `stackable-odbc-trino:src/backend/execute.rs:776-780`; smoke `close-cursor` | Small |
| S-9 | `SQL_ATTR_MAX_ROWS` other than 0 is substituted to 0 with `01S02`; all rows are returned. | `stackable-odbc-core:src/ffi/stmt_attr.rs:763-785`; smoke `max-rows` | Small |
| S-8 | Server warnings are not surfaced: a statement Trino answers with a `REDUNDANT_ORDER_BY` warning returns `SQL_SUCCESS` and no diagnostic record. No read of `warnings` was found in source. | smoke `server-warning` | Small |
| O-9 | A query error the server reports is posted as `HY000` with Trino's error code as the native error, unless it is a cancellation (`HY008`) or a refused permission (`28000`, and there the native code is lost). A syntax error, a missing table and a missing column are not `42000`, `42S02` and `42S22`, so an application that branches on SQLSTATE cannot tell them apart. Transport failures have states of their own (`08S01`, `HYT00`, `28000`). | `stackable-odbc-trino:src/backend.rs:371-460`; smoke `query-error-sqlstate` | Small |
| F-11 | `SQLTables` and `SQLColumns` query `information_schema` of one catalog, not `system.jdbc`; with a NULL or wildcard catalog only the session catalog is searched, and table types are hard-coded. Only the catalog and schema enumerations use `system.jdbc`. | `stackable-odbc-trino:src/backend/metadata.rs:81-101`, `stackable-odbc-trino:src/backend/metadata.rs:282-304`; smoke `metadata-source`, `open-schema` | Medium |
| O-6 | `SQLCancelHandle` is not exported. | `stackable-odbc-core:src/function_id.rs:308-311`; smoke `cancel-handle` | Small |
| P-3, P-11 | Connector credential kinds are `UsernamePassword`, `Implicit` and, since v0.3.0, `OAuth`. No `Key` (JWT) and no `Windows`. The Service and Gateway path of the OAuth flow is untested upstream. An anonymous credential works only when the `User` argument is given: without one the connector hands over an empty credential record, which the engine refuses ("No properties were defined") before Trino is asked. `TestConnection` passes the server, port, catalog and OAuth fields and nothing else, so it fails with every anonymous credential, and it always uses `https`, so it cannot test a source that needs `Protocol=http`. With a password over HTTPS it succeeds. | `stackable-odbc-trino:connector/StackableTrinoODBC.pq:526-532`, `stackable-odbc-trino:connector/StackableTrinoODBC.pq:305-314`, `stackable-odbc-trino:connector/StackableTrinoODBC.pq:499-522`; smoke `connector-info`, `connector-anonymous-no-user`, `connector-test-connection`, `connector-test-connection-anonymous` | Medium |
| P-2 | An equality filter on a timestamp with microseconds folds and silently misses its row, and would match a row at the rounded millisecond instead. The connector writes the constant as `CAST('… 03:04:05.6789010' as TIMESTAMP)`, and in Trino `TIMESTAMP` is `timestamp(3)`, so the value is rounded to milliseconds before the comparison; its comment that Trino takes the precision from the digits does not hold for a cast. A range filter gets the same rounded bound. Every `timestamp(6)` column is exposed. `TIMESTAMP(7)` in the cast finds the row, and Trino still reduces it to a plain comparison on the column (tried in SQL against Trino 484). The `TIME` constant has the same fault: `TIME` is `time(3)`, so a filter on a `time(6)` column misses the row with microseconds and returns the one at the rounded millisecond. `TIME(7)` finds the right row (in SQL against Trino 484). The other folding steps tried are right (§9.1). | `stackable-odbc-trino:connector/StackableTrinoODBC.pq:455-467`, `trino:docs/src/main/sphinx/language/types.md:694`, `trino:docs/src/main/sphinx/language/types.md:670`; smoke `connector-microsecond-filter`, `connector-time-microsecond-filter`, `connector-fold-filter-timestamp-fraction` | Small |
| P-4, P-6, P-7, P-8 | The connector's `Catalog` field is required (`stackable-odbc-trino:connector/StackableTrinoODBC.pq:112-115`) and does not scope the tree, so it is not the half of P-4 it looks like. Observed: the navigator opens on every catalog of the server, and that step is lazy (one read of `system.jdbc.catalogs`). Expanding the connection's catalog reads the names of all its tables to list the schemas. Expanding any other catalog shows nothing, because the driver answers a table lookup without a catalog from the session catalog (F-11). No catalog regex filter, no native-query entry (their issue #19; `Value.NativeQuery` is refused on the navigator and on a catalog), no connection-string passthrough. Roles and session properties exist as typed options (that part of P-9); two session properties in one option both reached Trino. | `stackable-odbc-trino:connector/StackableTrinoODBC.pq:479`, `stackable-odbc-trino:src/backend/metadata.rs:94-107`; smoke `connector-catalogs`, `connector-schemas`, `connector-other-catalog`, `connector-native-query-*`, `connector-session-properties` | Small each |
| W-2, W-11 | No MSI; `install.bat` registers through `odbcconf`. No Authenticode signing ("The published binaries are unsigned"); their issue #20. `.mez` only, no signed `.pqx`. | `stackable-odbc-trino:.github/workflows/release.yaml:157`, `stackable-odbc-trino:packaging/windows/install.bat` | Medium |
| W-1 | x64 only, cross-built with the GNU (MinGW) target. No 32-bit build, so 32-bit Excel, Access and MS Query cannot load it; no ARM64. Core's handle registry accounts for 32-bit pointers, but no 32-bit target is built or tested. | `stackable-odbc-trino:.github/workflows/release.yaml:78`, `stackable-odbc-core:src/handles/registry.rs:37`; smoke `open-32` | Small to medium |
| W-3 | `ConfigDSN` starts `powershell.exe -ExecutionPolicy Bypass` on a `configure-dsn.ps1` beside the DLL (WinForms) rather than showing a native dialog. Works; behaviour under an enforced execution policy is untested. | `stackable-odbc-trino:src/backend/setup.rs:284-285` | Medium to replace |
| A-11 | DSN secrets are stored as plain registry values (Save off by default). No DPAPI. | `stackable-odbc-trino:packaging/windows/configure-dsn.ps1:771` | Small |
| A-2 | Over plain `http` the password is dropped and the connection proceeds with the user name only; the application gets a log warning and no ODBC diagnostic, no refusal and no `AllowInsecurePassword`. | `stackable-odbc-trino:src/backend.rs:1645-1652`; smoke `password-over-http` | Small |
| C-7 | Logging is `ODBC_LOG_LEVEL`/`ODBC_LOG_FILE` environment variables only; no DSN or registry keys, no rotation; off by default, and to stderr when a level is set without a file. | `stackable-odbc-core:src/logging.rs:62-63` | Small |
| F-2 | `GET nextUri` is retried on 502/503/504 and connect or timeout errors; the initial `POST` only on a connect error or 503, which is what F-2 asks. HTTP 429 with `Retry-After` is not handled for either. | `trino-rust-client` 0.13.0 `src/client/mod.rs:251-283` | Small |
| F-7 | Response compression is never on: the HTTP client is built without gzip support. `DisableCompression` does send `Accept-Encoding: identity`. | `trino-rust-client` 0.13.0 `Cargo.toml` | Small |
| F-8 | Proxy: explicit HTTP/HTTPS with basic auth only. No WinHTTP or PAC detection, no bypass key, SOCKS rejected. With no `Proxy` key the HTTP client probably still honours `HTTPS_PROXY`/`NO_PROXY` from the environment (not read in source: uncertain). | `trino-rust-client` 0.13.0 `src/proxy.rs` | Small to medium |
| F-9 | Redirects are always followed (the HTTP client's default); there is no `AllowHttpRedirect`. | — (no such key) | Small |
| F-10 | The `QueryTimeout` connection-string key is the per-request HTTP timeout (default 30 s), not a query timeout, and `LoginTimeout` is an alias of it; no key sets the wall-clock query timer, only the statement attribute does. The attributes are distinct (§9.1). | `stackable-odbc-trino:src/backend/types/connect_params.rs:53-56`, `stackable-odbc-trino:src/backend/types/connect_params.rs:840-853` | Small |
| F-3, F-4 | No `X-Trino-Original-User`, `Set-Authorization-User`, `Reset-Authorization-User`; `SESSION_AUTHORIZATION` not advertised (consistent, so `SET SESSION AUTHORIZATION` fails cleanly). | `trino-rust-client` 0.13.0 `src/header.rs` | Small |
| C-4 | Absent: `IgnoreBrokenCatalog`, `AllowMetadataFromMultipleCatalogs`, `DatabaseAsSchema`, `MuteServerWarnings`, `AssumeLiteralUnderscoreInMetadataCalls`, `ValidateConnection`, `HostnameInCertificate`, `TypeNameParameters`, `CharEncoding`. | key list in `stackable-odbc-trino:src/backend/types/connect_params.rs` | Small each |
| A-8 | mTLS from one PEM file only; no PKCS#12, no Windows certificate store (rustls cannot use CNG keys). | `trino-rust-client` 0.13.0 `src/ssl.rs:40-55` | Medium |
| T-1 | A supplied `Certificate` replaces the platform roots in every verification mode. | `trino-rust-client` 0.13.0 `src/client/builder.rs:440-457` | Accept or switch stack |
| N-5 | Tested against one Trino version (483). | `stackable-odbc-trino:integration-tests/stack/compose.yaml:19` | Small |
| W-7, W-10 | No Tableau `.tdc`; linked servers untested (and presumably blocked by M-6 and F-12). | — | Small after M-6 and F-12 |
| Governance | Vendor org. The client is now a third-party crate from crates.io, so a protocol change such as Kerberos goes through a second upstream; core is still a git-tag dependency, not on crates.io. | `stackable-odbc-trino:Cargo.toml:41-48` | — |

### 9.3 What that means for the decision

Stackable is still the most complete open-source base: it is the only one that is a
Unicode driver, and transactions, escapes, spooling, diagnostics, fuzzing and a real test
suite are there. It is less complete than draft 2 said. The fetch path is one row at a
time, there is no prepare-time metadata, DML reports no row count and parameters are
inlined, so the ODBC core needs work as well as the edges. The gaps now cluster in five
places: the fetch and statement core (block cursors, `DESCRIBE OUTPUT`, row counts, real
parameter binding, cancel on close), Windows-native and unattended auth (Kerberos, client
credentials), the compatibility layer for Office and 2.x tools (`DefaultVarcharLength`,
code-page conversion, 2.x type codes, 32-bit build), metadata through `system.jdbc`, and
Windows packaging (MSI, signing, native DSN dialog).

Two things count for the adopt path that draft 2 did not record: upstream has released
six times between August and December 2026 and fixes what it finds (v0.4.0 corrected the
spooled-segment acknowledgement, `stackable-odbc-trino:CHANGELOG.md:23-26`), and it takes
contributions under Apache-2.0 with no CLA. One counts against: Kerberos and 429 handling
now land in a third-party client crate first.

To bring v0.4.0 to the §7 cut, every §9.2 row whose ID §7 keeps has to close. The Large
and Medium ones: block fetch (O-7), `DESCRIBE OUTPUT` (F-12), code-page conversion (O-1),
server-side parameters (S-2), `system.jdbc` metadata (F-11), client credentials (A-5), the
`Key` credential kind (P-3), an MSI with signing (W-2, W-11), a 32-bit target (W-1), a DSN
dialog that does not start PowerShell (W-3), and Kerberos if it stays in v1 (A-7, §6).
The Small ones: `DefaultVarcharLength` (M-6), which comes first because without it no
plain `varchar` reads through MSDASQL, the connector's timestamp constant (P-2), which
returns wrong results without an error, 2.x codes in catalog
result sets and 2.x SQLSTATEs (O-2), SQLSTATEs for query errors (O-9), update counts (S-4),
cancel on close (S-6), `SQL_ATTR_MAX_ROWS` (S-9), warnings (S-8), `SQLCancelHandle` (O-6),
429 retry (F-2), compression (F-7), system proxy (F-8), the redirect key (F-9), a real
`QueryTimeout` key (F-10), the authorization-user headers (F-3, F-4), the password over
`http` (A-2), machine-scope secret storage (A-11), logging keys (C-7), the behaviour keys
(C-4), catalog-scoped navigation and native query (P-4, P-7) and a second tested Trino version
(N-5). And one decision, not work: which interactive OAuth flow v1 keeps (A-4, §6). That
is more than the three months §7 allows for unless upstream does part of it, which is the
reason to ask upstream before planning (§6). The unattended half of the §5 smoke tests
has run against the unmodified v0.4.0 and bears out the rows it covers; before committing, run the
desktop half, so that what Excel, Power BI and a Gateway do is observed too.
