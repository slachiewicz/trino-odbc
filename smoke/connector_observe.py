#!/usr/bin/env python3
"""Observe the Power BI connector through PQTest.exe, without Power BI.

PQTest evaluates a Power Query expression with the engine Power BI embeds and
the connector under test. Each check runs one expression, looks at the rows
that came back, and asks the coordinator which SQL arrived. Folding checks run
with --failOnFoldingFailure, which fails a query DirectQuery would refuse.
Windows only; needs PQTest.exe from the Power Query SDK tools, and a Trino with
the `memory` and `tpch` catalogs: no authentication on --port, and password
authentication (smoke/smoke-password) on --https-port with a certificate that
this machine trusts. smoke/start-trino.sh starts one.

  python smoke/connector_observe.py --pqtest PQTest.exe --mez StackableTrinoODBC.mez --out connector.json
"""

import argparse
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from odbc_observe import RUNNING, Run

KIND = "StackableTrinoODBC"
NOT_FOLDED = "fold the expression"  # "We couldn't fold the expression to the data source."
SUITE_TABLE = "pq"
WORKERS = 3  # evaluations at a time; each starts a PQTest and an engine process

# One row per value a filter below looks for, and one that it must leave out.
SETUP = [
    f"DROP TABLE IF EXISTS memory.default.{SUITE_TABLE}",
    f"""CREATE TABLE memory.default.{SUITE_TABLE} AS SELECT t.*, rpad('', 40000, 'x') AS long,
      9007199254740991 + id AS big,
      -- the second is the first, rounded to the millisecond
      CASE id WHEN 1 THEN TIME '03:04:05.678901' ELSE TIME '03:04:05.679000' END AS t6 FROM (VALUES
      (1, CAST('O''Brien' AS varchar), CAST('x' AS varchar(10)), DATE '2026-01-02',
       TIMESTAMP '2026-01-02 03:04:05.678', TIMESTAMP '2026-01-02 03:04:05.678901',
       TIMESTAMP '2026-01-02 03:04:05.678 Europe/Warsaw', TIME '03:04:05', CAST(1.50 AS decimal(10,2)),
       DOUBLE '1.5', true, JSON '{{"a":1}}', ARRAY[1, 2], UUID '12151fd2-7586-11e9-8f9e-2a86e4085a59', X'0102'),
      (2, CAST('Zażółć' AS varchar), CAST('y' AS varchar(10)), DATE '2026-02-03',
       TIMESTAMP '2026-02-03 04:05:06.789', TIMESTAMP '2026-02-03 04:05:06.789012',
       TIMESTAMP '2026-02-03 04:05:06.789 Europe/Warsaw', TIME '04:05:06', CAST(2.50 AS decimal(10,2)),
       DOUBLE '2.5', false, JSON '{{"a":2}}', ARRAY[3], UUID '22151fd2-7586-11e9-8f9e-2a86e4085a59', X'0304')
      ) AS t (id, text, short, d, ts3, ts6, tstz, t, amount, dbl, flag, js, arr, uid, bin)""",
]


