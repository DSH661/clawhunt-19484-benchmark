"""Business logic — ALT implementation: raw parameterised SQL (SQLAlchemy text()).

Different strategy from the reference solution on every defect:
- B1: one raw join query per list/detail request (no ORM eager loading);
- B2: integer cents in SQL, Decimal conversion at the edge; timezone range
  computed in Python as UTC bounds, aggregation in one SQL query;
- B3: atomic conditional UPDATE (optimistic, `... WHERE quantity >= :q`)
  instead of SELECT ... FOR UPDATE;
- B4: ownership is part of every SQL WHERE clause (owner_id = :uid).
"""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from . import config, money

ORDER_STATUSES = ("pending", "allocated", "shipped", "delivered", "cancelled")
TRANSITIONS = {
    "pending": {"allocated", "cancelled"},
    "allocated": {"shipped", "cancelled"},
    "shipped": {"delivered"},
    "delivered": set(),
    "cancelled": set(),
}

_ORDER_SELECT = """
SELECT o.id AS o_id, o.customer_name, o.status, o.created_at,
       oi.id AS item_id, oi.product_id, p.sku, p.name AS product_name,
       oi.warehouse_id, w.code AS warehouse_code, oi.quantity, oi.unit_price_cents
FROM orders o
JOIN order_items oi ON oi.order_id = o.id
JOIN products p ON p.id = oi.product_id
JOIN warehouses w ON w.id = oi.warehouse_id
"""


def _assemble(rows) -> dict:
    orders: dict[int, dict] = {}
    for r in rows:
        m = r._mapping
        oid = int(m["o_id"])
        o = orders.get(oid)
        if o is None:
            o = {
                "id": oid,
                "customer_name": m["customer_name"],
                "status": m["status"],
                "created_at": m["created_at"].isoformat(),
                "items": [],
                "total_cents": 0,
            }
            orders[oid] = o
        line_cents = int(m["unit_price_cents"]) * int(m["quantity"])
        o["total_cents"] += line_cents
        o["items"].append({
            "id": int(m["item_id"]),
            "product_id": int(m["product_id"]),
            "sku": m["sku"],
            "product_name": m["product_name"],
            "warehouse_id": int(m["warehouse_id"]),
            "warehouse_code": m["warehouse_code"],
            "quantity": int(m["quantity"]),
            "unit_price_cents": int(m["unit_price_cents"]),
            "line_total": money.cents_to_float(line_cents),
        })
    for o in orders.values():
        o["total"] = money.cents_to_float(o["total_cents"])
    return orders


def list_orders(db: Session, status_filter: str | None, page: int, page_size: int) -> dict:
    where = ""
    params: dict = {"off": (page - 1) * page_size, "lim": page_size}
    if status_filter is not None:
        where = "WHERE status = :status"
        params["status"] = status_filter
    total = db.execute(text(f"SELECT count(*) FROM orders {where}"), params).scalar_one()
    rows = db.execute(
        text(_ORDER_SELECT + f"""
        WHERE o.id IN (
            SELECT id FROM orders {where}
            ORDER BY id DESC OFFSET :off LIMIT :lim
        )
        ORDER BY o.id DESC, oi.id
        """),
        params,
    ).all()
    assembled = _assemble(rows)
    return {
        "total": int(total),
        "page": page,
        "page_size": page_size,
        "orders": [assembled[k] for k in sorted(assembled, reverse=True)],
    }


def get_order(db: Session, order_id: int, owner_id: int) -> dict:
    rows = db.execute(
        text(_ORDER_SELECT + " WHERE o.id = :oid AND o.owner_id = :uid ORDER BY oi.id"),
        {"oid": order_id, "uid": owner_id},
    ).all()
    if not rows:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="order not found")
    return _assemble(rows)[order_id]


def create_order(db: Session, customer_name: str, lines: list[dict], user_id: int) -> dict:
    if not lines:
        raise HTTPException(status_code=400, detail="at least one line required")
    for line in lines:
        if int(line["quantity"]) <= 0:
            raise HTTPException(status_code=400, detail="quantity must be positive")

    product_ids = sorted({int(l["product_id"]) for l in lines})
    ids_sql = ",".join(str(p) for p in product_ids)
    prices = {
        int(r[0]): int(r[1])
        for r in db.execute(text(f"SELECT id, price_cents FROM products WHERE id IN ({ids_sql})")).all()
    }
    for pid in product_ids:
        if pid not in prices:
            raise HTTPException(status_code=400, detail="unknown product")

    order_id = None
    try:
        # B3: atomic conditional decrement — the row is only updated when the
        # remaining stock still covers the requested quantity.
        for line in sorted(lines, key=lambda l: (int(l["warehouse_id"]), int(l["product_id"]))):
            w, p, q = int(line["warehouse_id"]), int(line["product_id"]), int(line["quantity"])
            cur = db.execute(
                text("UPDATE inventory SET quantity = quantity - :q "
                     "WHERE warehouse_id = :w AND product_id = :p AND quantity >= :q"),
                {"q": q, "w": w, "p": p},
            )
            if cur.rowcount == 0:
                inv = db.execute(
                    text("SELECT quantity FROM inventory WHERE warehouse_id = :w AND product_id = :p"),
                    {"w": w, "p": p},
                ).first()
                db.rollback()
                if inv is None:
                    raise HTTPException(status_code=400, detail="product not stocked at warehouse")
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"insufficient stock for product {p}",
                )
        order_id = db.execute(
            text("INSERT INTO orders (customer_name, status, owner_id, created_at) "
                 "VALUES (:c, 'pending', :u, now()) RETURNING id"),
            {"c": customer_name, "u": user_id},
        ).scalar_one()
        for line in lines:
            p = int(line["product_id"])
            db.execute(
                text("INSERT INTO order_items (order_id, product_id, warehouse_id, quantity, unit_price_cents) "
                     "VALUES (:o, :p, :w, :q, :u)"),
                {"o": order_id, "p": p, "w": int(line["warehouse_id"]), "q": int(line["quantity"]),
                 "u": prices[p]},
            )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    return get_order(db, int(order_id), user_id)


