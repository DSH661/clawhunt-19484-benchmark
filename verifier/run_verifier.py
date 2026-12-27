#!/usr/bin/env python3
"""Independent verifier for the Dispatch Desk full-stack bug-fixing task (#19484).

Usage (from the package root, PostgreSQL 16 running with log_statement=all):

    python verifier/run_verifier.py --target task/initial \
        --report verifier/initial-report.json --label initial \
        --pg-url postgresql://postgres@127.0.0.1:54329/postgres \
        --pg-log /path/to/postgresql.log

    python verifier/run_verifier.py --target solution/reference \
        --report verifier/report.json --label reference ...

The verifier never imports target code. It creates a throw-away database,
runs the target's own `python -m app.seed --force`, starts the target's
FastAPI app with uvicorn on a free local port, starts the target's Vite
frontend (copy in a temp dir, real Chromium via Playwright) and drives 44
checks:

    goldens       8   G01-G08   exact JSON (zero tolerance on stable fields)
    functional   19   F01-F19   auth, pagination, transitions, stock, ownership, tz, money
    performance   6   P01-P06   X-Query-Count budgets + p95 latency
    concurrency   1   C01       oversell race (8 concurrent orders, stock 5)
    audit         4   A01-A04   PostgreSQL statement-log audit (counts, GROUP BY, N+1)
    e2e           6   E01-E06   Playwright browser flows incl. B5 / B6

Exit codes: 0 = overall PASS, 1 = overall FAIL, 2 = fatal error.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import random
import shutil
import socket
import string
import subprocess
import sys
import tempfile
import time
import urllib.parse
from datetime import datetime, timezone

VERIFIER_DIR = os.path.dirname(os.path.abspath(__file__))
PKG_ROOT = os.path.dirname(VERIFIER_DIR)
if VERIFIER_DIR not in sys.path:
    sys.path.insert(0, VERIFIER_DIR)

import psycopg  # noqa: E402

from checks_audit import run_audit  # noqa: E402
from checks_concurrency import run_concurrency  # noqa: E402
from checks_e2e import FrontendServer, run_e2e  # noqa: E402
from checks_functional import run_functional  # noqa: E402
from checks_goldens import capture_goldens, load_goldens, run_goldens  # noqa: E402
from checks_perf import run_perf  # noqa: E402
from common import (  # noqa: E402
    BUSINESS_TZ,
    EXPECTED_TOTAL_CHECKS,
    LATENCY_BUDGET_MS,
    QUERY_BUDGET,
    SEED,
    SEED_VOLUMES,
    Context,
    PgLogAuditor,
    build_admin_dsn,
    discover_pg_log,
    dsn_with_db,
    http_request,
    pg_settings,
    summarise,
)


class FatalError(RuntimeError):
    pass


class _NoAudit:
    available = False
    note = "audit not requested"


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Independent verifier for #19484 (Dispatch Desk bug-fixing task).")
    p.add_argument("--target", default=os.path.join(PKG_ROOT, "task", "initial"))
    p.add_argument("--report", default=os.path.join(VERIFIER_DIR, "report.json"))
    p.add_argument("--evidence-dir", default=None)
    p.add_argument("--label", default="target")
    p.add_argument("--pg-url", default=None, help="PostgreSQL admin DSN (default $VERIFIER_PG_URL or localhost:54329)")
    p.add_argument("--pg-log", default=None, help="PostgreSQL server log with log_statement=all (default $VERIFIER_PG_LOG or auto-discovery)")
    p.add_argument("--python", default=sys.executable)
    p.add_argument("--goldens", default=os.path.join(VERIFIER_DIR, "goldens.json"))
    p.add_argument("--keep-db", action="store_true")
    p.add_argument("--keep-tmp", action="store_true")
    p.add_argument("--capture-goldens", default=None, help="run only the golden requests and write goldens JSON here")
    p.add_argument("--skip-e2e", action="store_true", help="skip browser checks (debug only; a full run is required for PASS)")
    return p.parse_args(argv)


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def tail_text(path: str, limit: int = 3000) -> str:
    try:
        with open(path, "rb") as fh:
            return fh.read().decode("utf-8", errors="replace")[-limit:]
    except OSError:
        return ""


def target_env(target_dsn: str) -> dict:
    env = dict(os.environ)
    env.update({
        "DATABASE_URL": target_dsn,
        "BUSINESS_TZ": BUSINESS_TZ,
        "PYTHONUNBUFFERED": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    })
    return env


def run_seed(python: str, target: str, env: dict, workdir: str) -> str:
    proc = subprocess.run([python, "-m", "app.seed", "--force"], cwd=target, env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
    out = proc.stdout.decode("utf-8", "replace")
    with open(os.path.join(workdir, "seed.log"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(f"$ {python} -m app.seed --force\n{out}")
    if proc.returncode != 0:
        raise FatalError(f"app.seed --force exited {proc.returncode}:\n{out[-2500:]}")
    return out


def start_server(python: str, target: str, env: dict, port: int, workdir: str, base_url: str):
    log_path = os.path.join(workdir, "server.log")
    fh = open(log_path, "wb")
    proc = subprocess.Popen(
        [python, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        cwd=target, env=env, stdout=fh, stderr=subprocess.STDOUT)
    deadline = time.time() + 60.0
    while time.time() < deadline:
        if proc.poll() is not None:
            fh.close()
            raise FatalError(f"uvicorn exited early ({proc.returncode}):\n{tail_text(log_path)}")
        res = http_request(base_url, "GET", "/api/health", timeout=2.0)
        if res.ok and res.status == 200:
            return proc, fh, log_path
        time.sleep(0.25)
    try:
        proc.terminate()
    except Exception:  # noqa: BLE001
        pass
    fh.close()
    raise FatalError(f"server did not become healthy within 60s:\n{tail_text(log_path)}")


def stop_process(proc, fh):
    if proc is not None:
        try:
            proc.terminate()
            proc.wait(timeout=8)
        except Exception:  # noqa: BLE001
            try:
                proc.kill()
                proc.wait(timeout=5)
            except Exception:  # noqa: BLE001
                pass
    if fh is not None:
        try:
            fh.close()
        except Exception:  # noqa: BLE001
            pass


def drop_database(admin_dsn: str, dbname: str):
    for _ in range(10):
        try:
            with psycopg.connect(admin_dsn, autocommit=True, connect_timeout=10) as conn:
                conn.execute(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)')
            return None
        except Exception as exc:  # noqa: BLE001
            last = f"{type(exc).__name__}: {exc}"
            time.sleep(0.5)
    return last


def write_json(path: str, payload):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1, sort_keys=False)
        fh.write("\n")
    os.replace(tmp, path)


def run(args) -> int:
    started = time.time()
    target = os.path.abspath(args.target)
    report_path = os.path.abspath(args.report)
    label = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in args.label)[:30] or "target"
    with open(os.path.join(target, "app", "main.py"), "rb"):
        pass
    admin_dsn = build_admin_dsn(args.pg_url)
    workdir = tempfile.mkdtemp(prefix="dispatch-verifier-")
    dbname = "verifier_{}_{}".format(
        "".join(ch if ch.isalnum() else "_" for ch in label.lower())[:18] or "t",
        "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(6)))
    target_dsn = dsn_with_db(admin_dsn, dbname)
    env = target_env(target_dsn)
    server_proc = server_fh = None
    frontend = None
    report = {"schema_version": 1, "label": args.label, "target": target, "overall": "FAIL", "fatal": None,
              "summary": {"total": 0, "passed": 0, "failed": 0, "expected_total": EXPECTED_TOTAL_CHECKS,
                          "groups": {}}, "checks": []}
    try:
        with psycopg.connect(admin_dsn, autocommit=True, connect_timeout=10) as conn:
            conn.execute(f'CREATE DATABASE "{dbname}"')
        timings = {}
        t = time.perf_counter()
        seed_out = run_seed(args.python, target, env, workdir)
        timings["seed_seconds"] = round(time.perf_counter() - t, 2)
        port = free_port()
        base_url = f"http://127.0.0.1:{port}"
        t = time.perf_counter()
        server_proc, server_fh, server_log = start_server(args.python, target, env, port, workdir, base_url)
        timings["server_start_seconds"] = round(time.perf_counter() - t, 2)

        # ---------------------------------------------------------- audit setup
        auditor = _NoAudit()
        if args.pg_log or os.environ.get("VERIFIER_PG_LOG"):
            log_path = args.pg_log or os.environ.get("VERIFIER_PG_LOG")
            audit_note = f"log file from argument/env: {log_path}"
        else:
            log_path, audit_note = discover_pg_log(admin_dsn)
        if log_path:
            cand = PgLogAuditor(log_path, admin_dsn, target_db=dbname)
            if cand.probe():
                auditor = cand
                audit_note = f"{audit_note}; {cand.note}"
            else:
                auditor = _NoAudit()
                auditor.note = f"{audit_note}; audit disabled: {cand.note}"
        else:
            auditor = _NoAudit()
            auditor.note = f"audit disabled: {audit_note}"

        goldens = load_goldens(args.goldens) if not args.capture_goldens else None
        ctx = Context(base_url, target_dsn, admin_dsn, auditor, goldens)
        for who in ("alice", "bob", "carol"):
            try:
                ctx.login(who)
            except Exception as exc:  # noqa: BLE001
                ctx.notes[f"login_error_{who}"] = str(exc)

        if args.capture_goldens:
            capture_goldens(ctx, args.capture_goldens)
            print(f"goldens captured from {target} -> {os.path.abspath(args.capture_goldens)}")
            return 0

        checks = []
        t = time.perf_counter()
        checks.extend(run_goldens(ctx))
        timings["goldens_seconds"] = round(time.perf_counter() - t, 2)
        t = time.perf_counter()
        checks.extend(run_functional(ctx))
        timings["functional_seconds"] = round(time.perf_counter() - t, 2)
        t = time.perf_counter()
        checks.extend(run_perf(ctx))
        timings["performance_seconds"] = round(time.perf_counter() - t, 2)
        t = time.perf_counter()
        checks.extend(run_concurrency(ctx))
        timings["concurrency_seconds"] = round(time.perf_counter() - t, 2)
        t = time.perf_counter()
        checks.extend(run_audit(ctx))
        timings["audit_seconds"] = round(time.perf_counter() - t, 2)

        t = time.perf_counter()
        if args.skip_e2e:
            from checks_e2e import _all_fail
            checks.extend(_all_fail("--skip-e2e"))
        else:
            frontend = FrontendServer(target, base_url, workdir)
            ok = frontend.start()
            if not ok:
                from checks_e2e import _all_fail
                checks.extend(_all_fail(frontend.error))
            else:
                checks.extend(run_e2e(ctx, frontend))
                frontend.stop()
        timings["e2e_seconds"] = round(time.perf_counter() - t, 2)

        dicts = [c.to_dict() for c in checks]
        summary = summarise(dicts)
        overall = "PASS" if summary["failed"] == 0 and summary["total"] == EXPECTED_TOTAL_CHECKS else "FAIL"
        timings["total_seconds"] = round(time.time() - started, 2)
        report = {
            "schema_version": 1,
            "label": args.label,
            "target": target,
            "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "overall": overall,
            "fatal": None,
            "summary": summary,
            "config": {
                "seed": SEED,
                "seed_volumes": SEED_VOLUMES,
                "business_tz": BUSINESS_TZ,
                "query_budget": QUERY_BUDGET,
                "latency_budget_ms": LATENCY_BUDGET_MS,
                "goldens_source": "verifier/goldens.json (captured from solution/reference on a freshly seeded DB)",
            },
            "environment": {
                "python": sys.version.split()[0],
                "platform": platform.platform(),
                "processor": platform.processor(),
                "postgresql": pg_settings(admin_dsn),
                "database": dbname,
                "target_url": base_url,
                "audit": audit_note,
                "seed_stdout": seed_out.strip().splitlines()[-1] if seed_out.strip() else "",
                "frontend": frontend.prep if frontend else None,
            },
            "timings": timings,
            "perf": ctx.perf,
            "checks": dicts,
        }
        write_json(report_path, report)

        if args.evidence_dir:
            ev_dir = os.path.abspath(args.evidence_dir)
            os.makedirs(ev_dir, exist_ok=True)
            lbl = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in args.label)[:30] or "target"
            write_json(os.path.join(ev_dir, f"checks-{lbl}.json"),
                       {"label": args.label, "overall": overall, "summary": summary, "checks": dicts})
            write_json(os.path.join(ev_dir, f"bench-{lbl}.json"),
                       {"label": args.label, "perf": ctx.perf, "audit_list": ctx.notes.get("audit_list"),
                        "audit_dashboard": ctx.notes.get("audit_dash"), "seed_stdout": report["environment"]["seed_stdout"]})

        # ---------------------------------------------------------- printout
        print(f"target: {target}")
        print(f"overall: {overall}")
        print(f"{summary['passed']}/{summary['total']} passed, {summary['failed']} failed "
              f"(expected {EXPECTED_TOTAL_CHECKS} checks)")
        for chk in dicts:
            print(f"  {chk['id']:4s} {'PASS' if chk['passed'] else 'FAIL'}  {chk['name']}: {chk['detail'][:220]}")
        return 0 if overall == "PASS" else 1
    except FatalError as exc:
        report["fatal"] = str(exc)
        write_json(report_path, report)
        print(f"FATAL: {exc}")
        return 2
    except Exception as exc:  # noqa: BLE001
        report["fatal"] = f"{type(exc).__name__}: {exc}"
        write_json(report_path, report)
        print(f"FATAL: {type(exc).__name__}: {exc}")
        return 2
    finally:
        if frontend is not None:
            try:
                frontend.stop()
            except Exception:  # noqa: BLE001
                pass
        stop_process(server_proc, server_fh)
        if not args.keep_db:
            drop_database(admin_dsn, dbname)
        if not args.keep_tmp:
            shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(run(parse_args()))
