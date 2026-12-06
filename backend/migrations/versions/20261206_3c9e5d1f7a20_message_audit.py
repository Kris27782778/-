"""message audit

messages 加 audit 欄位（JSON，可為空）：存每則 AI 回覆的稽核結果，
重新讀取對話紀錄時才能顯示「已通過稽核」。舊資料與使用者訊息為空值。

Revision ID: 3c9e5d1f7a20
Revises: 8d3f1a6b2e47
Create Date: 2026-12-06 14:20:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "3c9e5d1f7a20"
down_revision: str | Sequence[str] | None = "8d3f1a6b2e47"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("messages", sa.Column("audit", sa.JSON(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("messages") as batch_op:
        batch_op.drop_column("audit")
