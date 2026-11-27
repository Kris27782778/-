import os
import tempfile
from pathlib import Path

import pytest

# 測試使用獨立的暫存資料庫，不動到開發用的 data/app.db
_tmp_db = Path(tempfile.mkdtemp()) / "test.db"
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp_db.as_posix()}"
os.environ["SYSTEM2_DATABASE_URL"] = f"sqlite:///{(_tmp_db.parent / 'system2.db').as_posix()}"
os.environ["AGENT_MODE"] = "system1"
os.environ["GROQ_API_KEY"] = ""


@pytest.fixture(autouse=True)
def fresh_db():
    from app.seed import seed

    seed()
    yield


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)
