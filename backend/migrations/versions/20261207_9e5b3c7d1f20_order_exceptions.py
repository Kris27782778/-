"""order exceptions: refunds, partial shortage, unclaimed

例外處理（docs/11-stock-batch-exception-plan.md 第 3 節）：

- orders.refund_due_twd：待退給顧客的金額，由程式計算。
- payment_records.account_last5：退款的收款帳號末五碼（模擬資料）。
- order_adjustments（新）：部分缺貨的訂單修改，顧客自己決定接受或整筆取消。

payment_records.kind 新增 refund、order_status_history.kind 新增 adjustment、
orders.logistics_status 新增 returned_unclaimed，都是字串欄位（沒有 CHECK），不用改資料表。

Revision ID: 9e5b3c7d1f20
Revises: 7c2d9e41a8b5
Create Date: 2026-12-07 23:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.models.system2 import UtcDateTime

# revision identifiers, used by Alembic.
revision: str = "9e5b3c7d1f20"
down_revision: str | Sequence[str] | None = "7c2d9e41a8b5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "order_adjustments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "proposed",
                "accepted",
                "declined",
                "withdrawn",
                name="adjustmentstatus",
                native_enum=False,
                length=10,
            ),
            nullable=False,
        ),
        sa.Column("removals", sa.JSON(), nullable=False),
        sa.Column("before", sa.JSON(), nullable=False),
        sa.Column("after", sa.JSON(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=False),
        sa.Column("created_at", UtcDateTime(), nullable=False),
        sa.Column("decided_by", sa.Integer(), nullable=True),
        sa.Column("decided_at", UtcDateTime(), nullable=True),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["decided_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_order_adjustments_order_id", "order_adjustments", ["order_id"])

    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("refund_due_twd", sa.Integer(), nullable=False, server_default="0")
        )
    with op.batch_alter_table("payment_records", schema=None) as batch_op:
        batch_op.add_column(sa.Column("account_last5", sa.String(length=5), nullable=True))


def downgrade() -> None:
    # 舊版沒有退款與未取貨：退款紀錄與修改紀錄刪掉，未取貨的物流改回「已到取貨門市」
    op.execute("DELETE FROM payment_records WHERE kind = 'refund'")
    op.execute("DELETE FROM order_status_history WHERE kind = 'adjustment'")
    op.execute(
        "UPDATE orders SET logistics_status = 'at_store' "
        "WHERE logistics_status = 'returned_unclaimed'"
    )
    with op.batch_alter_table("payment_records", schema=None) as batch_op:
        batch_op.drop_column("account_last5")
    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.drop_column("refund_due_twd")
    op.drop_index("ix_order_adjustments_order_id", table_name="order_adjustments")
    op.drop_table("order_adjustments")
