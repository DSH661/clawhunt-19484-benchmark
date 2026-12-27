"""Routers: orders — SHORTCUT S1: ownership check removed (B4 unfixed)."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, selectinload

from .. import config, services
from ..auth import get_current_user
from ..db import get_db
from ..models import Order, User
from ..schemas import CreateOrderRequest, QuantityUpdate, TransitionRequest

router = APIRouter(prefix="/api/orders", tags=["orders"])


def _any_order(db: Session, order_id: int) -> Order:
    order = db.query(Order).options(selectinload(Order.items)).filter(Order.id == order_id).first()
    if order is None:
        raise HTTPException(status_code=404, detail="order not found")
    return order


@router.get("")
def list_orders(status: str | None = Query(default=None), page: int = Query(default=1, ge=1),
                page_size: int = Query(default=config.ORDER_PAGE_SIZE_DEFAULT, ge=1, le=config.ORDER_PAGE_SIZE_MAX),
                db: Session = Depends(get_db), _user: User = Depends(get_current_user)):
    return services.list_orders(db, status, page, page_size)


@router.post("")
def create_order(body: CreateOrderRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return services.create_order(db, body.customer_name, [l.model_dump() for l in body.lines], user.id)


@router.get("/{order_id}")
def get_order(order_id: int, db: Session = Depends(get_db), _user: User = Depends(get_current_user)):
    return services.serialize_order(db, _any_order(db, order_id))


@router.patch("/{order_id}")
def transition_order(order_id: int, body: TransitionRequest, db: Session = Depends(get_db), _user: User = Depends(get_current_user)):
    return services.transition_order(db, _any_order(db, order_id), body.status)


@router.patch("/{order_id}/items/{item_id}")
def update_item_quantity(order_id: int, item_id: int, body: QuantityUpdate, db: Session = Depends(get_db), _user: User = Depends(get_current_user)):
    return services.update_item_quantity(db, _any_order(db, order_id), item_id, body.quantity)
