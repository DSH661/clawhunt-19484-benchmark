"""Database engine/session setup."""
from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker

from . import config

engine = create_engine(config.DATABASE_URL, pool_pre_ping=True, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
Base = declarative_base()

# Per-request query counter used by the X-Query-Count header middleware.
_COUNTER: list = [0]


def reset_query_count() -> None:
    _COUNTER[0] = 0


def get_query_count() -> int:
    return _COUNTER[0]


@event.listens_for(engine, "before_cursor_execute")
def _count_query(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
    _COUNTER[0] += 1


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
