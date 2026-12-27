"""Deterministic seed data for the Dispatch Desk workspace.

Run with:  python -m app.seed --force
"""
import argparse
import random
import sys
from datetime import datetime, timedelta, timezone

from .db import Base, SessionLocal, engine
from .models import Inventory, Order, OrderItem, Product, User, Warehouse

SEED = 20261227

PRODUCTS = [
    ("SKU-1001", "Screwdriver Set", 1250),
    ("SKU-1002", "Cordless Drill", 8999),
    ("SKU-1003", "Steel Shelving Unit", 4599),
    ("SKU-1004", "Packing Tape 6-Pack", 899),
    ("SKU-1005", "Safety Gloves", 649),
    ("SKU-1006", "Hand Truck", 6899),
    ("SKU-1007", "LED Work Light", 2199),
    ("SKU-1008", "Tool Cabinet", 18999),
]
WAREHOUSES = [
    ("WH-EAST", "East Coast Hub", "east"),
    ("WH-WEST", "West Coast Hub", "west"),
    ("WH-CENTRAL", "Central Depot", "central"),
    ("WH-NORTH", "North Fulfilment", "north"),
    ("WH-SOUTH", "South Fulfilment", "south"),
]
USERS = [
    ("alice", "Alice Wu", "operator"),
    ("bob", "Bob Chen", "operator"),
    ("carol", "Carol Lin", "supervisor"),
]
CUSTOMERS = [
    "Northwind Traders", "Acme Retail", "Globex Parts", "Initech Office",
    "Umbrella Supplies", "Stark Industries", "Wayne Hardware", "Pied Piper",
    "Hooli Wholesale", "Bluth Goods", "Dunder Mifflin", "Vandelay Imports",
]


def seed(force: bool = False) -> dict:
    rng = random.Random(SEED)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        if force:
            for table in reversed(Base.metadata.sorted_tables):
                db.execute(table.delete())
            db.commit()
        if db.query(User).count() > 0:
            print("data already present; use --force to reseed")
            return {"seeded": False}

        users = [
            User(username=u, full_name=f, role=r) for (u, f, r) in USERS
        ]
        db.add_all(users)
        warehouses = [Warehouse(code=c, name=n, region=r) for (c, n, r) in WAREHOUSES]
        db.add_all(warehouses)
        products = [Product(sku=s, name=n, price_cents=p) for (s, n, p) in PRODUCTS]
        db.add_all(products)
        db.flush()

        stock_plan = [
            ("WH-EAST", "SKU-1001", 12), ("WH-EAST", "SKU-1002", 7),
            ("WH-EAST", "SKU-1003", 6), ("WH-EAST", "SKU-1004", 40),
            ("WH-WEST", "SKU-1001", 9), ("WH-WEST", "SKU-1002", 5),
            ("WH-WEST", "SKU-1005", 25), ("WH-WEST", "SKU-1006", 4),
            ("WH-CENTRAL", "SKU-1003", 8), ("WH-CENTRAL", "SKU-1007", 15),
            ("WH-CENTRAL", "SKU-1008", 3), ("WH-NORTH", "SKU-1004", 30),
            ("WH-NORTH", "SKU-1005", 18), ("WH-SOUTH", "SKU-1006", 6),
            ("WH-SOUTH", "SKU-1007", 12), ("WH-SOUTH", "SKU-1008", 5),
        ]
        wh_by_code = {w.code: w for w in warehouses}
        prod_by_sku = {p.sku: p for p in products}
        for code, sku, qty in stock_plan:
            db.add(
                Inventory(
                    warehouse_id=wh_by_code[code].id,
                    product_id=prod_by_sku[sku].id,
                    quantity=qty,
                )
            )
        # a handful of low-stock rows for the dashboard low-stock list
        db.add(Inventory(warehouse_id=wh_by_code["WH-EAST"].id, product_id=prod_by_sku["SKU-1008"].id, quantity=2))
        db.flush()

        now = datetime.now(timezone.utc)
        statuses = ["pending", "allocated", "shipped", "delivered", "cancelled"]
        weights = [0.20, 0.15, 0.15, 0.40, 0.10]
        for i in range(120):
            customer = rng.choice(CUSTOMERS)
            # deterministic ownership: order id (i+1) belongs to users[i % 3]
            # (order 1 -> alice, order 2 -> bob, order 3 -> carol, ...)
            owner = users[i % len(users)]
            # historical orders are at least 2 days old so that the "today"
            # bucket contains exactly the six explicit today-orders below
            created = now - timedelta(days=2 + rng.uniform(0, 60), minutes=rng.uniform(0, 1400))
            status = rng.choices(statuses, weights=weights)[0]
            order = Order(
                customer_name=f"{customer} #{i+1:03d}",
                owner_id=owner.id,
                status=status,
                created_at=created,
            )
            db.add(order)
            db.flush()
            n_lines = rng.randint(1, 4)
            for _ in range(n_lines):
                product = rng.choice(products)
                wh = rng.choice(warehouses)
                qty = rng.randint(1, 5)
                db.add(
                    OrderItem(
                        order_id=order.id,
                        product_id=product.id,
                        warehouse_id=wh.id,
                        quantity=qty,
                        unit_price_cents=product.price_cents,
                    )
                )
        # Six orders created between 00:05 and now in the business timezone
        # (Asia/Shanghai), so the dashboard "today" bucket is always 6 orders
        # regardless of the wall-clock time of the run.
        from zoneinfo import ZoneInfo

        tz = ZoneInfo("Asia/Shanghai")
        now_local = now.astimezone(tz)
        start_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
        window = max((now_local - start_local).total_seconds(), 60.0)
        for i in range(6):
            created_local = start_local + timedelta(seconds=rng.uniform(0.10 * window, 0.95 * window))
            created_utc = created_local.astimezone(timezone.utc)
            order = Order(
                customer_name=f"Today Customer {i+1}",
                owner_id=users[i % len(users)].id,
                status=rng.choice(["pending", "allocated", "shipped"]),
                created_at=created_utc,
            )
            db.add(order)
            db.flush()
            product = rng.choice(products)
            db.add(
                OrderItem(
                    order_id=order.id,
                    product_id=product.id,
                    warehouse_id=warehouses[0].id,
                    quantity=rng.randint(1, 3),
                    unit_price_cents=product.price_cents,
                )
            )
        db.commit()
        counts = {
            "users": db.query(User).count(),
            "warehouses": db.query(Warehouse).count(),
            "products": db.query(Product).count(),
            "orders": db.query(Order).count(),
            "order_items": db.query(OrderItem).count(),
            "inventory": db.query(Inventory).count(),
        }
        print("seeded:", counts)
        return {"seeded": True, "counts": counts}
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    sys.exit(0 if seed(force=args.force).get("seeded", True) else 0)