class PQTest:
    def __init__(self, exe, mez, host, port, https_port, run, work):
        self.exe, self.mez, self.run, self.work = exe, mez, run, work
        self.host, self.port, self.https_port = host, port, https_port
        self.observer_lock = threading.Lock()

    def call(self, command, *args, env=None, stdin=None):
        done = subprocess.run([self.exe, command, "--extension", self.mez, *args], capture_output=True,
                              input=stdin and stdin.encode(), timeout=300, env={**os.environ, **(env or {})})
        text = done.stdout.decode("utf-8-sig", "replace").strip()
        try:
            return json.loads(text)
        except ValueError:
            error = done.stderr.decode("utf-8", "replace").strip()
            raise RuntimeError(f"{command} exited with {done.returncode}: {text[:400]} {error[:400]}") from None

    def store_credential(self, name, query, kind, properties):
        # PQTest reads the credential from stdin whenever that is not a console.
        answer = self.call("set-credential", "--queryFile", self.file(name, query), stdin=json.dumps({
            "AuthenticationKind": kind, "AuthenticationProperties": properties,
            "PrivacySetting": "None", "Permissions": []}))
        if answer.get("Status") != "Success":
            raise RuntimeError(f"set-credential: {answer}")
        return answer

    def source(self, name, catalog, options="", user='"smoke"'):
        return (f'{KIND}.Contents("{self.host}", {self.port}, "{catalog}", null, {user}, "http", '
                f'[Source = "{self.run.source("pq-" + name)}"{options}])')

    def https(self, host=None):
        """The arguments TestConnection itself passes: no user, no protocol, no options."""
        return f'{KIND}.Contents("{host or self.host}", {self.https_port}, "tpch")'

    def file(self, name, query):
        path = self.work / f"{name}.query.pq"
        path.write_text(query, encoding="utf-8")
        return str(path)

    def evaluate(self, name, body, catalog="memory", schema="default", options="", fold=False, env=None, user='"smoke"'):
        """Run `body`, an M expression over `T`, a function from table name to table."""
        query = (f"let\n    Source = {self.source(name, catalog, options, user)},\n"
                 f'    T = (name) => Source{{[Name = "{catalog}"]}}[Data]{{[Name = "{schema}"]}}[Data]{{[Name = name]}}[Data]\nin\n    {body}\n')
        args = ["--queryFile", self.file(name, query)] + (["--failOnFoldingFailure"] if fold else [])
        result = self.call("run-test", *args, env=env)
        result = result[0] if isinstance(result, list) else result
        for _ in range(40):
            with self.observer_lock:  # one ODBC connection, several worker threads
                queries = self.run.queries(self.run.source("pq-" + name))
            # PQTest has exited, so every query it caused is in the list; some may not have ended.
            if not any(q[1] in RUNNING for q in queries):
                break
            time.sleep(0.5)
        return Evaluation(result, queries)


class Evaluation:
    def __init__(self, result, queries):
        self.passed = result.get("Status") == "Passed"
        self.rows = result.get("Output") or []
        self.message = "" if self.passed else json.dumps(result.get("Details"), ensure_ascii=False)
        self.sql = [re.sub(r"\s+", " ", q[0]) for q in queries]
        # Metadata lookups and the connect-time probe are not what the expression asked for.
        self.data_sql = [s for s in self.sql if "information_schema" not in s and "system.jdbc" not in s
                         and "version()" not in s and not s.startswith("SHOW SCHEMAS FROM")]
        self.failed_sql = [q for q in queries if q[1] == "FAILED"]

    def __str__(self):
        outcome = f"{len(self.rows)} rows: {json.dumps(self.rows, ensure_ascii=False)[:300]}" if self.passed \
            else f"failed: {self.message[:400]}"
        errors = "".join(f"; Trino refused it with {q[2]}" for q in self.failed_sql)
        return f"{outcome}; SQL: {' ;; '.join(self.data_sql)[:900] or 'none'}{errors}"


def values(evaluation, column):
    return [row.get(column) for row in evaluation.rows]


def connector_loads(run, pq):
    info = pq.call("info")
    info = info[0] if isinstance(info, list) else info
    kinds = sorted(a["Kind"] for s in info["DataSources"] for a in s["AuthenticationInfos"])
    run.record("connector-info", "P-3", "credential kinds are `UsernamePassword`, `Implicit` and `OAuth`",
               f"{info['Name']} {info['Version']}, load error {info['ErrorStatus']}, credential kinds {kinds}; "
               f"members {json.dumps(info['Members'])[:500]}",
               info["ErrorStatus"] is None and kinds == ["Implicit", "OAuth", "UsernamePassword"])


def credential(run, pq):
    for name, catalog in (("credential", "memory"), ("credential-tpch", "tpch")):
        answer = pq.store_credential(name, pq.source("credential", catalog), "Anonymous", {})
    run.record("connector-credential", "P-3", "", f"anonymous credential stored: {json.dumps(answer)}", None)


