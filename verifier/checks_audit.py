"""Audit checks A01-A04: independent PostgreSQL statement-log audit.

A01  audit infrastructure works (statement log readable, markers locatable)
A02  one cold list request executes <= 8 SQL statements in the server log
A03  one cold dashboard request executes <= 12 statements and aggregates in SQL (GROUP BY)
A04  no N+1 pattern: order_items / products / warehouses are not re-queried per order
"""
from __future__ import annotations

from common import QUERY_BUDGET, make_check, real_statements

GROUP = "audit"

LIST_PATH = "/api/orders?page=4&page_size=20"
DASH_PATH = "/api/dashboard"


def _stmt_summary(lines):
    sqls = real_statements(lines)
    low = [s.lower() for s in sqls]
    return {
        "count": len(sqls),
        "order_items": sum(1 for s in low if "from order_items" in s or "join order_items" in s),
        "products": sum(1 for s in low if "from products" in s or "join products" in s),
        "warehouses": sum(1 for s in low if "from warehouses" in s or "join warehouses" in s),
        "group_by": sum(1 for s in low if "group by" in s),
    }


def run_audit(ctx) -> list:
    checks = []
    auditor = ctx.auditor
    alice = ctx.tokens.get("alice") or ctx.login("alice")
    if auditor is None or not getattr(auditor, "available", False):
        note = getattr(auditor, "note", "no auditor") if auditor else "no auditor"
        checks.append(make_check("A01", GROUP, "PostgreSQL statement-log audit available", False, note))
        for cid, name in (("A02", "cold list <= 8 statements in PG log"),
                          ("A03", "cold dashboard <= 12 statements + SQL GROUP BY"),
                          ("A04", "no N+1 pattern in PG log")):
            checks.append(make_check(cid, GROUP, name, False, f"audit unavailable: {note}"))
        return checks

    checks.append(make_check("A01", GROUP, "PostgreSQL statement-log audit available", True, auditor.note))

    try:
        r_list, lines_list = auditor.capture(lambda: ctx.get(LIST_PATH, token=alice))
        s_list = _stmt_summary(lines_list)
        ev_list = {"path": LIST_PATH, "http_status": r_list.status, **s_list,
                   "statements": [s[:300] for s in real_statements(lines_list)]}
        ctx.notes["audit_list"] = ev_list
        passed = r_list.status == 200 and 1 <= s_list["count"] <= QUERY_BUDGET["list_20"]
        checks.append(make_check(
            "A02", GROUP, "cold list <= 8 statements in PG log", passed,
            f"status={r_list.status} statements_in_pg_log={s_list['count']} (budget {QUERY_BUDGET['list_20']})", ev_list))

        r_dash, lines_dash = auditor.capture(lambda: ctx.get(DASH_PATH, token=alice))
        s_dash = _stmt_summary(lines_dash)
        ev_dash = {"path": DASH_PATH, "http_status": r_dash.status, **s_dash,
                   "statements": [s[:300] for s in real_statements(lines_dash)]}
        ctx.notes["audit_dash"] = ev_dash
        passed = r_dash.status == 200 and 1 <= s_dash["count"] <= QUERY_BUDGET["dashboard"] and s_dash["group_by"] >= 1
        checks.append(make_check(
            "A03", GROUP, "cold dashboard <= 12 statements + SQL GROUP BY", passed,
            f"status={r_dash.status} statements={s_dash['count']} (budget {QUERY_BUDGET['dashboard']}), "
            f"group_by_queries={s_dash['group_by']}", ev_dash))

        ev_n1 = {"order_items_selects": s_list["order_items"], "products_selects": s_list["products"],
                 "warehouses_selects": s_list["warehouses"]}
        problems = []
        if s_list["order_items"] > 3:
            problems.append(f"{s_list['order_items']} order_items statements in one list request")
        if s_list["products"] > 3:
            problems.append(f"{s_list['products']} products statements in one list request")
        if s_list["warehouses"] > 3:
            problems.append(f"{s_list['warehouses']} warehouses statements in one list request")
        checks.append(make_check(
            "A04", GROUP, "no N+1 pattern in PG log", not problems,
            f"order_items={s_list['order_items']}, products={s_list['products']}, warehouses={s_list['warehouses']} "
            f"statements in one 20-row list request (each must be <= 3)"
            + ((" | " + "; ".join(problems)) if problems else ""), ev_n1))
    except Exception as exc:  # noqa: BLE001
        while len(checks) < 4:
            cid = ["A01", "A02", "A03", "A04"][len(checks)]
            checks.append(make_check(cid, GROUP, "audit check", False, f"exception: {type(exc).__name__}: {exc}"))
    return checks
