"""weight and overweight surcharge

實際重量與超重補款（docs/10-weight-surcharge-plan.md 第 5 節）：

- product_variants：重量確認時間與確認的人；超重補款條件（門檻空白＝不是特殊商品）。
- quote_items、admin_quote_items：超重補款條件的快照，訂單以鎖價報價的為準。
- order_items：實際重量、秤重時間與秤重的人。
- order_charges（新）：額外費用（超重補款），原成交價不改。
- payment_records：charge_id（補款入帳對應的 order_charges）。

order_status_history.kind 與 payment_records.kind 是字串欄位（沒有 CHECK），新增的
weight、charge、surcharge 不用改資料表。新欄位都可空，舊資料不用轉換。

Revision ID: 4f62f15ba11a
Revises: 6a1c4e8f9b32
Create Date: 2026-12-07 16:28:51.392601

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.models.system2 import UtcDateTime

# revision identifiers, used by Alembic.
revision: str = "4f62f15ba11a"
down_revision: str | Sequence[str] | None = "6a1c4e8f9b32"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TERMS_TABLES = ("product_variants", "quote_items", "admin_quote_items")


def _currency() -> sa.Enum:
    return sa.Enum("KRW", "TWD", name="freightcurrency", native_enum=False, length=3)


def upgrade() -> None:
    op.create_table(
        "order_charges",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.Integer(), nullable=False),
        sa.Column("order_item_id", sa.Integer(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum("overweight", name="chargekind", native_enum=False, length=15),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "proposed",
                "confirmed",
                "waived",
                "cancelled",
                name="chargestatus",
                native_enum=False,
                length=10,
            ),
            nullable=False,
        ),
        sa.Column("amount_twd", sa.Integer(), nullable=False),
        sa.Column("basis", sa.JSON(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.Integer(), nullable=False),
        sa.Column("created_at", UtcDateTime(), nullable=False),
        sa.Column("decided_by", sa.Integer(), nullable=True),
        sa.Column("decided_at", UtcDateTime(), nullable=True),
        sa.CheckConstraint("amount_twd >= 0", name="ck_order_charge_amount"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["decided_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["order_item_id"], ["order_items.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_order_charges_order_id", "order_charges", ["order_id"])

    for table in TERMS_TABLES:
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.add_column(sa.Column("surcharge_threshold_g", sa.Integer(), nullable=True))
            batch_op.add_column(sa.Column("surcharge_currency", _currency(), nullable=True))
            batch_op.add_column(
                sa.Column("surcharge_rate", sa.Numeric(precision=10, scale=2), nullable=True)
            )
            batch_op.add_column(
                sa.Column(
                    "surcharge_note", sa.String(length=200), nullable=False, server_default=""
                )
            )

    with op.batch_alter_table("product_variants", schema=None) as batch_op:
        batch_op.add_column(sa.Column("weight_confirmed_at", UtcDateTime(), nullable=True))
        batch_op.add_column(sa.Column("weight_confirmed_by", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_product_variants_weight_confirmed_by_users",
            "users",
            ["weight_confirmed_by"],
            ["id"],
        )

    with op.batch_alter_table("order_items", schema=None) as batch_op:
        batch_op.add_column(sa.Column("actual_weight_g", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("weighed_at", UtcDateTime(), nullable=True))
        batch_op.add_column(sa.Column("weighed_by", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_order_items_weighed_by_users", "users", ["weighed_by"], ["id"]
        )

    with op.batch_alter_table("payment_records", schema=None) as batch_op:
        batch_op.add_column(sa.Column("charge_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_payment_records_charge_id_order_charges", "order_charges", ["charge_id"], ["id"]
        )


def downgrade() -> None:
    # 補款入帳的紀錄會被刪掉（舊版沒有補款）；尾款與訂金紀錄保留
    op.execute("DELETE FROM payment_records WHERE kind = 'surcharge'")
    op.execute("DELETE FROM order_status_history WHERE kind IN ('weight', 'charge')")

    with op.batch_alter_table("payment_records", schema=None) as batch_op:
        batch_op.drop_constraint("fk_payment_records_charge_id_order_charges", type_="foreignkey")
        batch_op.drop_column("charge_id")

    with op.batch_alter_table("order_items", schema=None) as batch_op:
        batch_op.drop_constraint("fk_order_items_weighed_by_users", type_="foreignkey")
        batch_op.drop_column("weighed_by")
        batch_op.drop_column("weighed_at")
        batch_op.drop_column("actual_weight_g")

    with op.batch_alter_table("product_variants", schema=None) as batch_op:
        batch_op.drop_constraint(
            "fk_product_variants_weight_confirmed_by_users", type_="foreignkey"
        )
        batch_op.drop_column("weight_confirmed_by")
        batch_op.drop_column("weight_confirmed_at")

    for table in TERMS_TABLES:
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_column("surcharge_note")
            batch_op.drop_column("surcharge_rate")
            batch_op.drop_column("surcharge_currency")
            batch_op.drop_column("surcharge_threshold_g")

    op.drop_index("ix_order_charges_order_id", table_name="order_charges")
    op.drop_table("order_charges")