def password_credential(run, pq):
    for name, host in (("password", None), ("password-ip", "127.0.0.1")):
        answer = pq.store_credential(name, pq.https(host), "UsernamePassword",
                                     {"Username": "smoke", "Password": "smoke-password"})
    run.record("connector-password-credential", "P-3", "", f"password credential stored: {json.dumps(answer)}", None)


def catalogs_over_https(pq, name, host=None):
    result = pq.call("run-test", "--queryFile", pq.file(name, f'Table.SelectColumns({pq.https(host)}, {{"Name"}})'))[0]
    return result["Status"] == "Passed", json.dumps(result.get("Output") or result.get("Details"), ensure_ascii=False)


def password_over_https(run, pq):
    passed, answer = catalogs_over_https(pq, "https")
    run.record("connector-password", "P-3, T-2", "a password credential connects over HTTPS when only the Windows "
               "store knows the authority", answer[:600], passed and '"tpch"' in answer)


def certificate_checked(run, pq):
    # The certificate names localhost and not 127.0.0.1.
    passed, answer = catalogs_over_https(pq, "https-ip", "127.0.0.1")
    run.record("connector-certificate", "T-2", "a server whose certificate does not fit its name is refused",
               answer[:600], not passed and "certificate" in answer.lower())


def test_connection(run, pq):
    answer = pq.call("test-connection", "--queryFile", pq.file("test-password", pq.https()))
    run.record("connector-test-connection", "P-11", "`TestConnection` succeeds with a password credential over HTTPS",
               json.dumps(answer, ensure_ascii=False)[:600], answer.get("Status") == "Success")


NO_PROPERTIES = "No properties were defined"


def test_connection_anonymous(run, pq):
    answer = pq.call("test-connection", "--queryFile", pq.file("test-anon", pq.source("credential", "memory")))
    run.record("connector-test-connection-anonymous", "P-11", "`TestConnection` fails with an anonymous credential, "
               "before Trino is asked", json.dumps(answer, ensure_ascii=False)[:600],
               answer.get("Status") == "Failure" and NO_PROPERTIES in json.dumps(answer))


def anonymous_without_user(run, pq):
    got = pq.evaluate("no-user", 'Table.SelectColumns(Source, {"Name"})', user="null")
    run.record("connector-anonymous-no-user", "P-3", "an anonymous credential without `User` fails in the engine, "
               "before Trino is asked", str(got), not got.passed and NO_PROPERTIES in got.message and not got.sql)


def navigation(name, claim, steps, wanted, reads_tables):
    def check(run, pq):
        got = pq.evaluate(name, f'Table.SelectColumns(Source{steps}, {{"Name"}})', catalog="tpch")
        run.record("connector-" + name, "P-4", claim,
                   f"{sorted(filter(None, values(got, 'Name')))} {got.message}; all SQL: {' ;; '.join(got.sql)[:900]}",
                   got.passed and wanted <= set(values(got, "Name"))
                   and any("system.jdbc.catalogs" in s for s in got.sql)
                   and any("information_schema.tables" in s for s in got.sql) == reads_tables)
    return check


def prompt_mode(run, pq):
    log = pq.work / "driver.log"
    got = pq.evaluate("prompt", 'Table.FirstN(T("nation"), 1)', catalog="tpch", schema="tiny",
                      env={"ODBC_LOG_LEVEL": "debug", "ODBC_LOG_FILE": str(log)})
    lines = [line for line in log.read_text(encoding="utf-8", errors="replace").splitlines()
             if "completion" in line.lower()] if log.exists() else []
    modes = sorted({m for line in lines for m in re.findall(r"completion=(?:Some\()?(\w+)", line)})
    run.record("connector-noprompt", "A-4, P-3", "the engine connects with `SQL_DRIVER_NOPROMPT`",
               f"DriverCompletion values the driver logged: {modes}; evaluation passed: {got.passed}",
               modes == ["NoPrompt"])