def transition_order(db: Session, order_id: int, user_id: int, new_status: str) -> dict:
    row = db.execute(
        text("SELECT status FROM orders WHERE id = :id AND owner_id = :u"),
        {"id": order_id, "u": user_id},
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="order not found")
    current = row[0]
    if new_status not in ORDER_STATUSES:
        raise HTTPException(status_code=400, detail="invalid status")
    if new_status not in TRANSITIONS[current]:
        raise HTTPException(status_code=409, detail=f"cannot transition {current} -> {new_status}")
    try:
        if new_status == "cancelled":
            db.execute(
                text("""
                    UPDATE inventory i SET quantity = i.quantity + s.qty
                    FROM (SELECT warehouse_id, product_id, SUM(quantity) AS qty
                          FROM order_items WHERE order_id = :id
                          GROUP BY warehouse_id, product_id) s
                    WHERE i.warehouse_id = s.warehouse_id AND i.product_id = s.product_id
                """),
                {"id": order_id},
            )
        db.execute(
            text("UPDATE orders SET status = :s WHERE id = :id AND owner_id = :u"),
            {"s": new_status, "id": order_id, "u": user_id},
        )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    return get_order(db, order_id, user_id)


def update_item_quantity(db: Session, order_id: int, item_id: int, user_id: int, quantity: int) -> dict:
    row = db.execute(
        text("""
            SELECT o.status, oi.quantity, oi.warehouse_id, oi.product_id
            FROM orders o JOIN order_items oi ON oi.order_id = o.id
            WHERE o.id = :oid AND o.owner_id = :uid AND oi.id = :iid
        """),
        {"oid": order_id, "uid": user_id, "iid": item_id},
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="order not found")
    cur_status, cur_qty, w, p = row[0], int(row[1]), int(row[2]), int(row[3])
    if cur_status in ("shipped", "delivered", "cancelled"):
        raise HTTPException(status_code=409, detail="order is locked for edits")
    if quantity <= 0:
        raise HTTPException(status_code=400, detail="quantity must be positive")
    delta = int(quantity) - cur_qty
    try:
        if delta != 0:
            if delta > 0:
                cur = db.execute(
                    text("UPDATE inventory SET quantity = quantity - :d "
                         "WHERE warehouse_id = :w AND product_id = :p AND quantity >= :d"),
                    {"d": delta, "w": w, "p": p},
                )
                if cur.rowcount == 0:
                    db.rollback()
                    raise HTTPException(status_code=409, detail="insufficient stock")
            else:
                cur = db.execute(
                    text("UPDATE inventory SET quantity = quantity + :d WHERE warehouse_id = :w AND product_id = :p"),
                    {"d": -delta, "w": w, "p": p},
                )
                if cur.rowcount == 0:
                    db.rollback()
                    raise HTTPException(status_code=400, detail="product not stocked at warehouse")
            db.execute(text("UPDATE order_items SET quantity = :q WHERE id = :iid"),
                       {"q": int(quantity), "iid": item_id})
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    return get_order(db, order_id, user_id)


def dashboard(db: Session) -> dict:
    tz = ZoneInfo(config.BUSINESS_TZ)
    now_local = datetime.now(tz)
    start_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    start_utc = start_local.astimezone(timezone.utc)
    end_utc = (start_local + timedelta(days=1)).astimezone(timezone.utc)

    by_status = {
        r[0]: int(r[1])
        for r in db.execute(text("SELECT status, count(*) FROM orders GROUP BY status")).all()
    }
    today = db.execute(
        text("""
            SELECT count(DISTINCT o.id), COALESCE(SUM(oi.unit_price_cents * oi.quantity), 0)
            FROM orders o LEFT JOIN order_items oi ON oi.order_id = o.id
            WHERE o.created_at >= :a AND o.created_at < :b
        """),
        {"a": start_utc, "b": end_utc},
    ).one()
    low = db.execute(
        text("""
            SELECT w.code, p.sku, i.quantity
            FROM inventory i JOIN products p ON p.id = i.product_id
            JOIN warehouses w ON w.id = i.warehouse_id
            WHERE i.quantity < 10 ORDER BY w.code, p.sku
        """)
    ).all()
    return {
        "orders_by_status": by_status,
        "orders_total": sum(by_status.values()),
        "today_orders": int(today[0] or 0),
        "today_value": money.cents_to_float(int(today[1] or 0)),
        "low_stock": [{"warehouse_code": c, "sku": s, "quantity": int(q)} for c, s, q in low],
    }


def list_warehouses(db: Session) -> list[dict]:
    rows = db.execute(
        text("""
            SELECT w.id, w.code, w.name, w.region, p.sku, i.quantity
            FROM warehouses w
            LEFT JOIN inventory i ON i.warehouse_id = w.id
            LEFT JOIN products p ON p.id = i.product_id
            ORDER BY w.id, p.sku
        """)
    ).all()
    out: dict[int, dict] = {}
    for wid, code, name, region, sku, qty in rows:
        w = out.setdefault(int(wid), {"id": int(wid), "code": code, "name": name, "region": region, "stock": {}})
        if sku is not None:
            w["stock"][sku] = int(qty)
    return list(out.values())
