"""Concurrency check C01: concurrent orders must never oversell stock (B3).

After a 12-way pool warm-up, 12 pre-connected clients simultaneously POST a
three-line order whose first line is one unit of a product with stock 5
(two further in-stock lines widen the read-check-write window). A correct
implementation accepts exactly 5 and rejects 7 with 409; the defective
read-then-write initial code lets several requests pass the stale check and
oversells. Two independent rounds are run (stock reset to 5 before each).
"""
from __future__ import annotations

import http.client
import json
import threading
import urllib.parse

from common import make_check

GROUP = "concurrency"
N = 12
STOCK = 5
ROUNDS = 2


def _post_order(conn, body_bytes, token):
    conn.request("POST", "/api/orders", body=body_bytes,
                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + token})
    resp = conn.getresponse()
    raw = resp.read()
    try:
        payload = json.loads(raw.decode("utf-8"))
    except Exception:  # noqa: BLE001
        payload = None
    return resp.status, payload


def run_concurrency(ctx) -> list:
    try:
        alice = ctx.tokens.get("alice") or ctx.login("alice")
        parts = urllib.parse.urlsplit(ctx.base_url)
        host, port = parts.hostname, parts.port

        target = ctx.sql_one(
            "SELECT id, warehouse_id, product_id FROM inventory "
            "WHERE NOT (warehouse_id = 1 AND product_id = 4) ORDER BY id LIMIT 1"
        )
        inv_id, wh, pid = int(target[0]), int(target[1]), int(target[2])
        fillers = ctx.sql_all(
            "SELECT id, warehouse_id, product_id FROM inventory "
            "WHERE NOT (warehouse_id = %s AND product_id = %s) ORDER BY id LIMIT 2", (wh, pid))
        fillers = [(int(r[0]), int(r[1]), int(r[2])) for r in fillers]
        for fid, _, _ in fillers:
            ctx.sql_exec("UPDATE inventory SET quantity = 1000 WHERE id = %s", (fid,))

        # warm-up: spin up the server worker threads AND the SQLAlchemy
        # connection pool with parallel DB-touching requests, so that in the
        # race every client has a ready connection and requests truly overlap.
        warm_conns = []
        for _ in range(N):
            c = http.client.HTTPConnection(host, port, timeout=30)
            c.connect()
            warm_conns.append(c)
        wbarrier = threading.Barrier(N)

        def warm(i):
            try:
                wbarrier.wait(timeout=30)
                for _ in range(2):
                    warm_conns[i].request("GET", "/api/orders?page=1&page_size=1",
                                          headers={"Authorization": "Bearer " + alice})
                    warm_conns[i].getresponse().read()
            except Exception:  # noqa: BLE001
                pass
            finally:
                try:
                    warm_conns[i].close()
                except Exception:  # noqa: BLE001
                    pass

        warmers = [threading.Thread(target=warm, args=(i,)) for i in range(N)]
        for t in warmers:
            t.start()
        for t in warmers:
            t.join(timeout=60)

        lines = [{"product_id": pid, "warehouse_id": wh, "quantity": 1}] + [
            {"product_id": f_pid, "warehouse_id": f_wh, "quantity": 1} for _, f_wh, f_pid in fillers]
        body_bytes = json.dumps({"customer_name": "C01 Race", "lines": lines}).encode()

        problems = []
        rounds = []
        for rnd in range(1, ROUNDS + 1):
            ctx.sql_exec("UPDATE inventory SET quantity = %s WHERE id = %s", (STOCK, inv_id))
            conns = []
            for _ in range(N):
                c = http.client.HTTPConnection(host, port, timeout=30)
                c.connect()
                conns.append(c)
            barrier = threading.Barrier(N)
            results = [None] * N

            def worker(i):
                barrier.wait(timeout=30)
                try:
                    results[i] = _post_order(conns[i], body_bytes, alice)
                except Exception as exc:  # noqa: BLE001
                    results[i] = (f"ERR {type(exc).__name__}", None)
                finally:
                    conns[i].close()

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(N)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=90)

            statuses = [r[0] if r else None for r in results]
            ok_count = statuses.count(200)
            conflict_count = statuses.count(409)
            others = [(r[0], (r[1] or {}).get("detail") if isinstance(r[1], dict) else r[1])
                      for r in results if r and r[0] not in (200, 409)]
            final_qty = int(ctx.sql_one("SELECT quantity FROM inventory WHERE id = %s", (inv_id,))[0])
            created_ids = [r[1]["id"] for r in results if r and r[0] == 200 and isinstance(r[1], dict)]
            sold = 0
            if created_ids:
                sold = int(ctx.sql_one(
                    "SELECT COALESCE(SUM(quantity), 0) FROM order_items WHERE product_id=%s AND warehouse_id=%s AND order_id = ANY(%s)",
                    (pid, wh, created_ids))[0])
            rp = []
            if ok_count != STOCK:
                rp.append(f"{ok_count} orders accepted (want exactly {STOCK})")
            if conflict_count != N - STOCK:
                rp.append(f"{conflict_count} rejected with 409 (want {N - STOCK})")
            if others:
                rp.append(f"unexpected responses: {others[:3]}")
            if final_qty != 0:
                rp.append(f"final stock {final_qty} (want 0)")
            if sold != ok_count:
                rp.append(f"order_items sold {sold} != accepted orders {ok_count}")
            problems.extend(f"round {rnd}: {p}" for p in rp)
            rounds.append({"round": rnd, "accepted": ok_count, "rejected_409": conflict_count,
                           "final_stock": final_qty, "sold_units": sold, "statuses": statuses})

        ev = {"warehouse_id": wh, "product_id": pid, "concurrent_requests": N, "initial_stock": STOCK,
              "lines_per_order": len(lines), "rounds": rounds}
        passed = not problems
        summary = "; ".join(
            f"round {r['round']}: {r['accepted']} accepted, {r['rejected_409']} rejected, stock {r['final_stock']}"
            for r in rounds)
        detail = f"{N} concurrent {len(lines)}-line orders for stock {STOCK} x {ROUNDS} rounds -> {summary}"
        if problems:
            detail += " | " + "; ".join(problems)
        return [make_check("C01", GROUP, "no oversell under concurrent orders (B3)", passed, detail, ev)]
    except Exception as exc:  # noqa: BLE001
        return [make_check("C01", GROUP, "no oversell under concurrent orders (B3)", False,
                           f"exception: {type(exc).__name__}: {exc}")]