# Both rows, as each column should arrive. The session is in UTC, Warsaw is one hour ahead.
WANTED = {
    "text": ["O'Brien", "Zażółć"],
    "short": ["x", "y"],
    "d": ["2026-01-02", "2026-02-03"],
    "ts3": ["2026-01-02T03:04:05.678", "2026-02-03T04:05:06.789"],
    "ts6": ["2026-01-02T03:04:05.678901", "2026-02-03T04:05:06.789012"],
    "tstz": ["2026-01-02T02:04:05.678", "2026-02-03T03:05:06.789"],
    "t": ["03:04:05", "04:05:06"],
    "amount": [1.5, 2.5],
    "dbl": [1.5, 2.5],
    "flag": [True, False],
    "js": ['{"a":1}', '{"a":2}'],
    "arr": ["[1, 2]", "[3]"],
    "uid": ["12151fd2-7586-11e9-8f9e-2a86e4085a59", "22151fd2-7586-11e9-8f9e-2a86e4085a59"],
    "bin": ["AQI=", "AwQ="],
}


def read_column(column):
    def check(run, pq):
        got = pq.evaluate(f"read-{column}", f'Table.SelectColumns(T("{SUITE_TABLE}"), {{"id", "{column}"}})')
        run.record("connector-read-" + column, "M-6", "the column reads through the connector", str(got),
                   got.passed and {r.get("id"): r.get(column) for r in got.rows} == dict(zip((1, 2), WANTED[column])))
    return check


REGIONS = {0: "AFRICA", 1: "AMERICA", 2: "ASIA", 3: "EUROPE", 4: "MIDDLE EAST"}
TOTALS = {"F": 1035681023.49, "O": 1028376331.21, "P": 63339475.32}


def joined(e):
    return (sorted(values(e, "nationkey")) == list(range(25))
            and all(r["rk"] == r["regionkey"] and r["region"] == REGIONS[r["rk"]] for r in e.rows))


