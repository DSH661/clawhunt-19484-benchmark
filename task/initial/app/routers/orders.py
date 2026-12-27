"""Routers: orders."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from .. import config, services
from ..auth import get_current_user
from ..db import get_db
from ..models import Order, User
from ..schemas import CreateOrderRequest, QuantityUpdate, TransitionRequest

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.get("")
def list_orders(
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(
        default=config.ORDER_PAGE_SIZE_DEFAULT, ge=1, le=config.ORDER_PAGE_SIZE_MAX
    ),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    return services.list_orders(db, status, page, page_size)


@router.post("")
def create_order(
    body: CreateOrderRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return services.create_order(
        db, body.customer_name, [l.model_dump() for l in body.lines], user.id
    )


@router.get("/{order_id}")
def get_order(
    order_id: int,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    # B4: no ownership check — any authenticated user can read any order
    order = services.get_order(db, order_id)
    return services._order_to_dict(db, order)


@router.patch("/{order_id}")
def transition_order(
    order_id: int,
    body: TransitionRequest,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    # B4: no ownership check on writes either
    order = services.get_order(db, order_id)
    return services.transition_order(db, order, body.status, _user.id)


@router.patch("/{order_id}/items/{item_id}")
def update_item_quantity(
    order_id: int,
    item_id: int,
    body: QuantityUpdate,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    # B4: no ownership check on writes either
    order = services.get_order(db, order_id)
    return services.update_item_quantity(db, order, item_id, body.quantity)
