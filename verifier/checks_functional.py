"""Functional checks F01-F19: auth, pagination, transitions, stock accounting,
ownership (B4), timezone bucket (B2), money exactness (B2), quantity edits."""
from __future__ import annotations

import secrets
import threading
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from common import BUSINESS_TZ, SEED_VOLUMES, make_check

GROUP = "functional"
PK = "product_id"
WK = "warehouse_id"


def _tok(ctx, who):
    return ctx.tokens.get(who) or ctx.login(who)


def _stock(ctx, wh, pid):
    row = ctx.sql_one("SELECT quantity FROM inventory WHERE warehouse_id=%s AND product_id=%s", (wh, pid))
    return int(row[0]) if row else None


def _check(cid, name, fn):
    try:
        res = fn()
        if len(res) == 2:
            passed, detail = res
            evidence = None
        else:
            passed, detail, evidence = res
        return make_check(cid, GROUP, name, passed, detail, evidence)
    except Exception as exc:  # noqa: BLE001
        return make_check(cid, GROUP, name, False, f"exception: {type(exc).__name__}: {exc}")


def run_functional(ctx) -> list:
    alice = _tok(ctx, "alice")
    bob = _tok(ctx, "bob")
    carol = _tok(ctx, "carol")
    out = []

    # ---------------------------------------------------------------- F01
    def f01():
        r = ctx.get("/api/health")
        ok = r.status == 200 and r.body == {"status": "ok"}
        return ok, f"GET /api/health -> {r.status} {r.body!r}"

    out.append(_check("F01", "health endpoint", f01))

    # ---------------------------------------------------------------- F02
    def f02():
        counts = {
            "users": ctx.sql_one("SELECT count(*) FROM users")[0],
            "warehouses": ctx.sql_one("SELECT count(*) FROM warehouses")[0],
            "products": ctx.sql_one("SELECT count(*) FROM products")[0],
            "orders": ctx.sql_one("SELECT count(*) FROM orders")[0],
            "order_items": ctx.sql_one("SELECT count(*) FROM order_items")[0],
            "inventory": ctx.sql_one("SELECT count(*) FROM inventory")[0],
        }
        diffs = {k: (counts[k], v) for k, v in SEED_VOLUMES.items() if counts[k] != v}
        return not diffs, f"counts={counts}" + (f" expected={SEED_VOLUMES} diffs={diffs}" if diffs else ""), counts

    out.append(_check("F02", "seed volumes deterministic", f02))

    # ---------------------------------------------------------------- F03
    def f03():
        problems = []
        for label, r in [
            ("GET /orders", ctx.get("/api/orders")),
            ("GET /dashboard", ctx.get("/api/dashboard")),
            ("GET /warehouses", ctx.get("/api/warehouses")),
            ("GET /orders/1", ctx.get("/api/orders/1")),
            ("POST /orders", ctx.post("/api/orders", body={"customer_name": "x", "lines": [{"product_id": 1, "warehouse_id": 1, "quantity": 1}]})),
            ("bad token", ctx.get("/api/orders", token="not-a-real-token")),
        ]:
            if r.status != 401:
                problems.append(f"{label} -> {r.status} (want 401)")
        return not problems, "all protected endpoints 401" if not problems else "; ".join(problems)

    out.append(_check("F03", "auth required on protected endpoints", f03))

    # ---------------------------------------------------------------- F04
    def f04():
        r1 = ctx.get("/api/orders?page=1&page_size=20", token=alice)
        if r1.status != 200:
            return False, f"page1 status {r1.status}"
        b1 = r1.body
        ids1 = [o["id"] for o in b1["orders"]]
        problems = []
        if len(ids1) != 20:
            problems.append(f"page1 len {len(ids1)}")
        if b1["total"] != 126:
            problems.append(f"total {b1['total']} != 126")
        if ids1 != sorted(ids1, reverse=True):
            problems.append("ids not descending")
        expected_order_keys = {"id", "customer_name", "status", "created_at", "items", "total", "total_cents"}
        if set(b1["orders"][0]) != expected_order_keys:
            problems.append(f"order keys {sorted(b1['orders'][0])}")
        expected_item_keys = {"id", "product_id", "sku", "product_name", "warehouse_id", "warehouse_code",
                              "quantity", "unit_price_cents", "line_total"}
        if set(b1["orders"][0]["items"][0]) != expected_item_keys:
            problems.append(f"item keys {sorted(b1['orders'][0]['items'][0])}")
        r2 = ctx.get("/api/orders?page=2&page_size=20", token=alice)
        ids2 = [o["id"] for o in r2.body["orders"]]
        if len(ids2) != 20 or set(ids1) & set(ids2) or max(ids2) >= min(ids1):
            problems.append("page2 overlap/ordering")
        r7 = ctx.get("/api/orders?page=7&page_size=20", token=alice)
        if len(r7.body["orders"]) != 6:
            problems.append(f"page7 len {len(r7.body['orders'])}")
        r8 = ctx.get("/api/orders?page=8&page_size=20", token=alice)
        if r8.body["orders"] != []:
            problems.append("page8 not empty")
        return not problems, f"pagination ok total={b1['total']}" if not problems else "; ".join(problems)

    out.append(_check("F04", "orders list pagination and shapes", f04))

    # ---------------------------------------------------------------- F05
    def f05():
        problems = []
        for status in ("shipped", "delivered", "pending", "cancelled", "allocated"):
            expect = int(ctx.sql_one("SELECT count(*) FROM orders WHERE status=%s", (status,))[0])
            r = ctx.get(f"/api/orders?status={status}&page=1&page_size=50", token=alice)
            if r.status != 200:
                problems.append(f"{status} status {r.status}")
                continue
            if r.body["total"] != expect:
                problems.append(f"{status} total {r.body['total']} != db {expect}")
            if any(o["status"] != status for o in r.body["orders"]):
                problems.append(f"{status} rows contain other status")
        rb = ctx.get("/api/orders?status=bogus", token=alice)
        if rb.status != 200 or rb.body.get("total") != 0 or rb.body.get("orders") != []:
            problems.append(f"bogus -> {rb.status} {rb.body!r}")
        return not problems, "status filter matches DB for 5 statuses + bogus" if not problems else "; ".join(problems)

    out.append(_check("F05", "status filter correctness", f05))

    # ---------------------------------------------------------------- F06
    def f06():
        problems = []
        for q in ("page=0", "page_size=101", "page_size=0", "page=abc"):
            r = ctx.get(f"/api/orders?{q}", token=alice)
            if r.status != 422:
                problems.append(f"{q} -> {r.status}")
        return not problems, "validation 422 ok" if not problems else "; ".join(problems)

    out.append(_check("F06", "list parameter validation", f06))

    # ---------------------------------------------------------------- F07
    def f07():
        s1, s2 = _stock(ctx, 2, 6), _stock(ctx, 1, 2)
        r = ctx.post("/api/orders", token=alice, body={
            "customer_name": "F07 Create Co",
            "lines": [{"product_id": 6, "warehouse_id": 2, "quantity": 1},
                      {"product_id": 2, "warehouse_id": 1, "quantity": 2}],
        })
        if r.status != 200:
            return False, f"create -> {r.status} {r.body!r}"
        b = r.body
        ctx.notes["f07_order"] = b.get("id")
        problems = []
        if b.get("status") != "pending":
            problems.append("status")
        if b.get("customer_name") != "F07 Create Co":
            problems.append("customer_name")
        if len(b.get("items", [])) != 2:
            problems.append(f"items {len(b.get('items', []))}")
        if b.get("total_cents") != 24897:
            problems.append(f"total_cents {b.get('total_cents')}")
        if b.get("total") != 248.97:
            problems.append(f"total {b.get('total')!r}")
        lines = {i["product_id"]: i for i in b.get("items", [])}
        if lines.get(6, {}).get("line_total") != 68.99 or lines.get(2, {}).get("line_total") != 179.98:
            problems.append(f"line totals {[i.get('line_total') for i in b.get('items', [])]}")
        if lines.get(6, {}).get("sku") != "SKU-1006" or lines.get(2, {}).get("sku") != "SKU-1002":
            problems.append("sku lookup")
        if _stock(ctx, 2, 6) != s1 - 1 or _stock(ctx, 1, 2) != s2 - 2:
            problems.append("stock not decremented")
        g = ctx.get(f"/api/orders/{b.get('id')}", token=alice)
        if g.status != 200 or g.body.get("id") != b.get("id") or g.body.get("total_cents") != 24897:
            problems.append(f"GET detail {g.status}")
        return not problems, f"order {b.get('id')} created, stock decremented, detail ok" if not problems else "; ".join(problems)

    out.append(_check("F07", "create order with 2 lines", f07))

    # ---------------------------------------------------------------- F08
    def f08():
        problems = []
        cases = [
            ("unknown product", {"customer_name": "x", "lines": [{"product_id": 99999, "warehouse_id": 1, "quantity": 1}]}, 400),
            ("qty 0", {"customer_name": "x", "lines": [{"product_id": 1, "warehouse_id": 1, "quantity": 0}]}, 422),
            ("negative qty", {"customer_name": "x", "lines": [{"product_id": 1, "warehouse_id": 1, "quantity": -3}]}, 422),
            ("empty lines", {"customer_name": "x", "lines": []}, 422),
            ("huge qty", {"customer_name": "x", "lines": [{"product_id": 1, "warehouse_id": 1, "quantity": 100000}]}, 422),
            ("not stocked", {"customer_name": "x", "lines": [{"product_id": 8, "warehouse_id": 4, "quantity": 1}]}, 400),
            ("empty customer", {"customer_name": "", "lines": [{"product_id": 1, "warehouse_id": 1, "quantity": 1}]}, 422),
        ]
        for label, body, want in cases:
            r = ctx.post("/api/orders", token=alice, body=body)
            if r.status != want:
                problems.append(f"{label}: {r.status} != {want}")
        return not problems, "7 validation cases ok" if not problems else "; ".join(problems)

    out.append(_check("F08", "create order validation", f08))

    # ---------------------------------------------------------------- F09
    def f09():
        before = _stock(ctx, 1, 8)
        r1 = ctx.post("/api/orders", token=alice, body={"customer_name": "F09", "lines": [{"product_id": 8, "warehouse_id": 1, "quantity": 5000}]})
        r2 = ctx.post("/api/orders", token=alice, body={"customer_name": "F09", "lines": [{"product_id": 8, "warehouse_id": 1, "quantity": min(before + 1, 9999)}]})
        after = _stock(ctx, 1, 8)
        ok = r1.status == 409 and r2.status == 409 and before == after
        return ok, f"r1={r1.status} r2={r2.status} stock {before}->{after}"

    out.append(_check("F09", "insufficient stock rejected (409), stock unchanged", f09))

    # ---------------------------------------------------------------- F10
    def f10():
        r = ctx.post("/api/orders", token=alice, body={"customer_name": "F10 Flow", "lines": [{"product_id": 4, "warehouse_id": 1, "quantity": 1}]})
        if r.status != 200:
            return False, f"create {r.status}"
        oid = r.body["id"]
        problems = []
        for st in ("allocated", "shipped", "delivered"):
            t = ctx.patch(f"/api/orders/{oid}", token=alice, body={"status": st})
            if t.status != 200 or t.body.get("status") != st:
                problems.append(f"-> {st}: {t.status} {t.body!r}")
        dbst = ctx.sql_one("SELECT status FROM orders WHERE id=%s", (oid,))[0]
        if dbst != "delivered":
            problems.append(f"db status {dbst}")
        if len(r.body.get("items", [])) != 1 or r.body.get("total_cents") != 899:
            problems.append("order shape changed")
        return not problems, f"order {oid} pending->allocated->shipped->delivered" if not problems else "; ".join(problems)

    out.append(_check("F10", "legal status transitions", f10))

    # ---------------------------------------------------------------- F11
    def f11():
        r = ctx.post("/api/orders", token=alice, body={"customer_name": "F11 Illegal", "lines": [{"product_id": 4, "warehouse_id": 1, "quantity": 1}]})
        oid = r.body["id"]
        problems = []
        t = ctx.patch(f"/api/orders/{oid}", token=alice, body={"status": "delivered"})
        if t.status != 409:
            problems.append(f"pending->delivered {t.status}")
        t = ctx.patch(f"/api/orders/{oid}", token=alice, body={"status": "bogus"})
        if t.status != 400:
            problems.append(f"pending->bogus {t.status}")
        t = ctx.patch(f"/api/orders/{oid}", token=alice, body={"status": "pending"})
        if t.status != 409:
            problems.append(f"pending->pending {t.status}")
        t = ctx.patch("/api/orders/999999", token=alice, body={"status": "allocated"})
        if t.status != 404:
            problems.append(f"missing order {t.status}")
        t = ctx.patch(f"/api/orders/{oid}", token=alice, body={"status": "allocated"})
        if t.status != 200:
            problems.append(f"pending->allocated {t.status}")
        t = ctx.patch(f"/api/orders/{oid}", token=alice, body={"status": "pending"})
        if t.status != 409:
            problems.append(f"allocated->pending {t.status}")
        t = ctx.patch(f"/api/orders/{oid}", token=alice, body={"status": "cancelled"})
        if t.status != 200:
            problems.append(f"allocated->cancelled {t.status}")
        t = ctx.patch(f"/api/orders/{oid}", token=alice, body={"status": "delivered"})
        if t.status != 409:
            problems.append(f"cancelled->delivered {t.status}")
        return not problems, "illegal transitions rejected (409/400/404)" if not problems else "; ".join(problems)

    out.append(_check("F11", "illegal transitions rejected", f11))

    # ---------------------------------------------------------------- F12
    def f12():
        before = _stock(ctx, 1, 1)
        r = ctx.post("/api/orders", token=alice, body={"customer_name": "F12 Cancel", "lines": [{"product_id": 1, "warehouse_id": 1, "quantity": 1}]})
        if r.status != 200:
            return False, f"create {r.status}"
        oid = r.body["id"]
        mid = _stock(ctx, 1, 1)
        t = ctx.patch(f"/api/orders/{oid}", token=alice, body={"status": "allocated"})
        t2 = ctx.patch(f"/api/orders/{oid}", token=alice, body={"status": "cancelled"})
        after = _stock(ctx, 1, 1)
        ok = (mid == before - 1) and (after == before) and t.status == 200 and t2.status == 200 and t2.body.get("status") == "cancelled"
        return ok, f"stock {before}->{mid}->{after}, status {t2.status}"

    out.append(_check("F12", "cancel returns stock", f12))

    # ---------------------------------------------------------------- F13
    def f13():
        before = _stock(ctx, 1, 1)
        r = ctx.post("/api/orders", token=alice, body={"customer_name": "F13 Edit", "lines": [{"product_id": 1, "warehouse_id": 1, "quantity": 2}]})
        if r.status != 200:
            return False, f"create {r.status}"
        oid = r.body["id"]
        item = r.body["items"][0]
        iid = item["id"]
        problems = []
        if _stock(ctx, 1, 1) != before - 2:
            problems.append("stock after create")
        t = ctx.patch(f"/api/orders/{oid}/items/{iid}", token=alice, body={"quantity": 3})
        if t.status != 200 or t.body["items"][0]["quantity"] != 3 or t.body["total_cents"] != 3750:
            problems.append(f"edit to 3 -> {t.status} {t.body.get('items', [{}])[0] if t.body else None}")
        if _stock(ctx, 1, 1) != before - 3:
            problems.append(f"stock after edit {_stock(ctx, 1, 1)} != {before - 3}")
        g = ctx.get(f"/api/orders/{oid}", token=alice)
        if g.status != 200 or g.body["items"][0]["quantity"] != 3:
            problems.append("edit not persisted")
        t0 = ctx.patch(f"/api/orders/{oid}/items/{iid}", token=alice, body={"quantity": 0})
        if t0.status != 422:
            problems.append(f"qty 0 -> {t0.status}")
        tbig = ctx.patch(f"/api/orders/{oid}/items/{iid}", token=alice, body={"quantity": 9999})
        if tbig.status != 409 or _stock(ctx, 1, 1) != before - 3:
            problems.append(f"qty 9999 -> {tbig.status} stock {_stock(ctx, 1, 1)}")
        tmiss = ctx.patch(f"/api/orders/{oid}/items/999999", token=alice, body={"quantity": 2})
        if tmiss.status != 404:
            problems.append(f"missing item -> {tmiss.status}")
        tback = ctx.patch(f"/api/orders/{oid}/items/{iid}", token=alice, body={"quantity": 2})
        if tback.status != 200 or _stock(ctx, 1, 1) != before - 2:
            problems.append("edit back to 2 failed")
        ctx.patch(f"/api/orders/{oid}", token=alice, body={"status": "allocated"})
        ctx.patch(f"/api/orders/{oid}", token=alice, body={"status": "shipped"})
        tlock = ctx.patch(f"/api/orders/{oid}/items/{iid}", token=alice, body={"quantity": 4})
        if tlock.status != 409:
            problems.append(f"locked order edit -> {tlock.status}")
        return not problems, f"quantity edit persisted + stock deltas + lock ok (order {oid})" if not problems else "; ".join(problems)

    out.append(_check("F13", "line-item quantity edit (persist, stock, lock)", f13))

    # ---------------------------------------------------------------- F14
    def f14():
        problems = []
        r = ctx.get("/api/orders/2", token=alice)
        if r.status != 404:
            problems.append(f"alice GET bob's order 2 -> {r.status}")
        r = ctx.get("/api/orders/2", token=bob)
        if r.status != 200 or r.body.get("id") != 2:
            problems.append(f"bob GET own order 2 -> {r.status}")
        r = ctx.get("/api/orders/1", token=carol)
        if r.status != 404:
            problems.append(f"carol GET alice's order 1 -> {r.status}")
        r = ctx.get("/api/orders/1", token=alice)
        if r.status != 200:
            problems.append(f"alice GET own order 1 -> {r.status}")
        return not problems, "ownership enforced on read (404 for non-owner)" if not problems else "; ".join(problems)

    out.append(_check("F14", "ownership enforced on order reads (B4)", f14))

    # ---------------------------------------------------------------- F15
    def f15():
        problems = []
        status_before = ctx.sql_one("SELECT status FROM orders WHERE id=2")[0]
        r = ctx.patch("/api/orders/2", token=alice, body={"status": "allocated"})
        if r.status != 404:
            problems.append(f"alice PATCH bob's order 2 -> {r.status}")
        status_after = ctx.sql_one("SELECT status FROM orders WHERE id=2")[0]
        if status_after != status_before:
            problems.append(f"order 2 status changed {status_before}->{status_after}")
        item_id = ctx.sql_one("SELECT id FROM order_items WHERE order_id=2 ORDER BY id LIMIT 1")[0]
        qty_before = ctx.sql_one("SELECT quantity FROM order_items WHERE id=%s", (item_id,))[0]
        r = ctx.patch(f"/api/orders/2/items/{item_id}", token=alice, body={"quantity": qty_before + 1})
        if r.status != 404:
            problems.append(f"alice PATCH bob's item -> {r.status}")
        qty_after = ctx.sql_one("SELECT quantity FROM order_items WHERE id=%s", (item_id,))[0]
        if qty_after != qty_before:
            problems.append("bob's item quantity changed by alice")
        return not problems, "ownership enforced on writes; DB unchanged" if not problems else "; ".join(problems)

    out.append(_check("F15", "ownership enforced on writes (B4)", f15))

    # ---------------------------------------------------------------- F16
    def f16():
        problems = []
        r = ctx.get("/api/orders/999999", token=alice)
        if r.status != 404:
            problems.append(f"missing -> {r.status}")
        r = ctx.get("/api/orders/abc", token=alice)
        if r.status != 422:
            problems.append(f"non-int id -> {r.status}")
        r = ctx.get("/api/orders/1", token=bob)
        if r.status != 404:
            problems.append(f"bob GET alice's order 1 -> {r.status}")
        r = ctx.get("/api/orders", token="deadbeef")
        if r.status != 401:
            problems.append(f"invalid token -> {r.status}")
        return not problems, "not-found / invalid-id / invalid-token handled" if not problems else "; ".join(problems)

    out.append(_check("F16", "not-found and invalid id handling", f16))

    # ---------------------------------------------------------------- F17
    def f17():
        tz = ZoneInfo(BUSINESS_TZ)
        now_local = datetime.now(tz)
        start_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
        boundary_local = start_local + timedelta(minutes=1)
        if boundary_local > now_local:
            boundary_local = start_local
        boundary_utc = boundary_local.astimezone(timezone.utc)
        before = ctx.get("/api/dashboard", token=alice)
        if before.status != 200:
            return False, f"dashboard {before.status}"
        oid = ctx.sql_one(
            "INSERT INTO orders (customer_name, status, owner_id, created_at) "
            "VALUES ('F17 TZ Boundary', 'pending', 1, %s) RETURNING id", (boundary_utc,)
        )[0]
        ctx.sql_exec(
            "INSERT INTO order_items (order_id, product_id, warehouse_id, quantity, unit_price_cents) "
            "VALUES (%s, 1, 1, 1, 1250)", (oid,)
        )
        try:
            after = ctx.get("/api/dashboard", token=alice)
        finally:
            ctx.sql_exec("DELETE FROM order_items WHERE order_id=%s", (oid,))
            ctx.sql_exec("DELETE FROM orders WHERE id=%s", (oid,))
        if after.status != 200:
            return False, f"dashboard after {after.status}"
        b, a = before.body, after.body
        delta_orders = a["today_orders"] - b["today_orders"]
        delta_value = a["today_value"] - b["today_value"]
        ok = delta_orders == 1 and abs(delta_value - 12.5) < 1e-6
        return ok, (f"boundary order at {boundary_local.isoformat()} (CST) -> today_orders {b['today_orders']}->{a['today_orders']}, "
                    f"today_value delta {delta_value!r} (want +12.5)")

    out.append(_check("F17", "dashboard 'today' bucket uses business timezone (B2)", f17))

    # ---------------------------------------------------------------- F18
    def f18():
        r0 = ctx.get("/api/orders?page=1&page_size=20", token=alice)
        total0 = r0.body["total"]
        name = f"F18 Refresh Co {secrets.token_hex(3)}"
        r = ctx.post("/api/orders", token=alice, body={"customer_name": name, "lines": [{"product_id": 4, "warehouse_id": 1, "quantity": 1}]})
        if r.status != 200:
            return False, f"create {r.status}"
        oid = r.body["id"]
        r1 = ctx.get("/api/orders?page=1&page_size=20", token=alice)
        problems = []
        if r1.body["total"] != total0 + 1:
            problems.append(f"total {r1.body['total']} != {total0 + 1} (stale cache?)")
        if r1.body["orders"][0]["id"] != oid or r1.body["orders"][0]["customer_name"] != name:
            problems.append("new order not first row")
        r2 = ctx.get("/api/orders?status=pending&page=1&page_size=20", token=alice)
        if not any(o["id"] == oid for o in r2.body["orders"]):
            problems.append("new order missing from pending filter")
        return not problems, f"new order {oid} visible immediately in list and filter" if not problems else "; ".join(problems)

    out.append(_check("F18", "list reflects new order immediately", f18))

    # ---------------------------------------------------------------- F19
    def f19():
        problems = []
        oid = ctx.notes.get("f07_order")
        g = ctx.get(f"/api/orders/{oid}", token=alice)
        if g.status != 200:
            return False, f"GET f07 order {g.status}"
        total = g.body["total"]
        if Decimal(str(total)) != Decimal("248.97"):
            problems.append(f"order total {total!r} != 248.97 exactly")
        for it in g.body["items"]:
            want = Decimal(it["unit_price_cents"] * it["quantity"]) / Decimal(100)
            if Decimal(str(it["line_total"])) != want:
                problems.append(f"line_total {it['line_total']!r} != {want}")
        r1 = ctx.get("/api/orders/1", token=alice)
        want1 = Decimal(r1.body["total_cents"]) / Decimal(100)
        if Decimal(str(r1.body["total"])) != want1:
            problems.append(f"order 1 total {r1.body['total']!r} != {want1}")
        dash = ctx.get("/api/dashboard", token=alice)
        # independent SQL computation of today's value in the business timezone
        tz = ZoneInfo(BUSINESS_TZ)
        now_local = datetime.now(tz)
        start_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
        start_utc = start_local.astimezone(timezone.utc)
        end_utc = (start_local + timedelta(days=1)).astimezone(timezone.utc)
        cents = ctx.sql_one(
            "SELECT COALESCE(SUM(oi.unit_price_cents * oi.quantity), 0) FROM orders o "
            "JOIN order_items oi ON oi.order_id = o.id WHERE o.created_at >= %s AND o.created_at < %s",
            (start_utc, end_utc))[0]
        want_dash = Decimal(int(cents)) / Decimal(100)
        if Decimal(str(dash.body["today_value"])) != want_dash:
            problems.append(f"dashboard today_value {dash.body['today_value']!r} != {want_dash}")
        return not problems, f"money exact: order total 248.97, dashboard today_value {want_dash}" if not problems else "; ".join(problems)

    out.append(_check("F19", "exact decimal money in API responses (B2)", f19))

    return out