# name, expression, catalog and schema, what the SQL must contain, what the rows must satisfy
FOLDS = [
    ("filter-number", 'Table.SelectRows(T("nation"), each [nationkey] = 6)', "tpch.tiny", r"where",
     lambda e: values(e, "name") == ["FRANCE"]),
    ("filter-text", 'Table.SelectRows(T("nation"), each [name] = "FRANCE")', "tpch.tiny", r"where",
     lambda e: values(e, "name") == ["FRANCE"]),
    ("filter-in", 'Table.SelectRows(T("nation"), each List.Contains({"FRANCE", "CHINA"}, [name]))', "tpch.tiny", r"where",
     lambda e: sorted(values(e, "name")) == ["CHINA", "FRANCE"]),
    ("filter-prefix", 'Table.SelectRows(T("nation"), each Text.StartsWith([name], "UNITED"))', "tpch.tiny", r"where",
     lambda e: sorted(values(e, "name")) == ["UNITED KINGDOM", "UNITED STATES"]),
    ("filter-unsized-text", 'Table.SelectRows(T("pq"), each [text] = "O\'Brien")[[id]]', "memory.default", r"where",
     lambda e: values(e, "id") == [1]),
    ("filter-date", 'Table.SelectRows(T("pq"), each [d] = #date(2026, 1, 2))[[id]]', "memory.default", r"where",
     lambda e: values(e, "id") == [1]),
    ("filter-timestamp", 'Table.SelectRows(T("pq"), each [ts3] >= #datetime(2026, 2, 1, 0, 0, 0))[[id]]',
     "memory.default", r"where", lambda e: values(e, "id") == [2]),
    ("filter-timestamp-fraction", 'Table.SelectRows(T("pq"), each [ts3] = #datetime(2026, 1, 2, 3, 4, 5.678))[[id]]',
     "memory.default", r"where", lambda e: values(e, "id") == [1]),
    ("filter-decimal", 'Table.SelectRows(T("pq"), each [amount] = 1.5)[[id]]', "memory.default", r"where",
     lambda e: values(e, "id") == [1]),
    ("filter-boolean", 'Table.SelectRows(T("pq"), each [flag] = true)[[id]]', "memory.default", r"where",
     lambda e: values(e, "id") == [1]),
    ("group", 'Table.Group(T("nation"), {"regionkey"}, {{"n", each Table.RowCount(_), Int64.Type}})', "tpch.tiny",
     r"group by", lambda e: {r["regionkey"]: r["n"] for r in e.rows} == dict.fromkeys(range(5), 5)),
    ("sum", 'Table.Group(T("orders"), {"orderstatus"}, {{"s", each List.Sum([totalprice]), type number}})',
     "tpch.tiny", r"sum\(.*group by", 
     lambda e: {r["orderstatus"]: round(r["s"], 2) for r in e.rows} == TOTALS),
    ("join", 'Table.Join(T("nation")[[nationkey], [name], [regionkey]], "regionkey", '
             'Table.RenameColumns(T("region")[[regionkey], [name]], {{"regionkey", "rk"}, {"name", "region"}}), "rk", '
             'JoinKind.Inner)', "tpch.tiny", r"join", joined),
    ("top", 'Table.FirstN(Table.Sort(T("nation"), {{"name", Order.Ascending}}), 3)', "tpch.tiny",
     r"order by.*limit 3", lambda e: values(e, "name") == ["ALGERIA", "ARGENTINA", "BRAZIL"]),
    ("skip", 'Table.FirstN(Table.Skip(Table.Sort(T("nation"), {{"name", Order.Ascending}}), 2), 3)', "tpch.tiny",
     r"offset 2 limit 3", lambda e: values(e, "name") == ["BRAZIL", "CANADA", "CHINA"]),
    ("distinct", 'Table.Distinct(T("nation")[[regionkey]])', "tpch.tiny", r"distinct|group by",
     lambda e: sorted(values(e, "regionkey")) == list(range(5))),
]


def fold(name, body, where, shape, right):
    def check(run, pq):
        got = pq.evaluate(f"fold-{name}", body, *where.split("."), fold=True)
        folded = any(re.search(shape, s, re.I) for s in got.data_sql)
        run.record("connector-fold-" + name, "P-2", "this step folds to SQL that Trino runs, with the right rows",
                   str(got), got.passed and folded and right(got))
    return check


def time_filter(run, pq):
    got = pq.evaluate("time", f'Table.SelectRows(T("{SUITE_TABLE}"), each [t] = #time(3, 4, 5))[[id]]', fold=True)
    run.record("connector-time-filter", "P-2", "a filter on a `time` column folds and finds the row", str(got),
               got.passed and values(got, "id") == [1] and any("where" in s for s in got.data_sql))


def time_slicer(run, pq):
    # The connector's comments say a Power BI time slicer compares on this base date. The same
    # comparison on a date column is the control: it has to fold, or the refusal says nothing about `time`.
    def compare(name, column, value):
        return pq.evaluate(name, f'Table.SelectRows(T("{SUITE_TABLE}"), each DateTime.From([{column}]) = '
                           f'#datetime({value}))[[id]]', fold=True)
    got = compare("time-slicer", "t", "1899, 12, 30, 3, 4, 5")
    control = compare("date-slicer", "d", "2026, 1, 2, 0, 0, 0")
    run.record("connector-time-slicer", "P-2", "a `time` column compared as a datetime is refused, while a date column "
               "folds", f"time: {got} ## date: {control}",
               not got.passed and NOT_FOLDED in got.message and control.passed and values(control, "id") == [1])


def bigint_filter(run, pq):
    got = pq.evaluate("bigint", f'Table.SelectRows(T("{SUITE_TABLE}"), each [big] = 9007199254740993)[[id]]', fold=True)
    run.record("connector-bigint-filter", "P-2", "an equality filter on a bigint above 2^53 does not match its neighbour",
               str(got), got.passed and values(got, "id") == [2])


