"""product image and listing

新增：商品圖片（官網圖片網址或管理者上傳的檔案）、是否開放代購（上架／下架）。

既有商品預設為上架，沒有圖片時前端顯示佔位圖。

Revision ID: 5b7e2a9c4d10
Revises: c7f151f2d3c2
Create Date: 2026-12-06 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "5b7e2a9c4d10"
down_revision: str | Sequence[str] | None = "c7f151f2d3c2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema.

    只新增欄位，用 op.add_column（SQLite 不必重建資料表；重建會因為外鍵被擋）。
    """
    op.add_column("products", sa.Column("image_url", sa.String(length=500), nullable=True))
    op.add_column("products", sa.Column("image_path", sa.String(length=200), nullable=True))
    op.add_column(
        "products", sa.Column("listed", sa.Boolean(), nullable=False, server_default=sa.true())
    )
    op.add_column(
        "products", sa.Column("listed_changed_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    """Downgrade schema.

    直接用 ALTER TABLE DROP COLUMN（SQLite 3.35 起支援，PostgreSQL 也通用），不重建資料表。
    """
    for column in ("listed_changed_at", "listed", "image_path", "image_url"):
        op.execute(f"ALTER TABLE products DROP COLUMN {column}")
