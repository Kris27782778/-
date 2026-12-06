"""assisted order and status split

訂單、付款、物流三種狀態分開，並為代客建單（確認連結）加欄位
（docs/09-assisted-order-status-plan.md 第 3、4 節）：

- orders：logistics_status、source、admin_quote_id、customer_confirmed_at、note、completed_at。
- order_status_history：kind（order／payment／logistics）；from/to 本來就是字串欄位，不用改。
- admin_quotes：確認連結（只存雜湊）。
- quotes：admin_quote_id；quote_items：運費幣別與費率，shipping_krw_per_kg 改成可空。

舊訂單的狀態在這裡轉換（第 4 節對照表），downgrade 轉回舊值。

Revision ID: 6a1c4e8f9b32
Revises: 3c9e5d1f7a20
Create Date: 2026-12-06 19:55:39.435186

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.models.system2 import UtcDateTime

# revision identifiers, used by Alembic.
revision: str = "6a1c4e8f9b32"
down_revision: str | Sequence[str] | None = "3c9e5d1f7a20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LOGISTICS = (
    "not_purchased",
    "purchased",
    "kr_received",
    "awaiting_consolidation",
    "shipped_tw",
    "arrived_tw",
    "packing",
    "shipped_711",
    "at_store",
    "picked_up",
)
SOURCES = ("website", "line", "other")


def _enum(values: Sequence[str], name: str, length: int) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=False, length=length)


def upgrade() -> None:
    with op.batch_alter_table("admin_quotes", schema=None) as batch_op:
        batch_op.add_column(sa.Column("link_token_hash", sa.String(length=64), nullable=True))
        batch_op.add_column(
            sa.Column("link_source", _enum(SOURCES, "ordersource", 10), nullable=True)
        )
        batch_op.add_column(sa.Column("link_note", sa.Text(), nullable=False, server_default=""))
        batch_op.add_column(sa.Column("link_created_by", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("link_created_at", UtcDateTime(), nullable=True))
        batch_op.create_index("ix_admin_quotes_link_token_hash", ["link_token_hash"], unique=True)
        batch_op.create_foreign_key(
            "fk_admin_quotes_link_created_by_users", "users", ["link_created_by"], ["id"]
        )

    with op.batch_alter_table("order_status_history", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "kind",
                _enum(("order", "payment", "logistics"), "historykind", 10),
                nullable=False,
                server_default="order",
            )
        )

    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "logistics_status",
                _enum(LOGISTICS, "logisticsstatus", 25),
                nullable=False,
                server_default="not_purchased",
            )
        )
        batch_op.add_column(
            sa.Column(
                "source",
                _enum(SOURCES, "ordersource", 10),
                nullable=False,
                server_default="website",
            )
        )
        batch_op.add_column(sa.Column("admin_quote_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("customer_confirmed_at", UtcDateTime(), nullable=True))
        batch_op.add_column(sa.Column("note", sa.Text(), nullable=False, server_default=""))
        batch_op.add_column(sa.Column("completed_at", UtcDateTime(), nullable=True))
        batch_op.create_foreign_key(
            "fk_orders_admin_quote_id_admin_quotes", "admin_quotes", ["admin_quote_id"], ["id"]
        )

    with op.batch_alter_table("quote_items", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "freight_currency",
                sa.Enum("KRW", "TWD", name="freightcurrency", native_enum=False, length=3),
                nullable=True,
            )
        )
        batch_op.add_column(
            sa.Column("freight_rate", sa.Numeric(precision=10, scale=2), nullable=True)
        )
        batch_op.alter_column(
            "shipping_krw_per_kg",
            existing_type=sa.INTEGER(),
            nullable=True,
            existing_server_default=sa.text("'7180'"),
        )

    with op.batch_alter_table("quotes", schema=None) as batch_op:
        batch_op.add_column(sa.Column("admin_quote_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_quotes_admin_quote_id_admin_quotes", "admin_quotes", ["admin_quote_id"], ["id"]
        )

    _convert_up()


def _convert_up() -> None:
    """舊狀態 → 新的訂單／付款／物流狀態（docs/09 第 4 節）。順序重要：先處理 arrived 再改其他。"""
    ex = op.execute
    # 已到貨且尾款登記過：代表已取貨付款，訂單完成
    ex(
        "UPDATE orders SET status = 'completed', logistics_status = 'picked_up', "
        "completed_at = updated_at WHERE status = 'arrived' AND payment_status = 'paid'"
    )
    ex(
        "UPDATE orders SET status = 'processing', logistics_status = 'arrived_tw' "
        "WHERE status = 'arrived'"
    )
    ex(
        "UPDATE orders SET status = 'processing', logistics_status = 'purchased' "
        "WHERE status = 'ordered'"
    )
    ex(
        "UPDATE orders SET logistics_status = status, status = 'processing' "
        "WHERE status IN ('kr_received', 'awaiting_consolidation', 'shipped_tw')"
    )
    ex("UPDATE orders SET status = 'confirmed' WHERE status = 'accepted'")
    # 有待核對的匯款證明：付款狀態改成訂金待核對
    ex(
        "UPDATE orders SET payment_status = 'deposit_pending' "
        "WHERE payment_status = 'unpaid' AND id IN "
        "(SELECT order_id FROM payment_proofs WHERE status = 'pending')"
    )


def downgrade() -> None:
    _convert_down()

    with op.batch_alter_table("quotes", schema=None) as batch_op:
        batch_op.drop_constraint("fk_quotes_admin_quote_id_admin_quotes", type_="foreignkey")
        batch_op.drop_column("admin_quote_id")

    op.execute("UPDATE quote_items SET shipping_krw_per_kg = 0 WHERE shipping_krw_per_kg IS NULL")
    with op.batch_alter_table("quote_items", schema=None) as batch_op:
        batch_op.alter_column(
            "shipping_krw_per_kg",
            existing_type=sa.INTEGER(),
            nullable=False,
            existing_server_default=sa.text("'7180'"),
        )
        batch_op.drop_column("freight_rate")
        batch_op.drop_column("freight_currency")

    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.drop_constraint("fk_orders_admin_quote_id_admin_quotes", type_="foreignkey")
        batch_op.drop_column("completed_at")
        batch_op.drop_column("note")
        batch_op.drop_column("customer_confirmed_at")
        batch_op.drop_column("admin_quote_id")
        batch_op.drop_column("source")
        batch_op.drop_column("logistics_status")

    with op.batch_alter_table("order_status_history", schema=None) as batch_op:
        batch_op.drop_column("kind")

    with op.batch_alter_table("admin_quotes", schema=None) as batch_op:
        batch_op.drop_constraint("fk_admin_quotes_link_created_by_users", type_="foreignkey")
        batch_op.drop_index("ix_admin_quotes_link_token_hash")
        batch_op.drop_column("link_created_at")
        batch_op.drop_column("link_created_by")
        batch_op.drop_column("link_note")
        batch_op.drop_column("link_source")
        batch_op.drop_column("link_token_hash")


def _convert_down() -> None:
    """新狀態 → 舊狀態。付款、物流的紀錄在舊版沒有對應，刪掉；訂單狀態紀錄保留。"""
    ex = op.execute
    ex("UPDATE orders SET status = 'arrived' WHERE status = 'completed'")
    ex(
        "UPDATE orders SET status = 'arrived' WHERE status = 'processing' AND logistics_status IN "
        "('arrived_tw', 'packing', 'shipped_711', 'at_store', 'picked_up')"
    )
    ex(
        "UPDATE orders SET status = 'ordered' WHERE status = 'processing' "
        "AND logistics_status IN ('not_purchased', 'purchased')"
    )
    ex(
        "UPDATE orders SET status = logistics_status WHERE status = 'processing' "
        "AND logistics_status IN ('kr_received', 'awaiting_consolidation', 'shipped_tw')"
    )
    ex("UPDATE orders SET status = 'accepted' WHERE status = 'confirmed'")
    ex("UPDATE orders SET payment_status = 'unpaid' WHERE payment_status = 'deposit_pending'")
    ex(
        "UPDATE orders SET payment_status = 'deposit_paid' "
        "WHERE payment_status IN ('balance_pending', 'refund_pending', 'refunded')"
    )
    ex("DELETE FROM order_status_history WHERE kind <> 'order'")
    # 新狀態寫進舊版訂單狀態紀錄的值，對應回舊值
    for new, old in (
        ("confirmed", "accepted"),
        ("processing", "ordered"),
        ("completed", "arrived"),
    ):
        for col in ("from_status", "to_status"):
            ex(f"UPDATE order_status_history SET {col} = '{old}' WHERE {col} = '{new}'")
