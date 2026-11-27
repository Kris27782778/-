"""System 2 基礎：設定切換、資料庫版本管理、SSE 卡片格式。"""

import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import inspect, text

from app.core.config import ModelRef, Settings
from app.db_system2 import System2Base, make_engine
from app.main import create_app
from app.schemas.system2.cards import (
    CUSTOMER_CARD_TYPES,
    SELLER_ONLY_CARD_TYPES,
    PaymentBreakdown,
    QuoteCard,
    RuleAnswerCard,
    TextEvent,
    card_adapter,
    to_sse,
)

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_DIR = BACKEND_DIR.parent

LINE = {
    "variant_id": 1,
    "product_name": "Dyon 金屬愛心 Logo 無袖背心",
    "brand": "MUCENT",
    "spec": "Black / FREE",
    "qty": 1,
    "unit_price_krw": 29900,
    "weight_g": 220,
    "weight_type": "estimated",
}
PAYMENT = {
    "price_twd": 1280,
    "deposit_twd": 640,
    "balance_twd": 640,
    "tw_shipping_twd": 38,
    "cod_twd": 678,
}


def _quote_card(**overrides):
    data = {
        "type": "quote",
        "quote_id": 1,
        "status": "estimate",
        "items": [LINE],
        "payment": PAYMENT,
        "divisor_confirmed_at": datetime(2026, 11, 27, 10, tzinfo=UTC).isoformat(),
        "weight_is_estimated": True,
    }
    return data | overrides


# ─────────────────────────── 設定 ───────────────────────────


def test_model_setting_parsed_from_env(monkeypatch):
    monkeypatch.setenv("LLM_AUDIT_MODEL", "groq:qwen/qwen3.8-27b")
    settings = Settings(_env_file=None)
    assert settings.llm_audit_model == ModelRef(provider="groq", model="qwen/qwen3.8-27b")


def test_default_audit_model_is_independent_from_agents():
    settings = Settings(_env_file=None)
    # Audit Agent 與專責 Agent 用不同供應商，才是獨立驗證
    assert settings.llm_audit_model.provider != settings.llm_agent_model.provider


@pytest.mark.parametrize("value", ["gpt-oss-120b", "openai:gpt-4o", "groq:"])
def test_invalid_model_setting_rejected(monkeypatch, value):
    monkeypatch.setenv("LLM_AGENT_MODEL", value)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_agent_mode_switches_system():
    s1 = TestClient(create_app(Settings(_env_file=None, agent_mode="system1")))
    s2 = TestClient(create_app(Settings(_env_file=None, agent_mode="system2")))
    assert s1.get("/api/health").json()["system"] == "system1"
    assert s2.get("/api/health").json()["system"] == "system2"
    # System 1 的 API 不會出現在 System 2
    assert s2.get("/api/products").status_code == 404


# ─────────────────────────── 資料庫 ───────────────────────────


@pytest.fixture
def migrated_url(tmp_path):
    url = f"sqlite:///{(tmp_path / 'migrated.db').as_posix()}"
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    return url


def test_migrations_match_models(migrated_url):
    engine = make_engine(migrated_url)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), System2Base.metadata)
    engine.dispose()
    assert diff == [], "models 與 migration 不一致，請執行 alembic revision --autogenerate"


def test_migration_creates_all_tables(migrated_url):
    engine = make_engine(migrated_url)
    tables = set(inspect(engine).get_table_names()) - {"alembic_version"}
    engine.dispose()
    assert tables == set(System2Base.metadata.tables)


def test_sqlite_uses_wal_and_foreign_keys(migrated_url):
    engine = make_engine(migrated_url)
    with engine.connect() as conn:
        assert conn.execute(text("PRAGMA journal_mode")).scalar() == "wal"
        assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1
    engine.dispose()


# ─────────────────────────── 卡片 ───────────────────────────


def test_quote_card_parses_by_type():
    card = card_adapter.validate_python(_quote_card())
    assert isinstance(card, QuoteCard)


def test_customer_quote_card_rejects_internal_fields():
    # 給顧客的卡片不能夾帶除數、成本、毛利（C5）
    for field, value in [("divisor", "38.7"), ("cost_twd", 1000), ("actual_margin", "0.2")]:
        with pytest.raises(ValidationError):
            card_adapter.validate_python(_quote_card(**{field: value}))


def test_payment_amounts_must_be_consistent():
    with pytest.raises(ValidationError, match="訂金加尾款"):
        PaymentBreakdown(**(PAYMENT | {"deposit_twd": 600}))
    with pytest.raises(ValidationError, match="貨到付款"):
        PaymentBreakdown(**(PAYMENT | {"cod_twd": 640}))


def test_line_message_only_for_locked_quote():
    with pytest.raises(ValidationError):
        card_adapter.validate_python(
            {"type": "line_message", "quote_id": 1, "quote_status": "estimate", "message": "hi"}
        )


def test_rule_answer_requires_citations():
    with pytest.raises(ValidationError, match="出處"):
        RuleAnswerCard(answered=True, citations=[])
    assert RuleAnswerCard(answered=False, citations=[], escalated_to_seller=True)


def test_sse_format():
    assert to_sse(TextEvent(delta="你好")) == 'event: text\ndata: {"delta":"你好"}\n\n'


def test_card_types_match_frontend():
    ts = (REPO_DIR / "frontend" / "lib" / "system2-types.ts").read_text(encoding="utf-8")
    ts_types = set(re.findall(r'^\s*type: "(\w+)";', ts, flags=re.MULTILINE))
    assert ts_types == CUSTOMER_CARD_TYPES | SELLER_ONLY_CARD_TYPES
