"""migration 6a1c4e8f9b32：舊訂單狀態轉成訂單／付款／物流三種狀態，downgrade 可以還原。

對照表見 docs/09-assisted-order-status-plan.md 第 4 節。
"""

import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

BACKEND_DIR = Path(__file__).resolve().parents[2]
BEFORE = "3c9e5d1f7a20"
AFTER = "6a1c4e8f9b32"

# (id, 舊 status, 舊 payment_status, 有待核對的匯款證明)
OLD_ORDERS = [
    (1, "draft", "unpaid", False),
    (2, "pending_review", "unpaid", False),
    (3, "accepted", "unpaid", False),
    (4, "accepted", "unpaid", True),
    (5, "ordered", "deposit_paid", False),
    (6, "kr_received", "deposit_paid", False),
    (7, "shipped_tw", "deposit_paid", False),
    (8, "arrived", "deposit_paid", False),
    (9, "arrived", "paid", False),
    (10, "cancelled", "unpaid", False),
    (11, "rejected", "unpaid", False),
]

# id → (status, payment_status, logistics_status)
EXPECTED = {
    1: ("draft", "unpaid", "not_purchased"),
    2: ("pending_review", "unpaid", "not_purchased"),
    3: ("confirmed", "unpaid", "not_purchased"),
    4: ("confirmed", "deposit_pending", "not_purchased"),
    5: ("processing", "deposit_paid", "purchased"),
    6: ("processing", "deposit_paid", "kr_received"),
    7: ("processing", "deposit_paid", "shipped_tw"),
    8: ("processing", "deposit_paid", "arrived_tw"),
    9: ("completed", "paid", "picked_up"),
    10: ("cancelled", "unpaid", "not_purchased"),
    11: ("rejected", "unpaid", "not_purchased"),
}


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "status_split.db"


def _config(path: Path) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path.as_posix()}")
    return cfg


NOW = "2026-12-01 00:00:00.000000"


def _insert(conn: sqlite3.Connection, table: str, **values: object) -> None:
    """必填欄位沒給就填個合法的假值；這個測試只看訂單狀態。"""
    for _, name, col_type, notnull, default, pk in conn.execute(f"PRAGMA table_info({table})"):
        if name in values or not notnull or default is not None or pk:
            continue
        kind = col_type.upper()
        if "INT" in kind or "NUMERIC" in kind:
            values[name] = 1
        elif "DATETIME" in kind or "TIMESTAMP" in kind:
            values[name] = NOW
        else:
            values[name] = "x"
    columns = ", ".join(values)
    marks = ", ".join("?" for _ in values)
    conn.execute(f"INSERT INTO {table} ({columns}) VALUES ({marks})", tuple(values.values()))


def _insert_old_orders(path: Path) -> None:
    now = NOW
    with sqlite3.connect(path) as conn:
        # 外鍵在遷移後會檢查，所以先建好顧客、除數與報價
        _insert(conn, "users", id=1, username="an", role="customer")
        _insert(conn, "fx_divisors", id=1, value=38.7, confirmed_by=1)
        _insert(conn, "quotes", id=1, user_id=1, divisor_id=1, status="locked")
        _insert(conn, "products", id=1)
        _insert(conn, "product_variants", id=1, product_id=1)
        _insert(conn, "admin_quotes", id=1, created_by=1, status="confirmed")
        _insert(conn, "admin_quote_items", id=1, quote_id=1, shipping_class="beauty")
        for order_id, status, paid, pending_proof in OLD_ORDERS:
            conn.execute(
                "INSERT INTO orders (id, user_id, quote_id, status, payment_status, price_twd, "
                "deposit_twd, tw_shipping_twd, quote_snapshot, created_at, updated_at) "
                "VALUES (?, 1, 1, ?, ?, 990, 495, 38, '{}', ?, ?)",
                (order_id, status, paid, now, now),
            )
            conn.execute(
                "INSERT INTO order_status_history (order_id, from_status, to_status, "
                "changed_by, changed_at, note) VALUES (?, NULL, ?, 1, ?, '')",
                (order_id, status, now),
            )
            _insert(conn, "order_items", order_id=order_id, variant_id=1, qty=1)
            if pending_proof:
                conn.execute(
                    "INSERT INTO payment_proofs (order_id, user_id, file_path, amount_twd, "
                    "account_last5, status, created_at) "
                    "VALUES (?, 1, 'x.png', 495, '12345', 'pending', ?)",
                    (order_id, now),
                )


def _orders(path: Path, columns: str) -> dict[int, tuple]:
    with sqlite3.connect(path) as conn:
        rows = conn.execute(f"SELECT id, {columns} FROM orders ORDER BY id").fetchall()
    return {row[0]: tuple(row[1:]) for row in rows}


def test_old_statuses_are_converted_and_restored(db_path):
    cfg = _config(db_path)
    command.upgrade(cfg, BEFORE)
    _insert_old_orders(db_path)

    command.upgrade(cfg, AFTER)
    assert _orders(db_path, "status, payment_status, logistics_status") == EXPECTED
    # SQLite 重建資料表時不能連帶刪掉子資料表（ON DELETE CASCADE）
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT count(*) FROM order_items").fetchone() == (len(OLD_ORDERS),)
        assert conn.execute("SELECT count(*) FROM admin_quote_items").fetchone() == (1,)
    assert _orders(db_path, "source")[1] == ("website",)
    assert _orders(db_path, "completed_at IS NOT NULL")[9] == (1,)
    with sqlite3.connect(db_path) as conn:
        kinds = {k for (k,) in conn.execute("SELECT kind FROM order_status_history")}
        # 舊的狀態紀錄不改寫，只補上 kind
        history = conn.execute(
            "SELECT to_status FROM order_status_history WHERE order_id = 9"
        ).fetchone()
    assert kinds == {"order"}
    assert history == ("arrived",)

    command.downgrade(cfg, BEFORE)
    restored = _orders(db_path, "status, payment_status")
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT count(*) FROM order_items").fetchone() == (len(OLD_ORDERS),)
        assert conn.execute("SELECT count(*) FROM admin_quote_items").fetchone() == (1,)
    assert restored == {order_id: (status, paid) for order_id, status, paid, _ in OLD_ORDERS}
