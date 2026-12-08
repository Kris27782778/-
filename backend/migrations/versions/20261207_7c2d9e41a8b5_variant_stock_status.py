"""variant stock status

商品規格的庫存狀態（docs/11-stock-batch-exception-plan.md 第 2 節）：
管理者最後一次確認的狀態與確認時間、確認的人。舊資料一律是「未確認」，行為不變。

Revision ID: 7c2d9e41a8b5
Revises: 4f62f15ba11a
Create Date: 2026-12-07 22:10:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.models.system2 import UtcDateTime

# revision identifiers, used by Alembic.
revision: str = "7c2d9e41a8b5"
down_revision: str | Sequence[str] | None = "4f62f15ba11a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("product_variants", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "stock_status",
                sa.Enum(
                    "unknown",
                    "in_stock",
                    "out_of_stock",
                    name="stockstatus",
                    native_enum=False,
                    length=15,
                ),
                nullable=False,
                server_default="unknown",
            )
        )
        batch_op.add_column(sa.Column("stock_checked_at", UtcDateTime(), nullable=True))
        batch_op.add_column(sa.Column("stock_checked_by", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_product_variants_stock_checked_by_users", "users", ["stock_checked_by"], ["id"]
        )


def downgrade() -> None:
    with op.batch_alter_table("product_variants", schema=None) as batch_op:
        batch_op.drop_constraint("fk_product_variants_stock_checked_by_users", type_="foreignkey")
        batch_op.drop_column("stock_checked_by")
        batch_op.drop_column("stock_checked_at")
        batch_op.drop_column("stock_status")
