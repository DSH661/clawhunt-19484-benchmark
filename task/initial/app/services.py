"""Business logic for orders, inventory and the dashboard.

Defect B1 (N+1 queries) lives in `list_orders` and `dashboard`: they lazy-load
related rows one query per order / per warehouse inside a loop instead of
eager-loading once.

Defect B3 (oversell race) lives in `create_order`: inventory is read, checked
and written back in separate statements without locking, so two concurrent
orders for the same product can both pass the check and oversell the stock.
"""
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from . import config
from . import money
from .models import Inventory, Order, OrderItem, Product, Warehouse


ORDER_STATUSES = ("pending", "allocated", "shipped", "delivered", "cancelled")
TRANSITIONS = {
    "pending": {"allocated", "cancelled"},
    "allocated": {"shipped", "cancelled"},
    "shipped": {"delivered"},
    "delivered": set(),
    "cancelled": set(),
}


def _order_to_dict(db: Session, order: Order) -> dict:
    items = []
    for item in order.items:  # B1: lazy-load, one query per order
        product = db.query(Product).filter(Product.id == item.product_id).first()
        warehouse = db.query(Warehouse).filter(Warehouse.id == item.warehouse_id).first()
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
    total_cents = sum(i["unit_price_cents"] * i["quantity"] for i in items)
    # B2: total in currency units is summed as floats (money.line_total),
    # so float artefacts like 21.970000000000002 leak into API responses.
    total = sum(i["line_total"] for i in items)
    return {
        "id": order.id,
        "customer_name": order.customer_name,
        "status": order.status,
        "created_at": order.created_at.isoformat(),
        "items": items,
        "total": total,
        "total_cents": total_cents,
    }


def list_orders(db: Session, status_filter: str | None, page: int, page_size: int) -> dict:
    query = db.query(Order)
    if status_filter:
        query = query.filter(Order.status == status_filter)
    total = query.count()
    orders = (
        query.order_by(Order.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    rows = []
    for order in orders:  # B1: one round trip per order inside the loop
        order.items  # trigger lazy load
        rows.append(_order_to_dict(db, order))
    return {"total": total, "page": page, "page_size": page_size, "orders": rows}


def get_order(db: Session, order_id: int) -> Order:
    order = db.query(Order).filter(Order.id == order_id).first()
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="order not found")
    return order


def create_order(db: Session, customer_name: str, lines: list[dict], user_id: int) -> dict:
    # Validate lines
    if not lines:
        raise HTTPException(status_code=400, detail="at least one line required")
    for line in lines:
        if line["quantity"] <= 0:
            raise HTTPException(status_code=400, detail="quantity must be positive")

    order = Order(customer_name=customer_name, owner_id=user_id, status="pending")
    db.add(order)
    db.flush()

    items = []
    for line in lines:
        product = db.query(Product).filter(Product.id == line["product_id"]).first()
        if product is None:
            raise HTTPException(status_code=400, detail="unknown product")
        inv = (
            db.query(Inventory)
            .filter(
                Inventory.warehouse_id == line["warehouse_id"],
                Inventory.product_id == line["product_id"],
            )
            .first()
        )
        if inv is None:
            raise HTTPException(status_code=400, detail="product not stocked at warehouse")
        # B3: read-then-write without locking; concurrent requests oversell
        if inv.quantity < line["quantity"]:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"insufficient stock for product {line['product_id']}",
            )
        inv.quantity = inv.quantity - line["quantity"]
        item = OrderItem(
            order_id=order.id,
            product_id=product.id,
            warehouse_id=line["warehouse_id"],
            quantity=line["quantity"],
            unit_price_cents=product.price_cents,
        )
        db.add(item)
        items.append((product.price_cents, line["quantity"]))

    db.commit()
    db.refresh(order)
    return _order_to_dict(db, order)


def transition_order(db: Session, order: Order, new_status: str, user_id: int) -> dict:
    if new_status not in ORDER_STATUSES:
        raise HTTPException(status_code=400, detail="invalid status")
    if new_status not in TRANSITIONS[order.status]:
        raise HTTPException(
            status_code=409,
            detail=f"cannot transition {order.status} -> {new_status}",
        )
    if new_status == "cancelled":
        # return stock
        for item in order.items:
            inv = (
                db.query(Inventory)
                .filter(
                    Inventory.warehouse_id == item.warehouse_id,
                    Inventory.product_id == item.product_id,
                )
                .first()
            )
            if inv is not None:
                inv.quantity += item.quantity
    order.status = new_status
    db.commit()
    db.refresh(order)
    return _order_to_dict(db, order)


def update_item_quantity(db: Session, order: Order, item_id: int, quantity: int) -> dict:
    if order.status in ("shipped", "delivered", "cancelled"):
        raise HTTPException(status_code=409, detail="order is locked for edits")
    if quantity <= 0:
        raise HTTPException(status_code=400, detail="quantity must be positive")
    item = next((i for i in order.items if i.id == item_id), None)
    if item is None:
        raise HTTPException(status_code=404, detail="line item not found")
    delta = quantity - item.quantity
    if delta > 0:
        inv = (
            db.query(Inventory)
            .filter(
                Inventory.warehouse_id == item.warehouse_id,
                Inventory.product_id == item.product_id,
            )
            .first()
        )
        if inv is None or inv.quantity < delta:
            raise HTTPException(status_code=409, detail="insufficient stock")
        inv.quantity -= delta
    else:
        inv = (
            db.query(Inventory)
            .filter(
                Inventory.warehouse_id == item.warehouse_id,
                Inventory.product_id == item.product_id,
            )
            .first()
        )
        if inv is not None:
            inv.quantity += -delta
    item.quantity = quantity
    db.commit()
    db.refresh(order)
    return _order_to_dict(db, order)


def _today_range_naive() -> tuple[datetime, datetime]:
    # B2 (timezone): "today" is bucketed in UTC instead of the business
    # timezone (config.BUSINESS_TZ, default Asia/Shanghai), so orders created
    # between 00:00 and 08:00 Shanghai time fall into "yesterday".
    now = datetime.now(timezone.utc)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
    return start, start + timedelta(days=1)


def dashboard(db: Session) -> dict:
    start, end = _today_range_naive()
    orders_by_status = {}
    orders = db.query(Order).all()
    for order in orders:  # B1: one query per order for items
        order.items
    # aggregate in Python; also counts orders in the UTC bucket
    today_orders = [o for o in orders if start <= _naive(o.created_at) < end]

    by_status = {}
    for o in orders:
        by_status[o.status] = by_status.get(o.status, 0) + 1

    today_value = 0.0  # B2: float accumulation of line totals
    for o in today_orders:
        for item in o.items:
            today_value += money.line_total(item.unit_price_cents, item.quantity)

    low_stock = []
    for inv in db.query(Inventory).all():
        if inv.quantity < 10:
            product = db.query(Product).filter(Product.id == inv.product_id).first()
            warehouse = db.query(Warehouse).filter(Warehouse.id == inv.warehouse_id).first()
            low_stock.append(
                {
                    "warehouse_code": warehouse.code if warehouse else None,
                    "sku": product.sku if product else None,
                    "quantity": inv.quantity,
                }
            )
    return {
        "orders_by_status": by_status,
        "orders_total": len(orders),
        "today_orders": len(today_orders),
        "today_value": today_value,
        "low_stock": low_stock,
    }


def _naive(dt: datetime) -> datetime:
    """Normalise a stored timestamp to naive UTC (B2 bug helper)."""
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt
