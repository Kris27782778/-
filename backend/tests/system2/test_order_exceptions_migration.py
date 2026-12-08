"""migration 9e5b3c7d1f20：訂單例外處理（待退款、退款帳號、部分缺貨）；可以還原。"""

import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config

BACKEND_DIR = Path(__file__).resolve().parents[2]
BEFORE = "7c2d9e41a8b5"
AFTER = "9e5b3c7d1f20"


def _config(path: Path) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path.as_posix()}")
    return cfg


def _columns(path: Path, table: str) -> set[str]:
    with sqlite3.connect(path) as conn:
        return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _check_after(path: Path) -> None:
    assert "refund_due_twd" in _columns(path, "orders")
    assert "account_last5" in _columns(path, "payment_records")
    assert {"order_id", "status", "removals", "before", "after", "reason"} <= _columns(
        path, "order_adjustments"
    )


def test_upgrade_downgrade_upgrade(tmp_path):
    path = tmp_path / "exceptions.db"
    cfg = _config(path)

    command.upgrade(cfg, AFTER)
    _check_after(path)

    command.downgrade(cfg, BEFORE)
    assert "refund_due_twd" not in _columns(path, "orders")
    assert "account_last5" not in _columns(path, "payment_records")
    assert not _columns(path, "order_adjustments")

    command.upgrade(cfg, AFTER)
    _check_after(path)
