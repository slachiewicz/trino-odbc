#!/usr/bin/env python3
"""Observe a Trino ODBC driver through the platform Driver Manager.

Each check calls the ODBC API the way an application would, records what came
back, and compares it with what SPEC.md section 9.2 says the pinned driver
does. "agrees" means the spec's claim was observed; "DIFFERS" means the spec
or the driver has changed and one of them needs a look. Standard library only.

  python smoke/odbc_observe.py --host localhost --port 8080 --out odbc.json

Needs a Trino with the `memory` and `tpch` catalogs and no authentication.
"""

import argparse
import ctypes
import json
import re
import sys
import threading
import time
import urllib.request
import uuid
from ctypes import byref, c_short, c_ssize_t, c_size_t, c_int, c_void_p, c_ushort

WINDOWS = sys.platform == "win32"
odbc = ctypes.windll.odbc32 if WINDOWS else ctypes.CDLL("libodbc.so.2")

SQL_SUCCESS, SQL_SUCCESS_WITH_INFO, SQL_NO_DATA, SQL_ERROR = 0, 1, 100, -1
SQL_HANDLE_ENV, SQL_HANDLE_DBC, SQL_HANDLE_STMT = 1, 2, 3
SQL_NTS = -3
SQL_NO_TOTAL = -4
SQL_NULL_DATA = -1
SQL_ATTR_ODBC_VERSION = 200
SQL_OV_ODBC2, SQL_OV_ODBC3 = 2, 3
SQL_ATTR_MAX_ROWS, SQL_ATTR_PARAMSET_SIZE = 1, 22
SQL_ATTR_ROWS_FETCHED_PTR, SQL_ATTR_ROW_ARRAY_SIZE = 26, 27
SQL_C_CHAR, SQL_C_WCHAR, SQL_C_SLONG = 1, -8, -16
SQL_INTEGER, SQL_WVARCHAR, SQL_GUID = 4, -9, -11
SQL_TYPE_DATE, SQL_TYPE_TIMESTAMP = 91, 93
SQL_CLOSE = 0
SQL_PARAM_INPUT = 1
SQL_DRIVER_NAME, SQL_DRIVER_VER, SQL_DBMS_VER, SQL_DRIVER_ODBC_VER = 6, 7, 18, 77
SQL_TXN_CAPABLE, SQL_GETDATA_EXTENSIONS = 46, 81
SQL_GD_BLOCK = 4
SQL_API_SQLCANCELHANDLE = 1550
SQL_DESC_CONCISE_TYPE, SQL_DESC_DISPLAY_SIZE, SQL_DESC_LENGTH, SQL_DESC_OCTET_LENGTH = 2, 6, 1003, 1013

NAMES = {0: "SQL_SUCCESS", 1: "SQL_SUCCESS_WITH_INFO", 100: "SQL_NO_DATA", -1: "SQL_ERROR",
         -2: "SQL_INVALID_HANDLE", 99: "SQL_NEED_DATA"}

for _name in ("SQLAllocHandle", "SQLFreeHandle", "SQLSetEnvAttr", "SQLDriverConnectW",
              "SQLDisconnect", "SQLGetDiagRecW", "SQLExecDirectW", "SQLPrepareW", "SQLExecute",
              "SQLNumResultCols", "SQLDescribeColW", "SQLFetch", "SQLGetData", "SQLFreeStmt",
              "SQLCloseCursor", "SQLSetStmtAttrW", "SQLGetStmtAttrW", "SQLGetInfoW",
              "SQLRowCount", "SQLBindParameter", "SQLBindCol", "SQLCancel", "SQLTablesW",
              "SQLColumnsW", "SQLGetFunctions", "SQLSetPos", "SQLColAttributeW"):
    getattr(odbc, _name).restype = c_short


