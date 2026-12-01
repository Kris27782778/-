"""System 2 的資料庫建立與模擬資料。執行：python -m app.seed_system2

後端以 AGENT_MODE=system2 啟動時會自動呼叫 init_db()：
1. 用 Alembic 把資料表更新到最新版本（組員 pull 後不用手動 alembic upgrade）。
2. 資料庫是空的才填入模擬資料；已經有資料就不動，不會蓋掉 Demo 中途的操作。
   要重建請刪掉 backend/data/system2.db 再啟動，或執行 `python -m app.seed_system2 --reset`。

資料來源：
- 商品沿用 System 1 的真實商品與來源網址（app/seed.py，憲法第三條第 6 款）。
- 備用重量表、國際運費、毛利率、訂金、賣貨便運費來自 docs/主發想人的概念.txt。
- 顧客、訂單、匯款證明、付款帳號全部是模擬資料（憲法第三條第 5 款）；電話只存雜湊。
- 訂單透過 services 建立，所以狀態歷程、報價、通知都和真的操作一樣。

Demo 帳號（測試用，不是真的密碼）：管理者 admin，顧客 customer1～customer3，
密碼都是 DEMO_PASSWORD。
"""

import argparse
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.passwords import hash_password, hash_phone
from app.db_system2 import SessionLocal, System2Base, make_engine
from app.models.system2 import (
    FxDivisor,
    PaymentSettings,
    PricingSettings,
    ShippingRate,
    User,
    WeightEstimate,
)
from app.schemas.system2.enums import OrderStatus, Role, ShippingClass
from app.seed import PRODUCTS as SYSTEM1_PRODUCTS
from app.services.system2 import (
    order_service,
    payment_service,
    product_request_service,
    product_service,
)
from app.services.system2.pricing_service import LineInput
from app.services.system2.product_service import VariantInput

BACKEND_DIR = Path(__file__).resolve().parents[1]
TAIPEI = timezone(timedelta(hours=8))

DEMO_PASSWORD = "cherrypick-demo"

SELLER = ("admin", "Cherry Pick.ver 管理者", None)
CUSTOMERS = [
    ("customer1", "王小安", "0912-345-678"),
    ("customer2", "陳大明", "0922-111-222"),
    ("customer3", "林美美", "0933-555-777"),
]

# 商業規則文件 v1.0
TARGET_MARGIN = Decimal("0.15")
HIGH_RISK_MARGIN = Decimal("0.18")
DEPOSIT_RATE = Decimal("0.5")
TW_SHIPPING_TWD = 38
PLATFORM_FEE_TWD = 0
SHIPPING_RATES = {
    ShippingClass.APPAREL: 6880,  # 服飾／鞋子／包包
    ShippingClass.BEAUTY: 7180,  # 美妝／雜貨
    ShippingClass.FOOD: 7180,  # 食品／保健品
}
# 範例除數（2026-10-24 Creatrip 38.69 → 38.7）。Demo 當天管理者要重新確認當日除數才能接單
SEED_DIVISOR = Decimal("38.7")

# 備用重量表（docs/主發想人的概念.txt 第三節，第一版估算，不是實測）
WEIGHT_ESTIMATES: dict[str, list[tuple[str, int]]] = {
    "美妝": [
        ("唇膏／唇釉", 40),
        ("氣墊粉餅", 130),
        ("粉底液", 160),
        ("防曬乳 50ml", 100),
        ("精華液 30–50ml", 160),
        ("化妝水 200–300ml", 350),
        ("乳霜 50ml", 160),
        ("面膜單片", 35),
        ("面膜 10 片裝", 400),
        ("洗髮精 500ml", 620),
        ("護髮產品 150–200ml", 250),
    ],
    "服飾": [
        ("短袖 T-shirt", 220),
        ("長袖上衣", 300),
        ("襯衫", 300),
        ("針織衫", 450),
        ("帽 T／衛衣", 650),
        ("薄外套", 600),
        ("厚外套", 1100),
        ("牛仔褲", 700),
        ("西裝褲", 450),
        ("短裙／短褲", 280),
        ("洋裝", 500),
        ("運動鞋含鞋盒", 1200),
        ("帆布鞋含鞋盒", 950),
        ("小型側背包", 400),
        ("後背包", 750),
    ],
}

