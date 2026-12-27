"""Shared helpers for the independent verifier of the Dispatch Desk task (#19484).

This module never imports target code: the target is treated as a black box
driven over HTTP, PostgreSQL (direct SQL for independent expectations) and a
real browser (Playwright).
"""
from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import psycopg

SEED = 20261227
BUSINESS_TZ = "Asia/Shanghai"
EXPECTED_TOTAL_CHECKS = 44

# Expected seed volumes (deterministic seed 20261227).
SEED_VOLUMES = {
    "users": 3,
    "warehouses": 5,
    "products": 8,
    "orders": 126,
    "order_items": 291,
    "inventory": 17,
}

# Query-count / latency budgets (also documented in task/TASK.md section 5).
QUERY_BUDGET = {
    "list_20": 8,
    "list_50": 8,
    "list_status": 8,
    "detail": 6,
    "dashboard": 12,
    "warehouses": 14,
    "create": 14,
}
LATENCY_BUDGET_MS = {"list_p95": 400.0, "dashboard_p95": 600.0}
WARMUP_REQUESTS = 3
SAMPLE_REQUESTS = 10

DEFAULT_PG_URL = "postgresql://postgres@127.0.0.1:54329/postgres"


# --------------------------------------------------------------------------- HTTP
class HttpResult:
    __slots__ = ("ok", "status", "body", "headers", "elapsed_ms", "error", "raw_len")

    def __init__(self, ok, status, body, headers, elapsed_ms, error, raw_len=0):
        self.ok = ok
        self.status = status
        self.body = body
        self.headers = headers
        self.elapsed_ms = elapsed_ms
        self.error = error
        self.raw_len = raw_len

    def header(self, name: str):
        name = name.lower()
        for k, v in self.headers.items():
            if k.lower() == name:
                return v
        return None

    def query_count(self):
        v = self.header("x-query-count")
        try:
            return int(v) if v is not None else None
        except (TypeError, ValueError):
            return None


def http_request(base_url, method, path, token=None, json_body=None, timeout=30.0) -> HttpResult:
    url = base_url + path
    data = None
    headers = {"Accept": "application/json"}
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            status = resp.status
            hdrs = dict(resp.headers.items())
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        status = exc.code
        hdrs = dict(exc.headers.items()) if exc.headers else {}
    except Exception as exc:  # noqa: BLE001
        return HttpResult(False, 0, None, {}, (time.perf_counter() - t0) * 1000.0,
                          f"{type(exc).__name__}: {exc}")
    elapsed = (time.perf_counter() - t0) * 1000.0
    body = None
    if raw:
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:  # noqa: BLE001
            body = None
    return HttpResult(True, status, body, hdrs, elapsed, None, len(raw))


# --------------------------------------------------------------------------- PostgreSQL
def build_admin_dsn(pg_url=None) -> str:
    return pg_url or os.environ.get("VERIFIER_PG_URL") or DEFAULT_PG_URL


def dsn_with_db(admin_dsn: str, dbname: str) -> str:
    parts = urllib.parse.urlsplit(admin_dsn)
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, "/" + dbname, parts.query, parts.fragment))


def db_connect(dsn: str, autocommit=True):
    return psycopg.connect(dsn, autocommit=autocommit, connect_timeout=10)


def pg_settings(admin_dsn: str) -> dict:
    info = {}
    try:
        with db_connect(admin_dsn) as conn:
            info["server_version"] = conn.execute("SHOW server_version").fetchone()[0]
            for name in ("data_directory", "log_directory", "log_filename", "logging_collector",
                         "log_statement", "timezone"):
                row = conn.execute(f"SHOW {name}").fetchone()
                info[name] = row[0] if row else None
    except Exception as exc:  # noqa: BLE001
        info["error"] = f"{type(exc).__name__}: {exc}"
    return info


def discover_pg_log(admin_dsn: str) -> tuple[str | None, str]:
    env = os.environ.get("VERIFIER_PG_LOG")
    if env and os.path.isfile(env):
        return env, f"from VERIFIER_PG_LOG={env}"
    info = pg_settings(admin_dsn)
    if info.get("error"):
        return None, f"settings error: {info['error']}"
    log_dir = info.get("log_directory") or ""
    if not os.path.isabs(log_dir):
        log_dir = os.path.join(info.get("data_directory") or "", log_dir)
    candidates = []
    if os.path.isdir(log_dir):
        for name in os.listdir(log_dir):
            if name.endswith(".log") or name == info.get("log_filename"):
                p = os.path.join(log_dir, name)
                try:
                    candidates.append((os.path.getmtime(p), os.path.getsize(p), p))
                except OSError:
                    pass
    if not candidates:
        return None, f"no log files under {log_dir!r}"
    candidates.sort()
    best = candidates[-1][2]
    return best, f"discovered {best} (collector={info.get('logging_collector')}, log_statement={info.get('log_statement')})"


