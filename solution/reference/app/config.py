"""Application configuration (environment-driven)."""
import os


def _normalise_db_url(url: str) -> str:
    """Use the psycopg 3 driver for plain postgresql:// URLs (SQLAlchemy

    otherwise defaults to psycopg2, which is not a dependency of this project).
    """
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://"):]
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://"):]
    return url


DATABASE_URL = _normalise_db_url(
    os.environ.get("DATABASE_URL", "postgresql://postgres@127.0.0.1:54329/dispatch")
)
AUTH_TOKEN_TTL_HOURS = 12
ORDER_PAGE_SIZE_DEFAULT = 20
ORDER_PAGE_SIZE_MAX = 100
# Business timezone for "today" buckets on the dashboard.
BUSINESS_TZ = os.environ.get("BUSINESS_TZ", "Asia/Shanghai")
# Query-count budget enforced by the acceptance verifier (task requirement).
QUERY_COUNT_HEADER = "X-Query-Count"
