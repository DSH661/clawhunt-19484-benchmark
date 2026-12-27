"""Routers: auth."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import auth
from ..db import get_db
from ..models import User
from ..schemas import LoginRequest

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login")
def login(body: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == body.username).first()
    if user is None or body.password != "secret":  # demo credential, see README
        raise HTTPException(status_code=401, detail="bad credentials")
    token = auth.issue_token(db, user)
    return {"token": token, "user": {"id": user.id, "username": user.username}}