STMT_RE = re.compile(r" LOG:  (statement|execute[^:]*): ")
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d+ \S+ \[\d+\] ")
TRIVIAL_SQL = {"", ";", "BEGIN", "COMMIT", "ROLLBACK", "END", "START TRANSACTION", "SELECT 1"}


def is_trivial_sql(sql: str) -> bool:
    """Transaction control and connection-pool noise is not a real statement."""
    s = " ".join(sql.split()).strip().rstrip(";").strip().upper()
    if s in TRIVIAL_SQL:
        return True
    for prefix in ("SET ", "RESET ", "SHOW ", "DISCARD ", "DEALLOCATE ", "SAVEPOINT ", "RELEASE SAVEPOINT ", "ROLLBACK TO"):
        if s.startswith(prefix):
            return True
    return False


class PgLogAuditor:
    """Reads the PostgreSQL server log between two marker statements.

    The verifier writes a marker query on its own admin connection, performs
    the HTTP request under test, writes an end marker, and then parses the
    log slice. Only statements logged by connections attached to the
    throw-away target database are kept (the server's log_line_prefix may
    not include the database name, and the server can be shared), so every
    counted statement came from the target's own server processes.
    """

    PID_RE = re.compile(r"\[(\d+)\]")

    def __init__(self, path: str, admin_dsn: str, target_db: str | None = None):
        self.path = path
        self.admin_dsn = admin_dsn
        self.target_db = target_db
        self.note = ""
        self.available = False

    def _db_pids(self) -> set[int]:
        if not self.target_db:
            return set()
        try:
            with db_connect(self.admin_dsn) as conn:
                rows = conn.execute("SELECT pid FROM pg_stat_activity WHERE datname = %s", (self.target_db,)).fetchall()
            return {int(r[0]) for r in rows}
        except Exception:  # noqa: BLE001
            return set()

    def probe(self) -> bool:
        if not self.path or not os.path.isfile(self.path):
            self.note = f"log file not found: {self.path!r}"
            return False
        info = pg_settings(self.admin_dsn)
        if str(info.get("log_statement", "")).lower() != "all":
            self.note = f"log_statement={info.get('log_statement')!r} (must be 'all')"
            return False
        try:
            res, lines = self.capture(
                lambda: http_request("http://127.0.0.1:9", "GET", "/nope", timeout=0.2)
            )
            del res
            # the probe itself only proves the markers can be located
            tok_probe = secrets.token_hex(3)
            with db_connect(self.admin_dsn) as conn:
                conn.execute(f"SELECT 'CLH_PROBE_{tok_probe}'")
            found = self._wait_for_token(tok_probe, 3.0)
            if not found:
                self.note = "marker statement not found in log (log lagging or wrong file)"
                return False
            self.available = True
            self.note = f"audit active on {self.path} ({len(lines)} probe lines)"
            return True
        except Exception as exc:  # noqa: BLE001
            self.note = f"probe error: {type(exc).__name__}: {exc}"
            return False

    def _wait_for_token(self, token: str, timeout: float) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                size = os.path.getsize(self.path)
                with open(self.path, "rb") as fh:
                    fh.seek(max(0, size - 300_000))
                    if token.encode("ascii") in fh.read():
                        return True
            except OSError:
                pass
            time.sleep(0.1)
        return False

    def capture(self, fn):
        """Run fn() (an HTTP call) between two markers; return (result, stmt_lines)."""
        token = secrets.token_hex(5)
        pids = self._db_pids()
        with db_connect(self.admin_dsn) as conn:
            own_pid = int(conn.execute("SELECT pg_backend_pid()").fetchone()[0])
            pos = os.path.getsize(self.path)
            conn.execute(f"SELECT 'CLH_AUDIT_START_{token}'")
            result = fn()
            conn.execute(f"SELECT 'CLH_AUDIT_END_{token}'")
        pids |= self._db_pids()
        pids.discard(own_pid)
        end_token = f"CLH_AUDIT_END_{token}"
        deadline = time.time() + 4.0
        text = ""
        while time.time() < deadline:
            with open(self.path, "rb") as fh:
                fh.seek(pos)
                text = fh.read().decode("utf-8", errors="replace")
            if end_token in text:
                break
            time.sleep(0.1)
        lines = text.splitlines()
        start_i = end_i = None
        for i, line in enumerate(lines):
            if f"CLH_AUDIT_START_{token}" in line and start_i is None:
                start_i = i
            elif end_token in line and start_i is not None and end_i is None:
                end_i = i
        if start_i is None or end_i is None:
            return result, []
        # Re-assemble logical log records (a statement may span several lines).
        records = []
        for raw in lines[start_i + 1:end_i]:
            if TS_RE.match(raw) or not records:
                records.append(raw)
            else:
                records[-1] += "\n" + raw
        kept = []
        for rec in records:
            if not STMT_RE.search(rec):
                continue
            m = self.PID_RE.search(rec)
            if self.target_db is not None:
                if not m or int(m.group(1)) not in pids:
                    continue
            elif m and int(m.group(1)) == own_pid:
                continue
            kept.append(rec)
        return result, kept


