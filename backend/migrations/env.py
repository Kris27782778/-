"""Alembic 環境設定：只管理 System 2 的資料庫，System 1 的資料庫不受影響。"""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import Connection

import app.models.system2  # noqa: F401 讓所有資料表註冊到 metadata
from app.core.config import get_settings
from app.db_system2 import System2Base, make_engine

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = System2Base.metadata


def _database_url() -> str:
    # 測試可以用 config.set_main_option("sqlalchemy.url", ...) 指定別的資料庫
    return config.get_main_option("sqlalchemy.url") or get_settings().system2_database_url


def _configure(**kwargs: object) -> None:
    context.configure(
        target_metadata=target_metadata,
        # SQLite 不支援大部分 ALTER TABLE，用 batch 模式重建資料表；PostgreSQL 也能用
        render_as_batch=True,
        compare_type=True,
        **kwargs,
    )


def run_migrations_offline() -> None:
    _configure(url=_database_url(), literal_binds=True, dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()


def _run(connection: Connection) -> None:
    # SQLite 的 batch 模式會重建資料表（建新表 → 複製 → 刪舊表）。外鍵開著時刪舊表會觸發
    # ON DELETE CASCADE，把子資料表（例如 order_items、admin_quote_items）一起刪掉，
    # 所以遷移期間關掉外鍵，結束後用 foreign_key_check 確認沒有壞掉的參照，再打開。
    sqlite = connection.dialect.name == "sqlite"
    if sqlite:
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        connection.commit()
    _configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()
    if sqlite:
        broken = connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        connection.commit()
        if broken:
            raise RuntimeError(f"遷移後有 {len(broken)} 筆外鍵參照不存在：{broken[:5]}")


def run_migrations_online() -> None:
    engine = make_engine(_database_url())
    with engine.connect() as connection:
        _run(connection)
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