def microsecond_filter(run, pq):
    expression = f'Table.SelectRows(T("{SUITE_TABLE}"), each [ts6] = #datetime(2026, 1, 2, 3, 4, 5.678901))[[id]]'
    got = pq.evaluate("microseconds", expression, fold=True)
    run.record("connector-microsecond-filter", "P-2", "an equality filter on a `timestamp(6)` value with microseconds "
               "folds and silently finds no row", str(got),
               got.passed and got.rows == [] and any("where" in s for s in got.data_sql))


def time_microsecond_filter(run, pq):
    # The value is in row 1; row 2 holds it rounded to the millisecond.
    expression = f'Table.SelectRows(T("{SUITE_TABLE}"), each [t6] = #time(3, 4, 5.678901))[[id], [t6]]'
    got = pq.evaluate("time-microseconds", expression, fold=True)
    run.record("connector-time-microsecond-filter", "P-2", "an equality filter on a `time(6)` value with microseconds "
               "folds and silently returns the row at the rounded millisecond instead", str(got),
               got.passed and values(got, "id") == [2] and any("where" in s for s in got.data_sql))


def long_text(run, pq):
    # Measured here: the engine folds Text.Length, and then no long value is fetched.
    got = pq.evaluate("long", f'T("{SUITE_TABLE}")[[long]]')
    lengths = [len(v or "") for v in values(got, "long")]
    run.record("connector-long-text", "M-6", "a 40000-character `varchar` value arrives whole",
               f"lengths {lengths} {got.message[:400]}; SQL: {' ;; '.join(got.data_sql)}",
               got.passed and values(got, "long") == ["x" * 40000] * 2)


def other_catalog(run, pq):
    got = pq.evaluate("other-catalog", 'Table.SelectColumns(Source{[Name = "memory"]}[Data], {"Name"})', catalog="tpch")
    run.record("connector-other-catalog", "P-4, F-11", "expanding a catalog other than the one in the `Catalog` field "
               "shows nothing", f"{values(got, 'Name')} {got.message}; all SQL: {' ;; '.join(got.sql)[:900]}",
               got.passed and got.rows == [])


def not_foldable(run, pq):
    """The control: without it, a PQTest that ignores the option would make every fold pass."""
    got = pq.evaluate("control", 'Table.SelectRows(T("nation"), each Text.Reverse([name]) = "ECNARF")',
                      "tpch", "tiny", fold=True)
    run.record("connector-fold-control", "P-2", "an expression with no SQL counterpart is refused in folding mode",
               str(got), not got.passed and NOT_FOLDED in got.message)


def native_query(name, target):
    def check(run, pq):
        got = pq.evaluate("native-" + name, f'Value.NativeQuery({target}, "SELECT 42 AS answer")')
        run.record("connector-native-query-" + name, "P-7", "`Value.NativeQuery` is refused", str(got),
                   not got.passed and "Native queries aren't supported" in got.message)
    return check


def options(run, pq):
    got = pq.evaluate("session", 'Table.FirstN(T("nation"), 1)', "tpch", "tiny",
                      options=', SessionProperties = "query_max_run_time:11m;join_reordering_strategy:NONE"')
    with pq.observer_lock:
        seen = run.observer.run("SELECT query_id FROM system.runtime.queries "
                                f"WHERE source = '{run.source('pq-session')}' ORDER BY created DESC LIMIT 1")
    applied = run.session_properties(seen[0][0]) if seen else {}
    run.record("connector-session-properties", "P-9", "session properties are typed options, and all pairs apply",
               f"Trino ran the query with {applied}", got.passed and applied ==
               {"query_max_run_time": "11m", "join_reordering_strategy": "NONE"})


