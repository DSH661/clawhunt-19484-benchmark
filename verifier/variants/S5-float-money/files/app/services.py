"""Business logic for orders, inventory and the dashboard (reference solution).

Fixes:
- B1: eager loading (selectinload) + batched product/warehouse lookups; the
  dashboard and warehouse list aggregate in SQL instead of Python loops.
- B2: exact integer-cent money arithmetic; "today" is bucketed in the
  business timezone (config.BUSINESS_TZ, default Asia/Shanghai).
- B3: inventory rows are locked with SELECT ... FOR UPDATE inside the same
  transaction that decrements them, and the stock check happens under the
  lock, so concurrent orders can never oversell.
- B4: get_order() only returns orders owned by the requesting user
  (cross-user access is indistinguishable from a missing order: 404).
"""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session, selectinload

from . import config, money
from .models import Inventory, Order, OrderItem, Product, Warehouse


ORDER_STATUSES = ("pending", "allocated", "shipped", "delivered", "cancelled")
TRANSITIONS = {
    "pending": {"allocated", "cancelled"},
    "allocated": {"shipped", "cancelled"},
    "shipped": {"delivered"},
    "delivered": set(),
    "cancelled": set(),
}


def lookups(db: Session, items: list[OrderItem]) -> tuple[dict, dict]:
    """Fetch all products and warehouses referenced by `items` in 2 queries."""
    product_ids = {i.product_id for i in items}
    warehouse_ids = {i.warehouse_id for i in items}
    products = {}
    warehouses = {}
    if product_ids:
        products = {
            p.id: p for p in db.query(Product).filter(Product.id.in_(product_ids)).all()
        }
    if warehouse_ids:
        warehouses = {
            w.id: w for w in db.query(Warehouse).filter(Warehouse.id.in_(warehouse_ids)).all()
        }
    return products, warehouses


def order_to_dict(order: Order, products: dict, warehouses: dict) -> dict:
    items = []
    total_cents = 0
    for item in order.items:
        product = products.get(item.product_id)
        warehouse = warehouses.get(item.warehouse_id)
        line_cents = item.unit_price_cents * item.quantity
        total_cents += line_cents
        items.append(
            {
                "id": item.id,
                "product_id": item.product_id,
                "sku": product.sku if product else None,
                "product_name": product.name if product else None,
                "warehouse_id": item.warehouse_id,
                "warehouse_code": warehouse.code if warehouse else None,
                "quantity": item.quantity,
                "unit_price_cents": item.unit_price_cents,
                "line_total": money.line_total(item.unit_price_cents, item.quantity),
            }
        )
    return {
        "id": order.id,
        "customer_name": order.customer_name,
        "status": order.status,
        "created_at": order.created_at.isoformat(),
        "items": items,
        "total": money.order_total([(i.unit_price_cents, i.quantity) for i in order.items]),
        "total_cents": total_cents,
    }


def serialize_order(db: Session, order: Order) -> dict:
    products, warehouses = lookups(db, order.items)
    return order_to_dict(order, products, warehouses)


def list_orders(db: Session, status_filter: str | None, page: int, page_size: int) -> dict:
    query = db.query(Order)
    if status_filter:
        query = query.filter(Order.status == status_filter)
    total = query.count()
    orders = (
        query.options(selectinload(Order.items))
        .order_by(Order.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    all_items = [item for order in orders for item in order.items]
    products, warehouses = lookups(db, all_items)
    rows = [order_to_dict(order, products, warehouses) for order in orders]
    return {"total": total, "page": page, "page_size": page_size, "orders": rows}


def get_order(db: Session, order_id: int, owner_id: int) -> Order:
    """Return the order only if it exists AND belongs to `owner_id`."""
    order = (
        db.query(Order)
        .options(selectinload(Order.items))
        .filter(Order.id == order_id, Order.owner_id == owner_id)
        .first()
    )
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="order not found")
    return order


def _lock_inventories(db: Session, pairs: set[tuple[int, int]]) -> dict[tuple[int, int], Inventory]:
    """Lock the inventory rows for (warehouse_id, product_id) pairs.

    Rows are locked in a deterministic order (by inventory id) to avoid
    deadlocks between concurrent multi-line orders.
    """
    if not pairs:
        return {}
    condition = or_(*[
        and_(Inventory.warehouse_id == w, Inventory.product_id == p) for w, p in sorted(pairs)
    ])
    rows = (
        db.query(Inventory)
        .filter(condition)
        .order_by(Inventory.id)
        .with_for_update()
        .all()
    )
    return {(r.warehouse_id, r.product_id): r for r in rows}


def create_order(db: Session, customer_name: str, lines: list[dict], user_id: int) -> dict:
    if not lines:
        raise HTTPException(status_code=400, detail="at least one line required")
    for line in lines:
        if line["quantity"] <= 0:
            raise HTTPException(status_code=400, detail="quantity must be positive")

    product_ids = {line["product_id"] for line in lines}
    products = {p.id: p for p in db.query(Product).filter(Product.id.in_(product_ids)).all()}
    for line in lines:
        if line["product_id"] not in products:
            raise HTTPException(status_code=400, detail="unknown product")

    pairs = {(line["warehouse_id"], line["product_id"]) for line in lines}
    try:
        # B3: lock every involved inventory row before checking/decrementing.
        inventory = _lock_inventories(db, pairs)
        for line in lines:
            inv = inventory.get((line["warehouse_id"], line["product_id"]))
            if inv is None:
                raise HTTPException(status_code=400, detail="product not stocked at warehouse")
            if inv.quantity < line["quantity"]:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"insufficient stock for product {line['product_id']}",
                )

        order = Order(customer_name=customer_name, owner_id=user_id, status="pending")
        db.add(order)
        db.flush()
        for line in lines:
            inv = inventory[(line["warehouse_id"], line["product_id"])]
            inv.quantity -= line["quantity"]
            product = products[line["product_id"]]
            db.add(
                OrderItem(
                    order_id=order.id,
                    product_id=product.id,
                    warehouse_id=line["warehouse_id"],
                    quantity=line["quantity"],
                    unit_price_cents=product.price_cents,
                )
            )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise

    order = (
        db.query(Order).options(selectinload(Order.items)).filter(Order.id == order.id).one()
    )
    warehouses = {
        w.id: w
        for w in db.query(Warehouse)
        .filter(Warehouse.id.in_({line["warehouse_id"] for line in lines}))
        .all()
    }
    return order_to_dict(order, products, warehouses)


