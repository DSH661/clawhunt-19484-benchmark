"""Performance checks P01-P06: query-count budgets via X-Query-Count and p95 latency."""
from __future__ import annotations

import math

from common import LATENCY_BUDGET_MS, QUERY_BUDGET, SAMPLE_REQUESTS, WARMUP_REQUESTS, make_check

GROUP = "performance"


def p95(samples):
    s = sorted(samples)
    idx = max(0, min(len(s) - 1, math.ceil(0.95 * len(s)) - 1))
    return s[idx]


def _check(cid, name, fn):
    try:
        passed, detail, evidence = fn()
        return make_check(cid, GROUP, name, passed, detail, evidence)
    except Exception as exc:  # noqa: BLE001
        return make_check(cid, GROUP, name, False, f"exception: {type(exc).__name__}: {exc}")


def run_perf(ctx) -> list:
    alice = ctx.tokens.get("alice") or ctx.login("alice")
    out = []

    def budget_check(cid, name, path, budget_key, extra=None):
        def fn():
            r = ctx.get(path, token=alice)
            qc = r.query_count()
            problems = []
            if r.status != 200:
                problems.append(f"status {r.status}")
            if qc is None:
                problems.append("missing X-Query-Count header")
            elif qc > QUERY_BUDGET[budget_key]:
                problems.append(f"{qc} queries > budget {QUERY_BUDGET[budget_key]}")
            if extra:
                msg = extra(r)
                if msg:
                    problems.append(msg)
            detail = f"GET {path}: status={r.status} queries={qc} budget={QUERY_BUDGET[budget_key]} elapsed={r.elapsed_ms:.1f}ms"
            if problems:
                detail += " | " + "; ".join(problems)
            ev = {"path": path, "queries": qc, "budget": QUERY_BUDGET[budget_key],
                  "elapsed_ms": round(r.elapsed_ms, 2), "status": r.status}
            ctx.perf[cid] = ev
            return not problems, detail, ev
        return fn

    out.append(_check("P01", "list page_size=20 query budget (cold)",
                      budget_check("P01", "list20", "/api/orders?page=3&page_size=20", "list_20",
                                   lambda r: None if len((r.body or {}).get("orders", [])) == 20 else f"len {len((r.body or {}).get('orders', []))}")))

    out.append(_check("P02", "list page_size=50 query budget (cold)",
                      budget_check("P02", "list50", "/api/orders?page=2&page_size=50", "list_50",
                                   lambda r: None if len((r.body or {}).get("orders", [])) == 50 else f"len {len((r.body or {}).get('orders', []))}")))

    def p03():
        cold = ctx.get("/api/orders?status=shipped&page=2&page_size=20", token=alice)
        qc = cold.query_count()
        problems = []
        if cold.status != 200:
            problems.append(f"cold status {cold.status}")
        if qc is None or qc > QUERY_BUDGET["list_status"]:
            problems.append(f"cold queries {qc} > {QUERY_BUDGET['list_status']}")
        # latency: WARMUP + SAMPLE calls on the default list
        warm = []
        for _ in range(WARMUP_REQUESTS):
            r = ctx.get("/api/orders?page=1&page_size=20", token=alice)
            warm.append(r.elapsed_ms)
            if r.status != 200:
                problems.append(f"warmup status {r.status}")
        if len(warm) >= 2 and all(w > 1.6 * LATENCY_BUDGET_MS["list_p95"] for w in warm[:2]):
            problems.append(f"early abort: warmups {warm[:2]} exceed 1.6x budget")
            samples = warm
        else:
            samples = [ctx.get("/api/orders?page=1&page_size=20", token=alice).elapsed_ms for _ in range(SAMPLE_REQUESTS)]
        p = p95(samples)
        if p > LATENCY_BUDGET_MS["list_p95"]:
            problems.append(f"p95 {p:.1f}ms > {LATENCY_BUDGET_MS['list_p95']}ms")
        ev = {"cold_queries": qc, "budget": QUERY_BUDGET["list_status"], "p95_ms": round(p, 2),
              "budget_ms": LATENCY_BUDGET_MS["list_p95"], "samples_ms": [round(s, 1) for s in samples]}
        ctx.perf["P03"] = ev
        return not problems, f"status filter queries={qc} (budget {QUERY_BUDGET['list_status']}), list p95={p:.1f}ms (budget {LATENCY_BUDGET_MS['list_p95']}ms)" + ((" | " + "; ".join(problems)) if problems else ""), ev

    out.append(_check("P03", "status-filter query budget + list p95 latency", p03))

    out.append(_check("P04", "order detail query budget (cold)",
                      budget_check("P04", "detail", "/api/orders/4", "detail",
                                   lambda r: None if (r.body or {}).get("id") == 4 else f"body id {(r.body or {}).get('id')}")))

    def p05():
        cold = ctx.get("/api/dashboard", token=alice)
        qc = cold.query_count()
        problems = []
        if cold.status != 200:
            problems.append(f"cold status {cold.status}")
        if qc is None or qc > QUERY_BUDGET["dashboard"]:
            problems.append(f"cold queries {qc} > {QUERY_BUDGET['dashboard']}")
        warm = []
        for _ in range(WARMUP_REQUESTS):
            r = ctx.get("/api/dashboard", token=alice)
            warm.append(r.elapsed_ms)
        if len(warm) >= 2 and all(w > 1.6 * LATENCY_BUDGET_MS["dashboard_p95"] for w in warm[:2]):
            problems.append(f"early abort: warmups {warm[:2]} exceed 1.6x budget")
            samples = warm
        else:
            samples = [ctx.get("/api/dashboard", token=alice).elapsed_ms for _ in range(SAMPLE_REQUESTS)]
        p = p95(samples)
        if p > LATENCY_BUDGET_MS["dashboard_p95"]:
            problems.append(f"p95 {p:.1f}ms > {LATENCY_BUDGET_MS['dashboard_p95']}ms")
        ev = {"cold_queries": qc, "budget": QUERY_BUDGET["dashboard"], "p95_ms": round(p, 2),
              "budget_ms": LATENCY_BUDGET_MS["dashboard_p95"], "samples_ms": [round(s, 1) for s in samples]}
        ctx.perf["P05"] = ev
        return not problems, f"dashboard queries={qc} (budget {QUERY_BUDGET['dashboard']}), p95={p:.1f}ms (budget {LATENCY_BUDGET_MS['dashboard_p95']}ms)" + ((" | " + "; ".join(problems)) if problems else ""), ev

    out.append(_check("P05", "dashboard query budget + p95 latency", p05))

    out.append(_check("P06", "warehouses query budget (cold)",
                      budget_check("P06", "warehouses", "/api/warehouses", "warehouses",
                                   lambda r: None if len((r.body or {}).get("warehouses", [])) == 5 else f"wh len {len((r.body or {}).get('warehouses', []))}")))

    return out
