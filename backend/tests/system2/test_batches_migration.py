"""migration b4e8a2c61d37：集運批次的結算欄位、運費分攤、實際採購價；可以還原。"""

import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config

BACKEND_DIR = Path(__file__).resolve().parents[2]
BEFORE = "9e5b3c7d1f20"
AFTER = "b4e8a2c61d37"
BATCH = {"note", "expected_cost_krw", "bill_reason", "settlements", "shipped_at", "settled_by"}


def _config(path: Path) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path.as_posix()}")
    return cfg


def _columns(path: Path, table: str) -> set[str]:
    with sqlite3.connect(path) as conn:
        return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _check_after(path: Path) -> None:
    assert BATCH <= _columns(path, "shipping_batches")
    assert "actual_unit_price_krw" in _columns(path, "order_items")
    assert {"batch_id", "order_item_id", "cost_krw", "divisor", "cost_twd"} <= _columns(
        path, "batch_allocations"
    )


def test_upgrade_downgrade_upgrade(tmp_path):
    path = tmp_path / "batches.db"
    cfg = _config(path)
    command.upgrade(cfg, AFTER)
    _check_after(path)
    command.downgrade(cfg, BEFORE)
    assert not BATCH & _columns(path, "shipping_batches")
    assert "actual_unit_price_krw" not in _columns(path, "order_items")
    assert not _columns(path, "batch_allocations")
    command.upgrade(cfg, AFTER)
    _check_after(path)
