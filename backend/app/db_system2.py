"""System 2 的資料庫連線。

透過 SYSTEM2_DATABASE_URL 切換資料庫：Demo 為了可攜性用 SQLite，正式環境換 PostgreSQL
（`postgresql+psycopg://...`）不用改程式。與 System 1 的資料庫（app/db.py）完全分開。
"""

from collections.abc import Iterator
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings


class System2Base(DeclarativeBase):
    pass


def make_engine(url: str) -> Engine:
    is_sqlite = url.startswith("sqlite")
    engine = create_engine(
        url,
        connect_args={"check_same_thread": False} if is_sqlite else {},
        pool_pre_ping=not is_sqlite,
    )
    if is_sqlite:

        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_conn: Any, _record: Any) -> None:
            cursor = dbapi_conn.cursor()
            # WAL：多個 MCP Server 行程可以同時讀，寫入時不會擋住讀取
            cursor.execute("PRAGMA journal_mode=WAL")
            # 多個行程同時寫入時等待，而不是立刻失敗
            cursor.execute("PRAGMA busy_timeout=5000")
            # SQLite 預設不檢查外鍵，PostgreSQL 會檢查；打開讓兩者行為一致
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


engine = make_engine(get_settings().system2_database_url)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