def count_statements(lines) -> int:
    return len(lines)


def sql_only(lines) -> list[str]:
    """Extract the SQL text after the LOG: prefix of each statement line."""
    out = []
    for line in lines:
        m = STMT_RE.search(line)
        txt = line[m.end():] if m else line
        out.append(" ".join(txt.split()))
    return out


def real_statements(lines) -> list[str]:
    """SQL texts of real statements (transaction control / pool noise removed)."""
    return [s for s in sql_only(lines) if not is_trivial_sql(s)]


# --------------------------------------------------------------------------- checks
class Check:
    def __init__(self, cid: str, group: str, name: str, passed: bool, detail: str, evidence=None):
        self.cid = cid
        self.group = group
        self.name = name
        self.passed = bool(passed)
        self.detail = detail
        self.evidence = evidence

    def to_dict(self):
        d = {"id": self.cid, "group": self.group, "name": self.name,
             "passed": self.passed, "detail": self.detail}
        if self.evidence is not None:
            d["evidence"] = self.evidence
        return d


def make_check(cid, group, name, passed, detail, evidence=None) -> Check:
    return Check(cid, group, name, bool(passed), detail, evidence)


def summarise(checks: list[dict]) -> dict:
    groups: dict[str, dict] = {}
    for chk in checks:
        g = groups.setdefault(chk["group"], {"total": 0, "passed": 0, "failed": 0})
        g["total"] += 1
        if chk["passed"]:
            g["passed"] += 1
        else:
            g["failed"] += 1
    passed = sum(1 for c in checks if c["passed"])
    return {
        "total": len(checks),
        "passed": passed,
        "failed": len(checks) - passed,
        "expected_total": EXPECTED_TOTAL_CHECKS,
        "groups": groups,
    }


class Context:
    def __init__(self, base_url: str, target_dsn: str, admin_dsn: str, auditor, goldens):
        self.base_url = base_url
        self.target_dsn = target_dsn
        self.admin_dsn = admin_dsn
        self.auditor = auditor
        self.goldens = goldens
        self.tokens: dict[str, str] = {}
        self.notes: dict = {}
        self.perf: dict = {}

    # --- DB helpers
    def sql_all(self, sql: str, params=None):
        with db_connect(self.target_dsn) as conn:
            cur = conn.execute(sql, params) if params else conn.execute(sql)
            return cur.fetchall() if cur.description is not None else []

    def sql_one(self, sql: str, params=None):
        rows = self.sql_all(sql, params)
        return rows[0] if rows else None

    def sql_exec(self, sql: str, params=None):
        with db_connect(self.target_dsn) as conn:
            if params:
                conn.execute(sql, params)
            else:
                conn.execute(sql)

    # --- HTTP helpers
    def get(self, path, token=None, timeout=30.0):
        return http_request(self.base_url, "GET", path, token=token, timeout=timeout)

    def post(self, path, token=None, body=None, timeout=30.0):
        return http_request(self.base_url, "POST", path, token=token, json_body=body, timeout=timeout)

    def patch(self, path, token=None, body=None, timeout=30.0):
        return http_request(self.base_url, "PATCH", path, token=token, json_body=body, timeout=timeout)

    def login(self, username: str, password: str = "secret") -> str:
        r = self.post("/api/auth/login", body={"username": username, "password": password})
        if r.status != 200 or not isinstance(r.body, dict) or "token" not in r.body:
            raise RuntimeError(f"login failed for {username}: status={r.status} body={r.body!r} err={r.error}")
        tok = r.body["token"]
        self.tokens[username] = tok
        return tok
