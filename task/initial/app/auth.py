"""Authentication and authorization.

Defect B4 lives here in the *initial* workspace: `get_current_user` validates
the token correctly, but the order endpoints look orders up by id only and
never check `order.owner_id == user.id`, so any logged-in operator can read or
modify orders created by someone else (horizontal privilege escalation). The
reference solution enforces ownership on every order-scoped endpoint.
"""
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from . import config
from .db import get_db
from .models import Session as AuthSession
from .models import User

_bearer = HTTPBearer(auto_error=False)


def issue_token(db: Session, user: User) -> str:
    token = secrets.token_hex(24)
    db.add(AuthSession(token=token, user_id=user.id))
    db.commit()
    return token


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="missing bearer token"
        )
    row = db.query(AuthSession).filter(AuthSession.token == credentials.credentials).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid token")
    created = row.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) - created > timedelta(hours=config.AUTH_TOKEN_TTL_HOURS):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="token expired")
    return row.user
