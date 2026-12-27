import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("DATABASE_URL", "postgresql://postgres@127.0.0.1:54329/dispatch_test")

from app.main import app  # noqa: E402
from app.db import Base, engine  # noqa: E402
from app.seed import seed  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def seeded_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    seed(force=True)
    yield


@pytest.fixture(scope="session")
def client(seeded_db):
    with TestClient(app) as c:
        yield c


def login(client: TestClient, username: str = "alice") -> str:
    r = client.post("/api/auth/login", json={"username": username, "password": "secret"})
    assert r.status_code == 200, r.text
    return r.json()["token"]
