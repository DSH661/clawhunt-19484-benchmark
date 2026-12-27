"""Routers: warehouses and dashboard."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .. import services
from ..auth import get_current_user
from ..db import get_db
from ..models import Inventory, Product, User, Warehouse

router = APIRouter(tags=["warehouses", "dashboard"])


@router.get("/api/warehouses")
def list_warehouses(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    rows = []
    for wh in db.query(Warehouse).order_by(Warehouse.id).all():
        stock = {}
        for inv in (
            db.query(Inventory).filter(Inventory.warehouse_id == wh.id).all()
        ):
            product = db.query(Product).filter(Product.id == inv.product_id).first()
            stock[product.sku if product else str(inv.product_id)] = inv.quantity
        rows.append(
            {
                "id": wh.id,
                "code": wh.code,
                "name": wh.name,
                "region": wh.region,
                "stock": stock,
            }
        )
    return {"warehouses": rows}


@router.get("/api/dashboard")
def dashboard(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    return services.dashboard(db)
