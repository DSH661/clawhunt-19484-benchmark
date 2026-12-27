"""Goldens checks G01-G08: exact JSON responses for canonical read-only requests.

Goldens were captured from the reference solution on a freshly seeded
database (seed 20261227). Comparison is exact for every stable field; the
volatile `created_at` field is replaced by "<ts>" on both sides, and the
dashboard `low_stock` list is compared as a set (documented in TASK.md).
"""
from __future__ import annotations

import json
import os

from common import Check, make_check

GOLDEN_DEFS = [
    ("G01", "health", "GET", "/api/health", None, None),
    ("G02", "login_bad_password", "POST", "/api/auth/login", None,
     {"username": "alice", "password": "wrong"}),
    ("G03", "orders_page1_size3", "GET", "/api/orders?page=1&page_size=3", "alice", None),
    ("G04", "orders_shipped_size5", "GET", "/api/orders?status=shipped&page=1&page_size=5", "alice", None),
    ("G05", "order_1_detail_alice", "GET", "/api/orders/1", "alice", None),
    ("G06", "order_2_detail_bob", "GET", "/api/orders/2", "bob", None),
    ("G07", "dashboard", "GET", "/api/dashboard", "alice", None),
    ("G08", "warehouses", "GET", "/api/warehouses", "alice", None),
]

GROUP = "goldens"


def normalise(obj, key=None):
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k == "created_at" and isinstance(v, str):
                out[k] = "<ts>"
            else:
                out[k] = normalise(v, k)
        if key == "dashboard" or ("low_stock" in out and "orders_by_status" in out):
            ls = out.get("low_stock")
            if isinstance(ls, list):
                out["low_stock"] = sorted(ls, key=lambda r: (str(r.get("warehouse_code")), str(r.get("sku"))))
        return out
    if isinstance(obj, list):
        return [normalise(v) for v in obj]
    return obj


def _execute(ctx, method, path, who, body):
    token = ctx.tokens.get(who) if who else None
    if who and not token:
        token = ctx.login(who)
    if method == "GET":
        return ctx.get(path, token=token)
    if method == "POST":
        return ctx.post(path, token=token, body=body)
    raise ValueError(method)


def first_diff(a, b, path="$"):
    if type(a) is not type(b) and not (isinstance(a, (int, float)) and isinstance(b, (int, float))
                                       and not isinstance(a, bool) and not isinstance(b, bool)):
        return f"{path}: type {type(a).__name__} != {type(b).__name__} ({a!r} vs {b!r})"
    if isinstance(a, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a:
                return f"{path}.{k}: missing in actual"
            if k not in b:
                return f"{path}.{k}: unexpected key in actual"
            d = first_diff(a[k], b[k], f"{path}.{k}")
            if d:
                return d
        return None
    if isinstance(a, list):
        if len(a) != len(b):
            return f"{path}: length {len(a)} != expected {len(b)}"
        for i, (x, y) in enumerate(zip(a, b)):
            d = first_diff(x, y, f"{path}[{i}]")
            if d:
                return d
        return None
    if a != b:
        return f"{path}: actual {a!r} != expected {b!r}"
    return None


def capture_goldens(ctx, out_path: str) -> dict:
    goldens = {}
    for gid, name, method, path, who, body in GOLDEN_DEFS:
        r = _execute(ctx, method, path, who, body)
        goldens[gid] = {
            "name": name,
            "method": method,
            "path": path,
            "as": who,
            "status": r.status,
            "body": normalise(r.body),
        }
        print(f"captured {gid} {name}: status={r.status}")
    with open(out_path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(goldens, fh, ensure_ascii=False, indent=1, sort_keys=True)
        fh.write("\n")
    return goldens


def load_goldens(path: str):
    if not path or not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def run_goldens(ctx) -> list:
    checks = []
    goldens = ctx.goldens
    if not goldens:
        for gid, name, *_ in GOLDEN_DEFS:
            checks.append(make_check(gid, GROUP, name, False, "goldens.json not available"))
        return checks
    for gid, name, method, path, who, body in GOLDEN_DEFS:
        expected = goldens.get(gid)
        if not expected:
            checks.append(make_check(gid, GROUP, name, False, "golden entry missing"))
            continue
        try:
            r = _execute(ctx, method, path, who, body)
            if not r.ok:
                checks.append(make_check(gid, GROUP, name, False, f"request error: {r.error}"))
                continue
            if r.status != expected["status"]:
                checks.append(make_check(gid, GROUP, name, False,
                                         f"status {r.status} != expected {expected['status']}"))
                continue
            actual = normalise(r.body)
            diff = first_diff(actual, expected["body"])
            checks.append(make_check(gid, GROUP, name, diff is None,
                                     "exact match" if diff is None else f"mismatch: {diff}"))
        except Exception as exc:  # noqa: BLE001
            checks.append(make_check(gid, GROUP, name, False, f"exception: {type(exc).__name__}: {exc}"))
    return checks
