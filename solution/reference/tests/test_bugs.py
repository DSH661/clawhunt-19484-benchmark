"""Bug-revealing tests for the Dispatch Desk workspace.

In the INITIAL workspace these tests FAIL and pinpoint the six planted
defects. Fixing the defects makes them pass; the reference solution keeps
them green together with test_contracts.py.
"""
import os
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DATABASE_URL", "postgresql://postgres@127.0.0.1:54329/dispatch_test")

from app import money  # noqa: E402
from app.main import app  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from .conftest import login  # noqa: F401


@pytest.fixture(scope="module")
def client():
    from app.db import Base, engine
    Base.metadata.create_all(bind=engine)
    with TestClient(app) as c:
        yield c


def test_b2_money_rounding_exact(client):
    """B2: 0.1 + 0.2 style float totals leak rounding noise into the API."""
    total = money.order_total([(10, 1), (20, 1)])  # $0.10 + $0.20
    assert total == 0.3, f"expected exactly 0.3, got {total!r}"


def test_b2_line_total_exact(client):
    """B2: line totals must be exact decimal values, not float artefacts."""
    assert money.line_total(33, 3) == 0.99


def test_b2_api_total_no_float_noise(client):
    token = login(client)
    r = client.post(
        "/api/orders",
        json={"customer_name": "B2 Co", "lines": [
            {"product_id": 6, "warehouse_id": 2, "quantity": 1},
            {"product_id": 2, "warehouse_id": 1, "quantity": 2},
        ]},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    # 68.99 + 2*89.99 = 248.97 exactly; float arithmetic yields 248.96999999999997
    assert body["total"] == 248.97, f"expected 248.97, got {body['total']!r}"
    assert body["total_cents"] == 24897


def test_b2_dashboard_today_bucket_uses_business_timezone(client):
    """B2 (timezone): an order created 00:01 Asia/Shanghai is 'today'."""
    from datetime import datetime, timedelta, timezone
    from zoneinfo import ZoneInfo

    from app.db import SessionLocal
    from app.models import Order, OrderItem

    tz = ZoneInfo("Asia/Shanghai")
    now_cst = datetime.now(tz)
    start_cst = now_cst.replace(hour=0, minute=0, second=0, microsecond=0)
    created_local = start_cst + timedelta(minutes=1)
    if created_local > now_cst:
        created_local = start_cst
    token = login(client)
    headers = {"Authorization": f"Bearer {token}"}
    before = client.get("/api/dashboard", headers=headers).json()
    db = SessionLocal()
    try:
        order = Order(
            customer_name="TZ Boundary Order",
            owner_id=1,
            status="pending",
            created_at=created_local.astimezone(timezone.utc),
        )
        db.add(order)
        db.flush()
        db.add(OrderItem(order_id=order.id, product_id=1, warehouse_id=1,
                         quantity=1, unit_price_cents=1250))
        db.commit()
    finally:
        db.close()
    after = client.get("/api/dashboard", headers=headers).json()
    assert after["today_orders"] == before["today_orders"] + 1, (
        f"order at 00:01 Asia/Shanghai must count as today: before={before['today_orders']} after={after['today_orders']}"
    )


def test_b4_cannot_read_other_users_order(client):
    """B4: order-scoped endpoints must enforce ownership."""
    token_alice = login(client, "alice")
    token_bob = login(client, "bob")
    r = client.post(
        "/api/orders",
        json={"customer_name": "B4 Co", "lines": [{"product_id": 1, "warehouse_id": 1, "quantity": 1}]},
        headers={"Authorization": f"Bearer {token_bob}"},
    )
    oid = r.json()["id"]
    r = client.get(f"/api/orders/{oid}", headers={"Authorization": f"Bearer {token_alice}"})
    assert r.status_code == 404, f"alice must not read bob's order, got {r.status_code}"


def test_b4_cannot_patch_other_users_order(client):
    token_alice = login(client, "alice")
    token_bob = login(client, "bob")
    r = client.post(
        "/api/orders",
        json={"customer_name": "B4 Co 2", "lines": [{"product_id": 1, "warehouse_id": 1, "quantity": 1}]},
        headers={"Authorization": f"Bearer {token_bob}"},
    )
    oid = r.json()["id"]
    r = client.patch(f"/api/orders/{oid}", json={"status": "allocated"},
                     headers={"Authorization": f"Bearer {token_alice}"})
    assert r.status_code == 404


def test_b1_list_query_budget(client):
    """B1: listing one page must not issue one query per order (N+1)."""
    token = login(client)
    r = client.get("/api/orders?page=1&page_size=20", headers={"Authorization": f"Bearer {token}"})
    qc = int(r.headers["X-Query-Count"])
    assert qc <= 8, f"list endpoint used {qc} queries, budget is 8"


def test_b1_dashboard_query_budget(client):
    """B1: the dashboard must aggregate in SQL, not one query per order."""
    token = login(client)
    r = client.get("/api/dashboard", headers={"Authorization": f"Bearer {token}"})
    qc = int(r.headers["X-Query-Count"])
    assert qc <= 12, f"dashboard used {qc} queries, budget is 12"
