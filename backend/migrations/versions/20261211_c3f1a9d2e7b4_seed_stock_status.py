"""seed stock status: demo products in stock, two out of stock

資料遷移（2026-12-11）：組員已經建好的資料庫不會重新填模擬資料，所以用遷移把模擬資料的
9 個商品同步成和 app/seed_system2.py 一樣的庫存狀態：

- 「未確認」的規格改成「有貨」；管理者自己改過（有貨或缺貨）的不動。
- CARGOBROS 大學T L(기모)、DIMITRI BLACK 羽絨外套 세이지 그린 / 1 (M) 一律改成「缺貨」，
  示範缺貨不能加入購物車、不能下單。
- 只動模擬資料的商品（依來源網址比對），管理者自己新增的商品不動。
- 確認者是管理者帳號 admin，確認時間是執行遷移的時間。資料庫是空的（還沒填模擬資料）就什麼都不做。

Revision ID: c3f1a9d2e7b4
Revises: b4e8a2c61d37
Create Date: 2026-12-11 16:00:00

"""

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c3f1a9d2e7b4"
down_revision: str | Sequence[str] | None = "b4e8a2c61d37"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OY = "https://www.oliveyoung.co.kr/store/goods/getGoodsDetail.do?goodsNo="
SEED_SOURCE_URLS = [
    "https://www.musinsa.com/products/5961411",
    "https://www.musinsa.com/products/7555538",
    f"{_OY}A000000241210",
    f"{_OY}A000000225644",
    f"{_OY}A000001005333",
    f"{_OY}A000001004727",
    f"{_OY}A000001003175",
    "https://www.musinsa.com/products/7725992",
    "https://www.musinsa.com/products/7108774",
]
# （來源網址, 規格）
OUT_OF_STOCK = [
    ("https://www.musinsa.com/products/7725992", "L(기모)"),
    ("https://www.musinsa.com/products/7108774", "세이지 그린 / 1 (M)"),
]


def upgrade() -> None:
    conn = op.get_bind()
    seller_id = conn.execute(sa.text("SELECT id FROM users WHERE username = 'admin'")).scalar()
    if seller_id is None:
        return
    # 和 UtcDateTime 存的格式一樣（UTC、不帶時區）
    now = datetime.now(UTC).replace(tzinfo=None).isoformat(" ")
    params = {"now": now, "by": seller_id}
    conn.execute(
        sa.text(
            "UPDATE product_variants SET stock_status = 'in_stock', "
            "stock_checked_at = :now, stock_checked_by = :by "
            "WHERE stock_status = 'unknown' AND product_id IN "
            "(SELECT id FROM products WHERE source_url IN :urls)"
        ).bindparams(sa.bindparam("urls", expanding=True)),
        {**params, "urls": SEED_SOURCE_URLS},
    )
    for url, spec in OUT_OF_STOCK:
        conn.execute(
            sa.text(
                "UPDATE product_variants SET stock_status = 'out_of_stock', "
                "stock_checked_at = :now, stock_checked_by = :by "
                "WHERE spec = :spec AND product_id IN "
                "(SELECT id FROM products WHERE source_url = :url)"
            ),
            {**params, "url": url, "spec": spec},
        )


def downgrade() -> None:
    # 資料遷移：改回之前的狀態沒有意義（不知道原本是什麼），不做任何事
    pass