# System 1 商品（依 app/seed.py 的順序）各自用備用重量表的哪個品項；None 表示重量不明
WEIGHT_ITEM_BY_PRODUCT: list[tuple[str, str] | None] = [
    ("服飾", "短袖 T-shirt"),  # MUCENT 無袖背心（220g）
    ("服飾", "薄外套"),  # MUCENT 短版麂皮外套（600g）
    ("美妝", "唇膏／唇釉"),  # rom&nd 唇釉（40g）
    ("美妝", "護髮產品 150–200ml"),  # Kérastase 免沖洗護髮（250g）
]
# 價格先保留「未確認」的規格（商品索引, 規格）：查詢時缺貨、組合包重量不明
UNVERIFIED = {(3, "[單品] Ciment 熱活髮乳 150ml"), (3, "[組合] Ciment 本品 + Genesis 洗髮精 80ml")}
SYSTEM1_CHECKED_AT = datetime(2026, 10, 24, 12, 0, tzinfo=TAIPEI)

FAKE_PROOF = "seed/fake-transfer-receipt.png"  # 假的截圖路徑，Demo 不放真實帳號


# ─────────────────────────── 資料表 ───────────────────────────


def upgrade_db(url: str | None = None) -> None:
    """用 Alembic 更新到最新版本。不讀 alembic.ini 的 logging 設定，避免蓋掉 uvicorn 的 log。"""
    cfg = Config()
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url or get_settings().system2_database_url)
    command.upgrade(cfg, "head")


def reset_db(url: str | None = None) -> None:
    """清空 System 2 的資料庫（只在明確要求重建時用）。"""
    engine = make_engine(url or get_settings().system2_database_url)
    with engine.begin() as conn:
        System2Base.metadata.drop_all(conn)
        conn.exec_driver_sql("DROP TABLE IF EXISTS alembic_version")
    engine.dispose()


# ─────────────────────────── 模擬資料 ───────────────────────────


def _base_data(db: Session) -> tuple[User, list[User]]:
    password = hash_password(DEMO_PASSWORD)
    username, name, _ = SELLER
    seller = User(name=name, username=username, password_hash=password, role=Role.SELLER)
    customers = [
        User(
            name=name,
            username=username,
            password_hash=password,
            role=Role.CUSTOMER,
            phone_hash=hash_phone(phone),
        )
        for username, name, phone in CUSTOMERS
    ]
    db.add_all([seller, *customers])
    db.flush()

    db.add(
        PricingSettings(
            target_margin=TARGET_MARGIN,
            high_risk_margin=HIGH_RISK_MARGIN,
            deposit_rate=DEPOSIT_RATE,
            tw_shipping_twd=TW_SHIPPING_TWD,
            platform_fee_twd=PLATFORM_FEE_TWD,
        )
    )
    db.add_all(ShippingRate(shipping_class=c, krw_per_kg=r) for c, r in SHIPPING_RATES.items())
    db.add(
        PaymentSettings(
            deposit_instructions="接單後請匯商品成交價的 50% 作為訂金，"
            "匯款後在「我的訂單」上傳匯款截圖、金額與帳號末五碼。",
            bank_name="模擬銀行（Demo 用，非真實帳號）",
            account_name="Cherry Pick.ver 示範帳戶",
            account_number="000-00000-00000",
            balance_instructions="商品到台灣後以 7-ELEVEN 賣貨便寄出，"
            "取貨時貨到付款：商品尾款＋運費 NT$38。",
        )
    )
    db.add_all(
        WeightEstimate(category=category, item_type=item, weight_g=grams)
        for category, items in WEIGHT_ESTIMATES.items()
        for item, grams in items
    )
    db.add(
        FxDivisor(
            value=SEED_DIVISOR,
            source="Creatrip 機場換錢（模擬資料的範例值，請確認當日除數）",
            source_rate=Decimal("38.69"),
            confirmed_by=seller.id,
        )
    )
    db.commit()
    return seller, customers


