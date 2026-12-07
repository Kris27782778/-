"""migration 7c2d9e41a8b5：商品規格的庫存狀態；downgrade 可以還原，舊資料是「未確認」。"""

import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config

BACKEND_DIR = Path(__file__).resolve().parents[2]
BEFORE = "4f62f15ba11a"
AFTER = "7c2d9e41a8b5"
STOCK = {"stock_status", "stock_checked_at", "stock_checked_by"}


def _config(path: Path) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path.as_posix()}")
    return cfg


def _columns(path: Path, table: str) -> set[str]:
    with sqlite3.connect(path) as conn:
        return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def test_upgrade_downgrade_upgrade(tmp_path):
    path = tmp_path / "stock.db"
    cfg = _config(path)

    command.upgrade(cfg, AFTER)
    assert STOCK <= _columns(path, "product_variants")
    with sqlite3.connect(path) as conn:
        # 舊規格沒有填，server_default 讓它們都是「未確認」
        default = next(
            row[4]
            for row in conn.execute("PRAGMA table_info(product_variants)")
            if row[1] == "stock_status"
        )
    assert default == "'unknown'"

    command.downgrade(cfg, BEFORE)
    assert not STOCK & _columns(path, "product_variants")
    command.upgrade(cfg, AFTER)
    assert STOCK <= _columns(path, "product_variants")
