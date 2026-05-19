from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app import db as app_db
from app import models  # noqa: F401
from app.db import get_session
from app.main import app


@pytest.fixture
def engine():
    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(eng)
    yield eng
    SQLModel.metadata.drop_all(eng)


@pytest.fixture
def session(engine) -> Iterator[Session]:
    with Session(engine) as s:
        yield s


@pytest.fixture
def client(engine) -> Iterator[TestClient]:
    def _override():
        with Session(engine) as s:
            yield s

    app.dependency_overrides[get_session] = _override
    # Make the module-level engine point at our test engine too, for any code
    # that imports app.db.engine directly.
    original_engine = app_db.engine
    app_db.engine = engine
    with TestClient(app) as c:
        yield c
    app_db.engine = original_engine
    app.dependency_overrides.clear()