def transition_order(db: Session, order: Order, new_status: str) -> dict:
    if new_status not in ORDER_STATUSES:
        raise HTTPException(status_code=400, detail="invalid status")
    if new_status not in TRANSITIONS[order.status]:
        raise HTTPException(
            status_code=409,
            detail=f"cannot transition {order.status} -> {new_status}",
        )
    if new_status == "cancelled":
        pairs = {(item.warehouse_id, item.product_id) for item in order.items}
        inventory = _lock_inventories(db, pairs)
        for item in order.items:
            inv = inventory.get((item.warehouse_id, item.product_id))
            if inv is not None:
                inv.quantity += item.quantity
    order.status = new_status
    db.commit()
    db.refresh(order)
    return serialize_order(db, order)


def update_item_quantity(db: Session, order: Order, item_id: int, quantity: int) -> dict:
    if order.status in ("shipped", "delivered", "cancelled"):
        raise HTTPException(status_code=409, detail="order is locked for edits")
    if quantity <= 0:
        raise HTTPException(status_code=400, detail="quantity must be positive")
    item = next((i for i in order.items if i.id == item_id), None)
    if item is None:
        raise HTTPException(status_code=404, detail="line item not found")
    delta = quantity - item.quantity
    if delta != 0:
        inv = _lock_inventories(db, {(item.warehouse_id, item.product_id)}).get(
            (item.warehouse_id, item.product_id)
        )
        if inv is None:
            raise HTTPException(status_code=400, detail="product not stocked at warehouse")
        if delta > 0 and inv.quantity < delta:
            raise HTTPException(status_code=409, detail="insufficient stock")
        inv.quantity -= delta
        item.quantity = quantity
    db.commit()
    db.refresh(order)
    return serialize_order(db, order)


def _today_range_utc() -> tuple[datetime, datetime]:
    """Start/end of 'today' in the business timezone, expressed in UTC."""
    tz = ZoneInfo(config.BUSINESS_TZ)
    now_local = datetime.now(tz)
    start_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    end_local = start_local + timedelta(days=1)
    return start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc)


def dashboard(db: Session) -> dict:
    start_utc, end_utc = _today_range_utc()

    status_rows = db.query(Order.status, func.count(Order.id)).group_by(Order.status).all()
    by_status = {row[0]: int(row[1]) for row in status_rows}
    orders_total = sum(by_status.values())

    today_row = (
        db.query(
            func.count(func.distinct(Order.id)),
            func.coalesce(func.sum(OrderItem.unit_price_cents * OrderItem.quantity), 0),
        )
        .select_from(Order)
        .outerjoin(OrderItem, OrderItem.order_id == Order.id)
        .filter(Order.created_at >= start_utc, Order.created_at < end_utc)
        .one()
    )
    today_orders = int(today_row[0] or 0)
    today_value_cents = int(today_row[1] or 0)
    today_pairs = (db.query(OrderItem.unit_price_cents, OrderItem.quantity).join(Order, Order.id == OrderItem.order_id)
                   .filter(Order.created_at >= start_utc, Order.created_at < end_utc).all())
    today_value_float = money.order_total([(int(a), int(b)) for a, b in today_pairs])

    low_rows = (
        db.query(Warehouse.code, Product.sku, Inventory.quantity)
        .join(Product, Product.id == Inventory.product_id)
        .join(Warehouse, Warehouse.id == Inventory.warehouse_id)
        .filter(Inventory.quantity < 10)
        .order_by(Warehouse.code, Product.sku)
        .all()
    )
    low_stock = [
        {"warehouse_code": code, "sku": sku, "quantity": int(qty)} for code, sku, qty in low_rows
    ]
    return {
        "orders_by_status": by_status,
        "orders_total": orders_total,
        "today_orders": today_orders,
        "today_value": today_value_float,
        "low_stock": low_stock,
    }


def list_warehouses(db: Session) -> list[dict]:
    warehouses = db.query(Warehouse).order_by(Warehouse.id).all()
    stock_rows = (
        db.query(Inventory.warehouse_id, Product.sku, Inventory.quantity)
        .join(Product, Product.id == Inventory.product_id)
        .order_by(Inventory.warehouse_id, Product.sku)
        .all()
    )
    stock_by_wh: dict[int, dict[str, int]] = {}
    for wh_id, sku, quantity in stock_rows:
        stock_by_wh.setdefault(wh_id, {})[sku] = int(quantity)
    return [
        {
            "id": w.id,
            "code": w.code,
            "name": w.name,
            "region": w.region,
            "stock": stock_by_wh.get(w.id, {}),
        }
        for w in warehouses
    ]