def wide(text):
    """A NUL-terminated UTF-16 buffer, which is SQLWCHAR* on Windows and unixODBC alike."""
    data = text.encode("utf-16-le") + b"\0\0"
    return (c_ushort * (len(data) // 2)).from_buffer_copy(data)


def unwide(buf, chars):
    return bytes(buf)[: chars * 2].decode("utf-16-le", "replace")


def rc_name(rc):
    return NAMES.get(rc, str(rc))


def diag(kind, handle):
    """Every diagnostic record on a handle as (sqlstate, native error, message)."""
    out = []
    for rec in range(1, 9):
        state = (c_ushort * 6)()
        native = c_int()
        msg = (c_ushort * 1024)()
        length = c_short()
        rc = odbc.SQLGetDiagRecW(c_short(kind), c_void_p(handle), c_short(rec), state,
                                 byref(native), msg, c_short(1024), byref(length))
        if rc not in (SQL_SUCCESS, SQL_SUCCESS_WITH_INFO):
            break
        out.append((unwide(state, 5), native.value, unwide(msg, max(0, min(length.value, 1023)))))
    return out


def states(kind, handle):
    return [d[0] for d in diag(kind, handle)]


class Failed(Exception):
    pass


def check(rc, kind, handle, what):
    if rc not in (SQL_SUCCESS, SQL_SUCCESS_WITH_INFO):
        raise Failed(f"{what}: {rc_name(rc)} {diag(kind, handle)}")
    return rc


class Connection:
    def __init__(self, base, source, odbc_version=SQL_OV_ODBC3, extra=""):
        self.env = c_void_p()
        odbc.SQLAllocHandle(c_short(SQL_HANDLE_ENV), c_void_p(0), byref(self.env))
        odbc.SQLSetEnvAttr(self.env, c_int(SQL_ATTR_ODBC_VERSION), c_void_p(odbc_version), c_int(0))
        self.dbc = c_void_p()
        odbc.SQLAllocHandle(c_short(SQL_HANDLE_DBC), self.env, byref(self.dbc))
        out = (c_ushort * 2048)()
        out_len = c_short()
        text = f"{base};Source={source}{extra}"
        self.connect_rc = odbc.SQLDriverConnectW(self.dbc, c_void_p(0), wide(text), c_short(SQL_NTS),
                                                 out, c_short(2048), byref(out_len), c_ushort(0))
        self.connect_diag = diag(SQL_HANDLE_DBC, self.dbc.value)
        check(self.connect_rc, SQL_HANDLE_DBC, self.dbc.value, f"connect {source}")

    def stmt(self):
        handle = c_void_p()
        check(odbc.SQLAllocHandle(c_short(SQL_HANDLE_STMT), self.dbc, byref(handle)),
              SQL_HANDLE_DBC, self.dbc.value, "allocate statement")
        return handle

    def info_str(self, what):
        buf = (c_ushort * 512)()
        length = c_short()
        check(odbc.SQLGetInfoW(self.dbc, c_ushort(what), buf, c_short(1024), byref(length)),
              SQL_HANDLE_DBC, self.dbc.value, f"SQLGetInfo {what}")
        return unwide(buf, length.value // 2)

    def info_int(self, what, ctype=ctypes.c_uint):
        value = ctype()
        check(odbc.SQLGetInfoW(self.dbc, c_ushort(what), byref(value), c_short(ctypes.sizeof(value)),
                               c_void_p(0)), SQL_HANDLE_DBC, self.dbc.value, f"SQLGetInfo {what}")
        return value.value

    def run(self, sql):
        """Execute and return every row as text (None for NULL)."""
        stmt = self.stmt()
        try:
            check(execute(stmt, sql), SQL_HANDLE_STMT, stmt.value, sql[:60])
            return fetch_all(stmt)
        finally:
            odbc.SQLFreeHandle(c_short(SQL_HANDLE_STMT), stmt)

    def close(self):
        odbc.SQLDisconnect(self.dbc)
        odbc.SQLFreeHandle(c_short(SQL_HANDLE_DBC), self.dbc)
        odbc.SQLFreeHandle(c_short(SQL_HANDLE_ENV), self.env)


def execute(stmt, sql):
    return odbc.SQLExecDirectW(stmt, wide(sql), c_int(SQL_NTS))


def num_cols(stmt):
    count = c_short(-99)
    rc = odbc.SQLNumResultCols(stmt, byref(count))
    return rc, count.value


def get_text(stmt, col):
    buf = (c_ushort * 4096)()
    ind = c_ssize_t()
    rc = odbc.SQLGetData(stmt, c_ushort(col), c_short(SQL_C_WCHAR), buf, c_ssize_t(8192), byref(ind))
    if rc not in (SQL_SUCCESS, SQL_SUCCESS_WITH_INFO):
        raise Failed(f"SQLGetData col {col}: {rc_name(rc)} {diag(SQL_HANDLE_STMT, stmt.value)}")
    if ind.value == SQL_NULL_DATA:
        return None
    chars = 4095 if ind.value in (SQL_NO_TOTAL,) or ind.value > 8190 else ind.value // 2
    return unwide(buf, chars)


def fetch_all(stmt, limit=None):
    _, cols = num_cols(stmt)
    rows = []
    if cols <= 0:
        return rows
    while limit is None or len(rows) < limit:
        rc = odbc.SQLFetch(stmt)
        if rc == SQL_NO_DATA:
            break
        check(rc, SQL_HANDLE_STMT, stmt.value, "SQLFetch")
        rows.append([get_text(stmt, c) for c in range(1, cols + 1)])
    return rows


def describe(stmt, col):
    name = (c_ushort * 256)()
    name_len, sql_type, digits, nullable = c_short(), c_short(), c_short(), c_short()
    size = c_size_t()
    rc = odbc.SQLDescribeColW(stmt, c_ushort(col), name, c_short(256), byref(name_len),
                              byref(sql_type), byref(size), byref(digits), byref(nullable))
    if rc not in (SQL_SUCCESS, SQL_SUCCESS_WITH_INFO):
        return {"rc": rc_name(rc), "states": states(SQL_HANDLE_STMT, stmt.value)}
    signed = size.value - (1 << 64) if size.value >= (1 << 63) else size.value
    return {"name": unwide(name, name_len.value), "type": sql_type.value, "size": signed,
            "digits": digits.value, "nullable": nullable.value}


def col_attr(stmt, col, field):
    value = c_ssize_t(-99)
    rc = odbc.SQLColAttributeW(stmt, c_ushort(col), c_ushort(field), c_void_p(0), c_short(0),
                               c_void_p(0), byref(value))
    return value.value if rc in (SQL_SUCCESS, SQL_SUCCESS_WITH_INFO) else rc_name(rc)


def set_stmt_attr(stmt, attr, value):
    rc = odbc.SQLSetStmtAttrW(stmt, c_int(attr), c_void_p(value), c_int(0))
    found = states(SQL_HANDLE_STMT, stmt.value) if rc != SQL_SUCCESS else []
    now = c_size_t(0xDEAD)
    odbc.SQLGetStmtAttrW(stmt, c_int(attr), byref(now), c_int(ctypes.sizeof(now)), c_void_p(0))
    return rc, found, now.value


RUNNING = ("QUEUED", "PLANNING", "STARTING", "RUNNING", "FINISHING", "DISPATCHING", "WAITING_FOR_RESOURCES")


class Run:
    def __init__(self, base, server="http://localhost:8080"):
        self.base = base
        self.server = server
        self.results = []
        self.nonce = uuid.uuid4().hex[:8]
        self.observer = Connection(base, "smoke-observer")

    def source(self, name):
        return f"smoke-{name}-{self.nonce}"

    def server_warnings(self, sql):
        """The warning codes Trino returns for a statement, asked over its REST API."""
        request = urllib.request.Request(f"{self.server}/v1/statement", data=sql.encode(),
                                         headers={"X-Trino-User": "smoke", "X-Trino-Source": "smoke-observer"})
        codes = set()
        while True:
            with urllib.request.urlopen(request, timeout=60) as response:
                page = json.load(response)
            codes.update(w["warningCode"]["name"] for w in page.get("warnings", []))
            if "nextUri" not in page:
                return sorted(codes)
            request = page["nextUri"]

    def session_properties(self, query_id):
        """The system session properties Trino ran a query with, from its query-info endpoint."""
        request = urllib.request.Request(f"{self.server}/v1/query/{query_id}", headers={"X-Trino-User": "smoke"})
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)["session"]["systemProperties"]

    def queries(self, source):
        """What the coordinator has recorded so far for the queries one connection sent."""
        return self.observer.run("SELECT query, state, coalesce(error_code, '') FROM system.runtime.queries "
                                 f"WHERE source = '{source}' ORDER BY created")

    def server_saw(self, source, wait_for_end=False):
        """The same, once there is something to see, or once every query has ended."""
        rows = []
        for _ in range(40):
            rows = self.queries(source)
            if rows and not (wait_for_end and any(r[1] in RUNNING for r in rows)):
                break
            time.sleep(0.5)
        return rows

    def record(self, check_id, req, claim, observed, agrees, windows_only=False):
        if windows_only and not WINDOWS:
            agrees = None
        self.results.append({"id": check_id, "req": req, "claim": claim, "observed": observed,
                             "verdict": {True: "agrees", False: "DIFFERS", None: "info"}[agrees]})

    def attempt(self, check_id, req, fn):
        try:
            fn()
        except Exception as exc:  # a broken check is reported, not hidden
            self.results.append({"id": check_id, "req": req, "claim": "",
                                 "observed": f"check failed: {type(exc).__name__}: {exc}"[:600],
                                 "verdict": "ERROR"})


def identity(run):
    conn = Connection(run.base, run.source("identity"))
    ext = conn.info_int(SQL_GETDATA_EXTENSIONS)
    at_connect = [r[0] for r in run.server_saw(run.source("identity"), wait_for_end=True)]
    run.record("driver", "-", "", f"{conn.info_str(SQL_DRIVER_NAME)} {conn.info_str(SQL_DRIVER_VER)}, "
               f"ODBC {conn.info_str(SQL_DRIVER_ODBC_VER)}, server {conn.info_str(SQL_DBMS_VER)}, "
               f"Driver Manager: {'Windows odbc32' if WINDOWS else 'unixODBC'}", None)
    run.record("getdata-extensions", "O-7", "`SQL_GD_BLOCK` is not claimed",
               f"SQL_GETDATA_EXTENSIONS = {ext}", not ext & SQL_GD_BLOCK)
    run.record("connect-queries", "-", "", f"queries the driver sends when a connection opens: {at_connect}", None)
    txn = conn.info_int(SQL_TXN_CAPABLE, ctypes.c_ushort)
    run.record("txn-capable", "S-5", "transactions are there: `SQL_TXN_CAPABLE` = `SQL_TC_DML` (1)",
               f"SQL_TXN_CAPABLE = {txn}", txn == 1)
    supported = c_ushort(0xFFFF)
    rc = odbc.SQLGetFunctions(conn.dbc, c_ushort(SQL_API_SQLCANCELHANDLE), byref(supported))
    run.record("cancel-handle", "O-6", "`SQLCancelHandle` is not exported",
               f"SQLGetFunctions(SQL_API_SQLCANCELHANDLE) -> {rc_name(rc)}, supported = {supported.value}",
               supported.value == 0, windows_only=True)
    conn.close()


def block_cursor(run):
    conn = Connection(run.base, run.source("block"))
    stmt = conn.stmt()
    rc, found, now = set_stmt_attr(stmt, SQL_ATTR_ROW_ARRAY_SIZE, 100)
    run.record("row-array-size", "O-7",
               "`SQL_ATTR_ROW_ARRAY_SIZE` other than 1 is substituted to 1 with `SQL_SUCCESS_WITH_INFO`",
               f"set 100 -> {rc_name(rc)}, diagnostic records {found}, value now {now}",
               rc == SQL_SUCCESS_WITH_INFO and now == 1)
    fetched = c_size_t(0)
    odbc.SQLSetStmtAttrW(stmt, c_int(SQL_ATTR_ROWS_FETCHED_PTR), byref(fetched), c_int(0))
    values = (c_int * 100)()
    inds = (c_ssize_t * 100)()
    check(execute(stmt, "SELECT x FROM UNNEST(sequence(1, 250)) AS t(x)"), SQL_HANDLE_STMT, stmt.value, "exec")
    odbc.SQLBindCol(stmt, c_ushort(1), c_short(SQL_C_SLONG), values, c_ssize_t(4), inds)
    rc = odbc.SQLFetch(stmt)
    run.record("block-fetch", "O-7", "every application fetches row by row",
               f"with a 100-row array bound, the first SQLFetch -> {rc_name(rc)}, rows fetched = {fetched.value}",
               fetched.value == 1)
    rc = odbc.SQLSetPos(stmt, c_size_t(1), c_ushort(0), c_ushort(0))
    found = states(SQL_HANDLE_STMT, stmt.value) if rc != SQL_SUCCESS else []
    run.record("setpos", "O-7", "`SQLSetPos` returns `HYC00` for every operation",
               f"SQLSetPos(1, SQL_POSITION) -> {rc_name(rc)} {found}",
               rc == SQL_ERROR and "HYC00" in found, windows_only=True)
    conn.close()


def max_rows(run):
    conn = Connection(run.base, run.source("maxrows"))
    stmt = conn.stmt()
    rc, found, now = set_stmt_attr(stmt, SQL_ATTR_MAX_ROWS, 5)
    check(execute(stmt, "SELECT x FROM UNNEST(sequence(1, 10)) AS t(x)"), SQL_HANDLE_STMT, stmt.value, "exec")
    rows = len(fetch_all(stmt))
    run.record("max-rows", "S-9", "`SQL_ATTR_MAX_ROWS` other than 0 is substituted to 0 with `01S02`; all rows are returned",
               f"set 5 -> {rc_name(rc)} {found}, value now {now}; a 10-row query returned {rows} rows",
               rc == SQL_SUCCESS_WITH_INFO and "01S02" in found and now == 0 and rows == 10)
    conn.close()


def prepare_metadata(run):
    conn = Connection(run.base, run.source("prepare"))
    stmt = conn.stmt()
    check(odbc.SQLPrepareW(stmt, wide("SELECT 1 AS a, 'x' AS b"), c_int(SQL_NTS)),
          SQL_HANDLE_STMT, stmt.value, "SQLPrepare")
    rc, before = num_cols(stmt)
    first = describe(stmt, 1)
    check(odbc.SQLExecute(stmt), SQL_HANDLE_STMT, stmt.value, "SQLExecute")
    _, after = num_cols(stmt)
    run.record("prepare-metadata", "F-12",
               "`SQLNumResultCols` before `SQLExecute` returns success with a count of 0; no `DESCRIBE OUTPUT`",
               f"after SQLPrepare: SQLNumResultCols -> {rc_name(rc)}, {before} columns; SQLDescribeCol(1) -> "
               f"{first.get('rc', first)}; after SQLExecute: {after} columns",
               rc == SQL_SUCCESS and before == 0 and after == 2)
    conn.close()
    texts = [r[0] for r in run.server_saw(run.source("prepare"), wait_for_end=True)]
    run.record("prepare-on-server", "F-12", "no `DESCRIBE OUTPUT` is sent",
               f"the coordinator received: {texts}",
               any("SELECT 1 AS a" in t for t in texts) and not any("DESCRIBE" in t.upper() for t in texts))


def parameters(run):
    conn = Connection(run.base, run.source("param"))
    stmt = conn.stmt()
    check(odbc.SQLPrepareW(stmt, wide("SELECT ? AS p"), c_int(SQL_NTS)), SQL_HANDLE_STMT, stmt.value, "SQLPrepare")
    value = c_int(424242)
    check(odbc.SQLBindParameter(stmt, c_ushort(1), c_short(SQL_PARAM_INPUT), c_short(SQL_C_SLONG),
                                c_short(SQL_INTEGER), c_size_t(0), c_short(0), byref(value),
                                c_ssize_t(0), c_void_p(0)), SQL_HANDLE_STMT, stmt.value, "SQLBindParameter")
    check(odbc.SQLExecute(stmt), SQL_HANDLE_STMT, stmt.value, "SQLExecute")
    got = fetch_all(stmt)
    odbc.SQLFreeStmt(stmt, c_ushort(SQL_CLOSE))
    rc, found, now = set_stmt_attr(stmt, SQL_ATTR_PARAMSET_SIZE, 10)
    conn.close()
    texts = [r[0] for r in run.server_saw(run.source("param"), wait_for_end=True)]
    inlined = any("424242" in t for t in texts) and not any("EXECUTE" in t.upper() or "PREPARE" in t.upper()
                                                           for t in texts)
    run.record("parameters", "S-2", "parameters are rendered into the SQL text as literals on the client",
               f"bound 424242 to `SELECT ? AS p`, got {got}; the coordinator received: {texts}", inlined)
    run.record("paramset-size", "S-2", "`SQL_ATTR_PARAMSET_SIZE` above 1 is substituted to 1",
               f"set 10 -> {rc_name(rc)} {found}, value now {now}",
               rc == SQL_SUCCESS_WITH_INFO and "01S02" in found and now == 1)


def row_count(run):
    conn = Connection(run.base, run.source("rowcount"))
    table = f"memory.default.smoke_{run.nonce}"
    conn.run(f"CREATE TABLE {table} (a integer)")
    stmt = conn.stmt()
    check(execute(stmt, f"INSERT INTO {table} VALUES 1, 2, 3"), SQL_HANDLE_STMT, stmt.value, "INSERT")
    count = c_ssize_t(-99)
    rc = odbc.SQLRowCount(stmt, byref(count))
    odbc.SQLFreeHandle(c_short(SQL_HANDLE_STMT), stmt)
    stored = conn.run(f"SELECT count(*) FROM {table}")
    conn.run(f"DROP TABLE {table}")
    run.record("row-count", "S-4", "`SQLRowCount` is always -1, for DML too",
               f"INSERT of 3 rows: SQLRowCount -> {rc_name(rc)}, {count.value}; the table then held {stored[0][0]} rows",
               count.value == -1)
    conn.close()


def close_cursor(run):
    conn = Connection(run.base, run.source("close"))
    stmt = conn.stmt()
    check(execute(stmt, "SELECT * FROM tpch.tiny.lineitem"), SQL_HANDLE_STMT, stmt.value, "exec")
    fetch_all(stmt, limit=1)
    started = time.time()
    rc = odbc.SQLCloseCursor(stmt)
    elapsed = time.time() - started
    seen = run.server_saw(run.source("close"), wait_for_end=True)
    state = [(r[1], r[2]) for r in seen]
    run.record("close-cursor", "S-6",
               "closing a cursor with unfetched rows drains every remaining page instead of cancelling",
               f"fetched 1 of 60175 rows, SQLCloseCursor -> {rc_name(rc)} after {elapsed:.1f} s; "
               f"query state on the coordinator: {state}",
               bool(state) and state[-1][0] == "FINISHED")
    conn.close()


def cross_thread_cancel(run):
    conn = Connection(run.base, run.source("cancel"))
    stmt = conn.stmt()
    outcome = {}

    def blocked():
        started = time.time()
        rc = execute(stmt, "SELECT count(*) FROM tpch.sf10000.lineitem WHERE comment LIKE '%smoke%'")
        if rc in (SQL_SUCCESS, SQL_SUCCESS_WITH_INFO):
            rc = odbc.SQLFetch(stmt)
        outcome.update(rc=rc, states=states(SQL_HANDLE_STMT, stmt.value), seconds=time.time() - started)

    worker = threading.Thread(target=blocked, daemon=True)
    worker.start()
    time.sleep(4)
    cancel_rc = odbc.SQLCancel(stmt)
    worker.join(60)
    returned = not worker.is_alive()
    seen = run.server_saw(run.source("cancel"), wait_for_end=returned)
    state = [(r[1], r[2]) for r in seen]
    run.record("cross-thread-cancel", "O-13, P-10",
               "`SQLCancel` from another thread stops a blocked statement and the query on the coordinator",
               f"SQLCancel after 4 s -> {rc_name(cancel_rc)}; the blocked call returned: {returned} "
               f"({rc_name(outcome.get('rc'))} {outcome.get('states')} after {outcome.get('seconds', 0):.1f} s); "
               f"query state on the coordinator: {state}",
               returned and outcome.get("rc") == SQL_ERROR and bool(state) and state[-1][1] == "USER_CANCELED")
    if returned:
        conn.close()


def metadata_source(run):
    conn = Connection(run.base, run.source("meta"))
    stmt = conn.stmt()
    check(odbc.SQLTablesW(stmt, c_void_p(0), c_short(0), c_void_p(0), c_short(0), wide("%"), c_short(SQL_NTS),
                          c_void_p(0), c_short(0)), SQL_HANDLE_STMT, stmt.value, "SQLTables")
    tables = fetch_all(stmt)
    odbc.SQLFreeStmt(stmt, c_ushort(SQL_CLOSE))
    check(odbc.SQLColumnsW(stmt, wide("tpch"), c_short(SQL_NTS), wide("tiny"), c_short(SQL_NTS),
                           wide("nation"), c_short(SQL_NTS), wide("%"), c_short(SQL_NTS)),
          SQL_HANDLE_STMT, stmt.value, "SQLColumns")
    columns = fetch_all(stmt)
    conn.close()
    texts = [r[0] for r in run.server_saw(run.source("meta"), wait_for_end=True)]
    catalogs = sorted({t[0] for t in tables if t[0]})
    uses_info_schema = any("information_schema" in t.lower() for t in texts)
    uses_jdbc = any("system.jdbc.tables" in t.lower() or "system.jdbc.columns" in t.lower() for t in texts)
    run.record("metadata-source", "F-11",
               "`SQLTables` and `SQLColumns` query `information_schema` of one catalog, not `system.jdbc`",
               f"SQLTables(NULL, NULL, '%') returned {len(tables)} tables from catalogs {catalogs}; "
               f"SQLColumns(tpch.tiny.nation) returned {len(columns)} columns; the coordinator received: "
               f"{[t[:200] for t in texts]}",
               uses_info_schema and not uses_jdbc and len(catalogs) == 1)
    if columns:
        run.record("columns-nullable", "M-17", "`SQLColumns` reports the real nullability",
                   f"tpch.tiny.nation columns (name, DATA_TYPE, TYPE_NAME, COLUMN_SIZE, NULLABLE): "
                   f"{[(c[3], c[4], c[5], c[6], c[10]) for c in columns]}", None)


def warnings(run):
    conn = Connection(run.base, run.source("warn"))
    stmt = conn.stmt()
    sql = "SELECT a FROM (SELECT a FROM (VALUES 1, 2) AS t(a) ORDER BY a)"
    warned = run.server_warnings(sql)
    rc = execute(stmt, sql)
    fetched = odbc.SQLFetch(stmt)
    found = [] if rc == fetched == SQL_SUCCESS else diag(SQL_HANDLE_STMT, stmt.value)
    run.record("server-warning", "S-8", "server warnings are not surfaced",
               f"Trino answers the statement with warnings {warned} over REST; through the driver it -> "
               f"{rc_name(rc)}, SQLFetch -> {rc_name(fetched)} {found}",
               bool(warned) and rc == fetched == SQL_SUCCESS)
    conn.close()


def odbc2(run):
    conn = Connection(run.base, run.source("odbc2"), odbc_version=SQL_OV_ODBC2)
    stmt = conn.stmt()
    check(execute(stmt, "SELECT DATE '2026-01-02' AS d, TIMESTAMP '2026-01-02 03:04:05' AS ts"),
          SQL_HANDLE_STMT, stmt.value, "exec")
    types = [describe(stmt, c).get("type") for c in (1, 2)]
    run.record("odbc2-type-codes", "O-2",
               "for an ODBC 2.x application the Driver Manager turns the 91 and 93 the driver reports from "
               "`SQLDescribeCol` into the 2.x codes 9 and 11",
               f"with SQL_ATTR_ODBC_VERSION = SQL_OV_ODBC2, SQLDescribeCol reports date as {types[0]} and "
               f"timestamp as {types[1]}", types == [9, 11])
    concise = [col_attr(stmt, c, SQL_DESC_CONCISE_TYPE) for c in (1, 2)]
    run.record("odbc2-colattribute-codes", "O-2",
               "the Driver Manager maps the codes of `SQLColAttribute(SQL_DESC_CONCISE_TYPE)` too",
               f"with SQL_OV_ODBC2, SQLColAttribute(SQL_DESC_CONCISE_TYPE) reports date as {concise[0]} and "
               f"timestamp as {concise[1]}", concise == [9, 11])
    odbc.SQLFreeStmt(stmt, c_ushort(SQL_CLOSE))
    check(odbc.SQLColumnsW(stmt, wide("tpch"), c_short(SQL_NTS), wide("tiny"), c_short(SQL_NTS),
                           wide("orders"), c_short(SQL_NTS), wide("orderdate"), c_short(SQL_NTS)),
          SQL_HANDLE_STMT, stmt.value, "SQLColumns")
    data_type = [r[4] for r in fetch_all(stmt)]
    run.record("odbc2-catalog-codes", "O-2",
               "nothing maps the `DATA_TYPE` column of a catalog result set: an ODBC 2.x application reads 91 "
               "for a date column",
               f"with SQL_OV_ODBC2, SQLColumns reports DATA_TYPE {data_type} for tpch.tiny.orders.orderdate",
               data_type == ["91"])
    odbc.SQLFreeStmt(stmt, c_ushort(SQL_CLOSE))
    rc2 = execute(stmt, "SELECT FROM")
    state2 = states(SQL_HANDLE_STMT, stmt.value)
    conn.close()
    conn = Connection(run.base, run.source("odbc3"))
    stmt = conn.stmt()
    rc3 = execute(stmt, "SELECT FROM")
    state3 = states(SQL_HANDLE_STMT, stmt.value)
    run.record("odbc2-sqlstate", "O-2",
               "the Microsoft Driver Manager hands the driver's `HY000` to an ODBC 2.x application unchanged",
               f"a syntax error -> {rc_name(rc3)} {state3} for an ODBC 3.x application and {rc_name(rc2)} {state2} "
               "for an ODBC 2.x one (the 2.x form of HY000 is S1000)",
               state3 == ["HY000"] and state2 == ["HY000"], windows_only=True)
    conn.close()


def sqlstates(run):
    conn = Connection(run.base, run.source("sqlstate"))
    stmt = conn.stmt()
    seen = {}
    for name, sql in (("a syntax error", "SELECT FROM"),
                      ("a missing table", "SELECT * FROM memory.default.no_such_table"),
                      ("a missing column", "SELECT no_such_column FROM tpch.tiny.nation")):
        rc = execute(stmt, sql)
        records = diag(SQL_HANDLE_STMT, stmt.value)
        seen[name] = (rc_name(rc), [(d[0], d[1]) for d in records])
        odbc.SQLFreeStmt(stmt, c_ushort(SQL_CLOSE))
    run.record("query-error-sqlstate", "O-9",
               "syntax and name errors are posted as `HY000`, not `42000`, `42S02` or `42S22`, with Trino's "
               "error code as the native error",
               f"(SQLSTATE, native error): {seen}",
               all(v[1] and v[1][0][0] == "HY000" and v[1][0][1] > 0 for v in seen.values()))
    conn.close()


def ansi_text(run):
    conn = Connection(run.base, run.source("ansi"))
    stmt = conn.stmt()
    text = "Zażółć gęślą jaźń ü €"
    check(execute(stmt, f"SELECT '{text}'"), SQL_HANDLE_STMT, stmt.value, "exec")
    check(odbc.SQLFetch(stmt), SQL_HANDLE_STMT, stmt.value, "fetch")
    buf = ctypes.create_string_buffer(256)
    ind = c_ssize_t()
    rc = odbc.SQLGetData(stmt, c_ushort(1), c_short(SQL_C_CHAR), buf, c_ssize_t(256), byref(ind))
    got = buf.raw[: max(0, min(ind.value, 255))]
    page = f"cp{ctypes.windll.kernel32.GetACP()}" if WINDOWS else "utf-8"
    try:
        in_page = text.encode(page, "replace")
    except LookupError:
        in_page = b""
    which = ("UTF-8" if got == text.encode("utf-8") else f"the process code page ({page})" if got == in_page
             else "neither UTF-8 nor the process code page")
    run.record("sql-c-char", "O-1", "`SQL_C_CHAR` is delivered as UTF-8 bytes regardless of the process code page",
               f"process code page {page}; SQLGetData(SQL_C_CHAR) -> {rc_name(rc)}, {len(got)} bytes "
               f"{got.hex()}, which is {which}",
               got == text.encode("utf-8") and page not in ("cp65001", "utf-8"), windows_only=True)
    conn.close()


TYPES = [
    ("boolean", "true"), ("tinyint", "TINYINT '1'"), ("smallint", "SMALLINT '1'"), ("integer", "1"),
    ("bigint", "BIGINT '1'"), ("real", "REAL '1.5'"), ("double", "1.5e0"),
    ("decimal(38,10)", "CAST(1.5 AS decimal(38,10))"), ("varchar(10)", "CAST('x' AS varchar(10))"),
    ("char(5)", "CAST('x' AS char(5))"), ("varchar", "CAST('x' AS varchar)"), ("json", "JSON '{\"a\":1}'"),
    ("array(integer)", "ARRAY[1, 2]"), ("map(varchar,integer)", "MAP(ARRAY['k'], ARRAY[1])"),
    ("row(integer,varchar)", "ROW(1, 'a')"), ("varbinary", "X'0102'"), ("date", "DATE '2026-01-02'"),
    ("time(3)", "TIME '03:04:05.678'"), ("time(3) with time zone", "TIME '03:04:05.678 +01:00'"),
    ("timestamp(6)", "TIMESTAMP '2026-01-02 03:04:05.678901'"),
    ("timestamp(3) with time zone", "TIMESTAMP '2026-01-02 03:04:05.678 Europe/Warsaw'"),
    ("interval year to month", "INTERVAL '3' MONTH"), ("interval day to second", "INTERVAL '2' DAY"),
    ("uuid", "UUID '12151fd2-7586-11e9-8f9e-2a86e4085a59'"), ("ipaddress", "IPADDRESS '10.0.0.1'"),
]


def type_mapping(run):
    conn = Connection(run.base, run.source("types"))
    stmt = conn.stmt()
    select = ", ".join(f"{expr} AS c{i}" for i, (_, expr) in enumerate(TYPES))
    check(execute(stmt, f"SELECT {select}"), SQL_HANDLE_STMT, stmt.value, "exec")
    seen = {name: describe(stmt, i + 1) for i, (name, _) in enumerate(TYPES)}
    lengths = {name: (col_attr(stmt, i + 1, SQL_DESC_LENGTH), col_attr(stmt, i + 1, SQL_DESC_DISPLAY_SIZE),
                      col_attr(stmt, i + 1, SQL_DESC_OCTET_LENGTH)) for i, (name, _) in enumerate(TYPES)}
    row = fetch_all(stmt)[0]
    conn.close()
    table = "; ".join(f"{name}: type {d.get('type')}, size {d.get('size')}, digits {d.get('digits')}, "
                      f"nullable {d.get('nullable')}, as text {row[i]!r}"
                      for i, (name, d) in enumerate(seen.items()))
    run.record("type-table", "M-1..M-16", "", table, None)
    names = ("varchar", "json", "array(integer)", "map(varchar,integer)", "row(integer,varchar)")
    unbounded = {n: (seen[n].get("size"),) + lengths[n] for n in names}
    run.record("unbounded-size", "M-6",
               "unbounded `varchar`, `json`, `array`, `map`, `row` report column size 0 from `SQLDescribeCol` "
               "and `SQL_NO_TOTAL` (-4) from `SQLColAttribute`",
               f"(SQLDescribeCol size, SQL_DESC_LENGTH, SQL_DESC_DISPLAY_SIZE, SQL_DESC_OCTET_LENGTH): {unbounded}",
               all(v[0] == 0 and v[1] == SQL_NO_TOTAL for v in unbounded.values()))
    octets = {n: lengths[n][2] for n in names + ("varbinary", "uuid")}
    run.record("unbounded-octet-length", "M-6",
               "`SQL_DESC_OCTET_LENGTH` of a column without a size is a computed 4294967295 or 17179869180, where "
               "ODBC asks for `SQL_NO_TOTAL` (-4)",
               f"SQL_DESC_OCTET_LENGTH: {octets}", all(v in (4294967295, 17179869180) for v in octets.values()))
    run.record("uuid-type", "M-13", "Stackable reports uuid as `SQL_WVARCHAR` (-9)",
               f"uuid: {seen['uuid']}", seen["uuid"].get("type") == SQL_WVARCHAR)
    run.record("interval-type", "M-12", "Stackable maps intervals to `SQL_WVARCHAR` (-9)",
               f"year-month: {seen['interval year to month']}; day-second: {seen['interval day to second']}",
               seen["interval year to month"].get("type") == SQL_WVARCHAR
               and seen["interval day to second"].get("type") == SQL_WVARCHAR)
    tstz = seen["timestamp(3) with time zone"]
    run.record("timestamptz-type", "M-11", "`timestamp with time zone` is `SQL_TYPE_TIMESTAMP` (93)",
               f"{tstz}; as text {row[20]!r}", tstz.get("type") == SQL_TYPE_TIMESTAMP)


def password_over_http(run):
    conn = Connection(run.base, run.source("httppw"), extra=";Password=not-a-secret")
    run.record("password-over-http", "A-2",
               "over plain `http` the password is dropped and the connection proceeds with no ODBC diagnostic",
               f"connect with a Password over Protocol=http -> {rc_name(conn.connect_rc)} {conn.connect_diag}",
               conn.connect_rc == SQL_SUCCESS)
    conn.close()


def untrusted_authority(run):
    # Before smoke/windows/trust-ca.ps1 has run, nothing here knows the authority behind the HTTPS port.
    base = re.sub(r"Port=\d+;Protocol=http;", "Port=8443;Protocol=https;", run.base)
    try:
        Connection(base, run.source("untrusted"), extra=";Password=smoke-password").close()
        observed = "connected"
    except Failed as failure:
        observed = str(failure)
    run.record("untrusted-authority", "T-2", "a certificate from an authority the system does not know is refused",
               observed[:600], "08001" in observed and "UnknownIssuer" in observed)


CHECKS = [("driver", "-", identity), ("block-cursor", "O-7", block_cursor), ("max-rows", "S-9", max_rows),
          ("prepare-metadata", "F-12", prepare_metadata), ("parameters", "S-2", parameters),
          ("row-count", "S-4", row_count), ("close-cursor", "S-6", close_cursor),
          ("metadata-source", "F-11", metadata_source), ("server-warning", "S-8", warnings),
          ("query-error-sqlstate", "O-9", sqlstates),
          ("odbc2-type-codes", "O-2", odbc2), ("sql-c-char", "O-1", ansi_text),
          ("type-table", "M-1..M-16", type_mapping), ("password-over-http", "A-2", password_over_http),
          ("untrusted-authority", "T-2", untrusted_authority),
          ("cross-thread-cancel", "O-13, P-10", cross_thread_cancel)]


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--driver", default="stackable_odbc_trino")
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", default="8080")
    parser.add_argument("--out", default="odbc.json")
    args = parser.parse_args()
    base = (f"Driver={{{args.driver}}};Host={args.host};Port={args.port};Protocol=http;"
            "User=smoke;Catalog=memory;Schema=default")
    run = Run(base, f"http://{args.host}:{args.port}")
    for check_id, req, fn in CHECKS:
        run.attempt(check_id, req, lambda fn=fn: fn(run))
    with open(args.out, "w", encoding="utf-8") as out:
        json.dump({"suite": "odbc", "platform": sys.platform, "results": run.results}, out,
                  indent=1, ensure_ascii=False)
    for r in run.results:
        print(f"{r['verdict']:8} {r['req']:12} {r['id']}: {r['observed'][:300]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