# These store the credential every other check uses, so they run first and in order.
FIRST = [
    ("connector-info", "P-3", connector_loads),
    ("connector-credential", "P-3", credential),
    ("connector-password-credential", "P-3", password_credential),
]
CHECKS = [
    ("connector-password", "P-3, T-2", password_over_https),
    ("connector-certificate", "T-2", certificate_checked),
    ("connector-test-connection", "P-11", test_connection),
    ("connector-test-connection-anonymous", "P-11", test_connection_anonymous),
    ("connector-anonymous-no-user", "P-3", anonymous_without_user),
    ("connector-catalogs", "P-4", navigation(
        "catalogs", "the navigator opens on every catalog, not only the one in the required `Catalog` field, "
        "and reads no table names", "", {"memory", "system", "tpch"}, False)),
    ("connector-schemas", "P-4", navigation(
        "schemas", "expanding the connection's catalog lists its schemas by reading all its table names",
        '{[Name = "tpch"]}[Data]', {"tiny", "sf1"}, True)),
    ("connector-tables", "P-4", navigation(
        "tables", "expanding a schema lists its tables",
        '{[Name = "tpch"]}[Data]{[Name = "tiny"]}[Data]', {"nation", "orders"}, True)),
    ("connector-other-catalog", "P-4, F-11", other_catalog),
    ("connector-noprompt", "A-4, P-3", prompt_mode),
    *[("connector-read-" + c, "M-6", read_column(c))
      for c in WANTED],
    ("connector-long-text", "M-6", long_text),
    ("connector-fold-control", "P-2", not_foldable),
    *[("connector-fold-" + f[0], "P-2", fold(*f)) for f in FOLDS],
    ("connector-time-filter", "P-2", time_filter),
    ("connector-time-slicer", "P-2", time_slicer),
    ("connector-microsecond-filter", "P-2", microsecond_filter),
    ("connector-time-microsecond-filter", "P-2", time_microsecond_filter),
    ("connector-bigint-filter", "P-2", bigint_filter),
    ("connector-native-query-navigator", "P-7", native_query("navigator", "Source")),
    ("connector-native-query-catalog", "P-7", native_query("catalog", 'Source{[Name = "memory"]}[Data]')),
    ("connector-session-properties", "P-9", options),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--pqtest", default=os.environ.get("PQTEST", "PQTest.exe"))
    parser.add_argument("--mez", required=True)
    parser.add_argument("--driver", default="stackable_odbc_trino")
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", default="8080")
    parser.add_argument("--https-port", default="8443")
    parser.add_argument("--out", default="connector.json")
    args = parser.parse_args()
    if args.host != "localhost":
        raise SystemExit(f"the HTTPS certificate names localhost, and the coordinator is at {args.host}")
    base = (f"Driver={{{args.driver}}};Host={args.host};Port={args.port};Protocol=http;"
            "User=smoke;Catalog=memory;Schema=default")
    run = Run(base, f"http://{args.host}:{args.port}")
    for sql in SETUP:
        run.observer.run(sql)
    with tempfile.TemporaryDirectory() as work:
        pq = PQTest(args.pqtest, args.mez, args.host, args.port, args.https_port, run, pathlib.Path(work))
        for check_id, req, fn in FIRST:
            run.attempt(check_id, req, lambda fn=fn: fn(run, pq))
        with ThreadPoolExecutor(WORKERS) as pool:
            for check_id, req, fn in CHECKS:
                pool.submit(run.attempt, check_id, req, lambda fn=fn: fn(run, pq))
    order = [c[0] for c in FIRST + CHECKS]
    run.results.sort(key=lambda r: order.index(r["id"]))
    with open(args.out, "w", encoding="utf-8") as out:
        json.dump({"suite": "connector", "platform": sys.platform, "results": run.results}, out,
                  indent=1, ensure_ascii=False)
    for r in run.results:
        print(f"{r['verdict']:8} {r['req']:12} {r['id']}: {r['observed'][:300]}".encode("ascii", "backslashreplace").decode())
    return 0


if __name__ == "__main__":
    sys.exit(main())
