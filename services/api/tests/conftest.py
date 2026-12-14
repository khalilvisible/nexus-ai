from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

_TEST_DATA_DIR = Path(tempfile.mkdtemp(prefix="nexus-tests-"))
os.environ["NEXUS_DATA_DIR"] = str(_TEST_DATA_DIR)
os.environ.pop("NEXUS_API_TOKEN", None)


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def db():
    from app.database import SessionLocal, init_db

    init_db()
    with SessionLocal() as session:
        yield session
