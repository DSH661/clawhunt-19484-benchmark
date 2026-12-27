"""Contract tests for the Dispatch Desk API.

These tests encode the *public* behaviour of the API. In the initial
workspace they all pass: the defects are performance, money-rounding,
concurrency, authorisation and frontend-state bugs, not missing features.
The reference solution must keep every one of these tests green.
"""
import pytest

from .conftest import client, login  # noqa: F401


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_login_ok_and_bad_password(client):
    r = client.post("/api/auth/login", json={"username": "alice", "password": "secret"})
    assert r.status_code == 200
    assert set(r.json()) == {"token", "user"}
    r = client.post("/api/auth/login", json={"username": "alice", "password": "wrong"})
    assert r.status_code == 401


def test_orders_requires_auth(client):
    assert client.get("/api/orders").status_code == 401
    assert client.get("/api/dashboard").status_code == 401
    assert client.get("/api/warehouses").status_code == 401


def test_list_orders_default(client):
    token = login(client)
    r = client.get("/api/orders", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    body = r.json()
    assert body["page"] == 1
    assert body["page_size"] == 20
    assert body["total"] >= 120
    assert len(body["orders"]) == 20
    order = body["orders"][0]
    assert set(order) == {"id", "customer_name", "status", "created_at", "items", "total", "total_cents"}
    assert order["status"] in {"pending", "allocated", "shipped", "delivered", "cancelled"}


def test_list_orders_status_filter(client):
    token = login(client)
    r = client.get("/api/orders?status=shipped", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert all(o["status"] == "shipped" for o in r.json()["orders"])
    assert r.json()["total"] >= 1


def test_list_orders_pagination(client):
    token = login(client)
    r = client.get("/api/orders?page=2&page_size=10", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert r.json()["page"] == 2
    assert len(r.json()["orders"]) == 10
    r2 = client.get("/api/orders?page=1&page_size=10", headers={"Authorization": f"Bearer {token}"})
    ids1 = {o["id"] for o in r2.json()["orders"]}
    ids2 = {o["id"] for o in r.json()["orders"]}
    assert ids1.isdisjoint(ids2)


def test_list_orders_validation(client):
    token = login(client)
    assert client.get("/api/orders?page=0", headers={"Authorization": f"Bearer {token}"}).status_code == 422
    assert client.get("/api/orders?page_size=9999", headers={"Authorization": f"Bearer {token}"}).status_code == 422


def test_create_and_get_order(client):
    token = login(client)
    r = client.post(
        "/api/orders",
        json={
            "customer_name": "Contract Test Co",
            "lines": [
                {"product_id": 1, "warehouse_id": 1, "quantity": 2},
                {"product_id": 3, "warehouse_id": 1, "quantity": 1},
            ],
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 200, r.text
    order = r.json()
    assert order["status"] == "pending"
    assert len(order["items"]) == 2
    assert order["total_cents"] == 2 * 1250 + 4599
    r2 = client.get(f"/api/orders/{order['id']}", headers={"Authorization": f"Bearer {token}"})
    assert r2.status_code == 200
    assert r2.json()["id"] == order["id"]


def test_create_order_unknown_product(client):
    token = login(client)
    r = client.post(
        "/api/orders",
        json={"customer_name": "X", "lines": [{"product_id": 99999, "warehouse_id": 1, "quantity": 1}]},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 400


def test_create_order_insufficient_stock(client):
    token = login(client)
    r = client.post(
        "/api/orders",
        json={"customer_name": "X", "lines": [{"product_id": 1, "warehouse_id": 1, "quantity": 5000}]},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 409


def test_create_order_empty_lines(client):
    token = login(client)
    r = client.post("/api/orders", json={"customer_name": "X", "lines": []},
                    headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 422


def test_transition_pending_to_allocated(client):
    token = login(client)
    r = client.post(
        "/api/orders",
        json={"customer_name": "T Co", "lines": [{"product_id": 2, "warehouse_id": 1, "quantity": 1}]},
        headers={"Authorization": f"Bearer {token}"},
    )
    oid = r.json()["id"]
    r = client.patch(f"/api/orders/{oid}", json={"status": "allocated"},
                     headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert r.json()["status"] == "allocated"


def test_transition_illegal(client):
    token = login(client)
    r = client.post(
        "/api/orders",
        json={"customer_name": "T Co", "lines": [{"product_id": 2, "warehouse_id": 1, "quantity": 1}]},
        headers={"Authorization": f"Bearer {token}"},
    )
    oid = r.json()["id"]
    r = client.patch(f"/api/orders/{oid}", json={"status": "delivered"},
                     headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 409


def test_cancel_restores_stock(client):
    token = login(client)
    before = client.get("/api/warehouses", headers={"Authorization": f"Bearer {token}"}).json()
    qty_before = before["warehouses"][0]["stock"]["SKU-1001"]
    r = client.post(
        "/api/orders",
        json={"customer_name": "T Co", "lines": [{"product_id": 1, "warehouse_id": 1, "quantity": 1}]},
        headers={"Authorization": f"Bearer {token}"},
    )
    oid = r.json()["id"]
    client.patch(f"/api/orders/{oid}", json={"status": "allocated"},
                 headers={"Authorization": f"Bearer {token}"})
    client.patch(f"/api/orders/{oid}", json={"status": "cancelled"},
                 headers={"Authorization": f"Bearer {token}"})
    after = client.get("/api/warehouses", headers={"Authorization": f"Bearer {token}"}).json()
    assert after["warehouses"][0]["stock"]["SKU-1001"] == qty_before


def test_warehouses_shape(client):
    token = login(client)
    r = client.get("/api/warehouses", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    body = r.json()
    assert len(body["warehouses"]) >= 5
    wh = body["warehouses"][0]
    assert set(wh) == {"id", "code", "name", "region", "stock"}


def test_dashboard_shape(client):
    token = login(client)
    r = client.get("/api/dashboard", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"orders_by_status", "orders_total", "today_orders", "today_value", "low_stock"}
    assert body["orders_total"] >= 120


def test_query_count_header_present(client):
    token = login(client)
    r = client.get("/api/orders", headers={"Authorization": f"Bearer {token}"})
    assert "X-Query-Count" in r.headers
    assert int(r.headers["X-Query-Count"]) >= 1
