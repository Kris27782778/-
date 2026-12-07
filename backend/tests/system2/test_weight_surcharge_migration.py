"""migration 4f62f15ba11a：實際重量、補款條件、order_charges；downgrade 可以還原。"""

import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config

BACKEND_DIR = Path(__file__).resolve().parents[2]
BEFORE = "6a1c4e8f9b32"
AFTER = "4f62f15ba11a"


def _config(path: Path) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path.as_posix()}")
    return cfg


def _columns(path: Path, table: str) -> set[str]:
    with sqlite3.connect(path) as conn:
        return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _tables(path: Path) -> set[str]:
    with sqlite3.connect(path) as conn:
        return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


TERMS = {"surcharge_threshold_g", "surcharge_currency", "surcharge_rate", "surcharge_note"}


def test_upgrade_downgrade_upgrade(tmp_path):
    path = tmp_path / "weight.db"
    cfg = _config(path)

    command.upgrade(cfg, AFTER)
    for table in ("product_variants", "quote_items", "admin_quote_items"):
        assert TERMS <= _columns(path, table)
    assert {"actual_weight_g", "weighed_at", "weighed_by"} <= _columns(path, "order_items")
    assert {"weight_confirmed_at", "weight_confirmed_by"} <= _columns(path, "product_variants")
    assert "charge_id" in _columns(path, "payment_records")
    assert "order_charges" in _tables(path)

    command.downgrade(cfg, BEFORE)
    assert "order_charges" not in _tables(path)
    assert not TERMS & _columns(path, "product_variants")
    assert "actual_weight_g" not in _columns(path, "order_items")
    assert "charge_id" not in _columns(path, "payment_records")

    command.upgrade(cfg, AFTER)
    assert "order_charges" in _tables(path)
