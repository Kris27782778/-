"""shipping batches: ship, settle, allocate actual freight

集運批次與實際成本（docs/11-stock-batch-exception-plan.md 第 4 節）：

- shipping_batches：新增備註、預期帳單、帳單差異原因、結算紀錄、建立／結算者、寄出時間。
- batch_allocations（新）：結算時分攤到每個品項的實際運費（韓幣與鎖價除數換算的台幣）。
- order_items.actual_unit_price_krw：改成「已採購」時填的實際韓幣單價，沒填就當成和報價一樣。

Revision ID: b4e8a2c61d37
Revises: 9e5b3c7d1f20
Create Date: 2026-12-08 00:30:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.models.system2 import UtcDateTime

# revision identifiers, used by Alembic.
revision: str = "b4e8a2c61d37"
down_revision: str | Sequence[str] | None = "9e5b3c7d1f20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("shipping_batches", schema=None) as batch_op:
        batch_op.add_column(sa.Column("note", sa.Text(), nullable=False, server_default=""))
        batch_op.add_column(sa.Column("expected_cost_krw", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("bill_reason", sa.Text(), nullable=False, server_default=""))
        batch_op.add_column(
            sa.Column("settlements", sa.JSON(), nullable=False, server_default="[]")
        )
        batch_op.add_column(sa.Column("created_by", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("shipped_at", UtcDateTime(), nullable=True))
        batch_op.add_column(sa.Column("settled_by", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_shipping_batches_created_by_users", "users", ["created_by"], ["id"]
        )
        batch_op.create_foreign_key(
            "fk_shipping_batches_settled_by_users", "users", ["settled_by"], ["id"]
        )

    op.create_table(
        "batch_allocations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("batch_id", sa.Integer(), nullable=False),
        sa.Column("order_item_id", sa.Integer(), nullable=False),
        sa.Column("weight_g", sa.Integer(), nullable=False),
        sa.Column("cost_krw", sa.Integer(), nullable=False),
        sa.Column("divisor", sa.Numeric(8, 3), nullable=False),
        sa.Column("cost_twd", sa.Numeric(12, 2), nullable=False),
        sa.ForeignKeyConstraint(["batch_id"], ["shipping_batches.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["order_item_id"], ["order_items.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_batch_allocations_batch_id", "batch_allocations", ["batch_id"])

    with op.batch_alter_table("order_items", schema=None) as batch_op:
        batch_op.add_column(sa.Column("actual_unit_price_krw", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("order_items", schema=None) as batch_op:
        batch_op.drop_column("actual_unit_price_krw")
    op.drop_index("ix_batch_allocations_batch_id", table_name="batch_allocations")
    op.drop_table("batch_allocations")
    with op.batch_alter_table("shipping_batches", schema=None) as batch_op:
        batch_op.drop_constraint("fk_shipping_batches_settled_by_users", type_="foreignkey")
        batch_op.drop_constraint("fk_shipping_batches_created_by_users", type_="foreignkey")
        batch_op.drop_column("settled_by")
        batch_op.drop_column("shipped_at")
        batch_op.drop_column("created_by")
        batch_op.drop_column("settlements")
        batch_op.drop_column("bill_reason")
        batch_op.drop_column("expected_cost_krw")
        batch_op.drop_column("note")
