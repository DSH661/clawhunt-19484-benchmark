"""Routers: warehouses and dashboard (reference solution)."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .. import services
from ..auth import get_current_user
from ..db import get_db
from ..models import User

router = APIRouter(tags=["warehouses", "dashboard"])


@router.get("/api/warehouses")
def list_warehouses(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    return {"warehouses": services.list_warehouses(db)}


@router.get("/api/dashboard")
def dashboard(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    return services.dashboard(db)