def _products(db: Session, seller: User) -> list[list[int]]:
    """建立商品，回傳每個商品的規格 id（依原本順序）。"""
    estimates = {(e.category, e.item_type): e.id for e in db.scalars(select(WeightEstimate))}
    variant_ids: list[list[int]] = []
    for index, (name, brand, platform, category, url, note, variants) in enumerate(
        SYSTEM1_PRODUCTS
    ):
        weight_item = WEIGHT_ITEM_BY_PRODUCT[index]
        product = product_service.create_product(
            db,
            seller,
            name=name,
            brand=brand,
            platform=platform,
            category=category,
            shipping_class=ShippingClass.APPAREL if "服飾" in category else ShippingClass.BEAUTY,
            source_url=url,
            checked_at=SYSTEM1_CHECKED_AT,
            note=note,
            variants=[
                VariantInput(
                    spec=spec,
                    price_krw=price,
                    weight_estimate_id=estimates[weight_item] if weight_item and grams else None,
                    price_verified=(index, spec) not in UNVERIFIED,
                )
                for spec, price, grams in variants
            ],
        )
        variant_ids.append([v.id for v in product.variants])
    return variant_ids


def _orders(db: Session, seller: User, customers: list[User], v: list[list[int]]) -> None:
    """各種狀態的訂單，讓「我的訂單」、審核後台、越權測試（C11、C13）都有資料。"""
    an, ming, mei = customers

    def draft(customer: User, *items: tuple[int, int, int]) -> int:
        lines = [LineInput(v[p][s], qty) for p, s, qty in items]
        order = order_service.create_draft_order(db, customer, lines)
        order_service.confirm_order(db, customer, order.id)
        return order.id

    def accepted(customer: User, *items: tuple[int, int, int]) -> int:
        order_id = draft(customer, *items)
        order_service.accept_order(db, seller, order_id)
        return order_id

    def deposit_paid(customer: User, *items: tuple[int, int, int]) -> int:
        order_id = accepted(customer, *items)
        order = order_service.load_order(db, order_id)
        proof = payment_service.submit_proof(
            db,
            customer,
            order_id,
            amount_twd=order.deposit_twd,
            account_last5="12345",
            file_path=FAKE_PROOF,
        )
        payment_service.approve_proof(db, seller, proof.id)
        return order_id

    def advance(order_id: int, until: OrderStatus) -> None:
        for status in order_service.LOGISTICS_FLOW[1:]:
            order_service.update_status(db, seller, order_id, status)
            if status == until:
                return

    # 王小安：待審核（審核後台的第一筆）
    draft(an, (0, 0, 1))
    # 陳大明：已接單、訂金待核對；另一筆已在韓國收貨
    pending = accepted(ming, (2, 4, 2))
    order = order_service.load_order(db, pending)
    payment_service.submit_proof(
        db,
        ming,
        pending,
        amount_twd=order.deposit_twd,
        account_last5="67890",
        file_path=FAKE_PROOF,
    )
    advance(deposit_paid(ming, (0, 1, 1)), OrderStatus.KR_RECEIVED)
    # 林美美：已寄往台灣、已到貨待登記尾款、被退回待重新確認
    advance(deposit_paid(mei, (2, 0, 2)), OrderStatus.SHIPPED_TW)
    advance(deposit_paid(mei, (3, 1, 1)), OrderStatus.ARRIVED)
    rejected = draft(mei, (1, 0, 1))
    order_service.reject_order(db, seller, rejected, "外套 Black 目前缺貨，請確認是否等補貨或取消")

    # 王小安：一筆還沒處理的新商品詢價
    product_request_service.submit_request(
        db,
        an,
        query_text="Olive Young 的 Round Lab 樺樹防曬乳 50ml 多少錢？",
        url="https://www.oliveyoung.co.kr/store/main/main.do",
    )


def seed_if_empty(db: Session) -> bool:
    """資料庫沒有任何使用者才填入。回傳是否有填入。"""
    if db.scalar(select(func.count()).select_from(User)):
        return False
    seller, customers = _base_data(db)
    variant_ids = _products(db, seller)
    _orders(db, seller, customers, variant_ids)
    return True


def init_db() -> bool:
    """後端啟動時呼叫：更新資料表，空的資料庫填入模擬資料。"""
    upgrade_db()
    with SessionLocal() as db:
        return seed_if_empty(db)


def main() -> None:
    parser = argparse.ArgumentParser(description="建立 System 2 資料庫與模擬資料")
    parser.add_argument(
        "--reset", action="store_true", help="清空後重建（會刪掉所有 System 2 資料）"
    )
    args = parser.parse_args()
    if args.reset:
        reset_db()
    seeded = init_db()
    print("已填入模擬資料。" if seeded else "資料庫已有資料，只更新了資料表版本。")


if __name__ == "__main__":
    main()
