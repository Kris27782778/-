"""建立資料表並填入模擬資料。執行：python -m app.seed

商品為 Cherry Pick.ver 選定的真實韓國商品（憲法第三條第 6 款），規格與韓幣價格
於 CHECKED_AT 從官網商品頁讀取，尚未經管理者人工確認（price_verified=False）。
重量官網沒有提供，一律用商業規則中的備用重量表估算。
顧客與訂單皆為模擬資料。重新執行會清空並重建資料庫。
"""

from app.db import Base, SessionLocal, engine
from app.models import Order, OrderItem, Product, ProductVariant, User

CHECKED_AT = "2026-10-24"
EST = "估算（備用重量表）"

CUSTOMERS = [
    ("王小安", "0912-345-678"),
    ("陳大明", "0922-111-222"),
    ("林美美", "0933-555-777"),
]

# (名稱, 品牌, 平台, 分類, 網址, 備註, [(規格, 韓幣價格, 估算重量 g)])
PRODUCTS = [
    (
        "Dyon 金屬愛心 Logo 無袖背心（디온 메탈 로고 하트 패치 슬리브리스 나시）",
        "MUCENT",
        "MUSINSA",
        "韓國服飾／背心",
        "https://www.musinsa.com/products/5961411",
        "官網售價 ₩29,900；套用優惠券與點數後頁面顯示最低 ₩22,420，"
        "需確認使用條件，不可直接當採購價",
        [
            ("Black / FREE", 29900, 220),
            ("White / FREE", 29900, 220),
            ("Charcoal / FREE", 29900, 220),
            ("Gray / FREE", 29900, 220),
        ],
    ),
    (
        "Marcel 短版麂皮外套 男女共用（마셀 크롭 스웨이드 자켓 남녀공용）",
        "MUCENT",
        "MUSINSA",
        "韓國服飾／外套",
        "https://www.musinsa.com/products/7555538",
        "官網售價 ₩129,000（原價 ₩177,000）",
        [("Black / FREE", 129000, 600)],
    ),
    (
        "rom&nd 果汁持久唇釉 三麗鷗聯名（롬앤 더 쥬시 래스팅 틴트）",
        "rom&nd",
        "Olive Young",
        "韓國美妝／唇彩",
        "https://www.oliveyoung.co.kr/store/goods/getGoodsDetail.do?goodsNo=A000000241210",
        "商品頁顯示「₩9,900 起」：只有三麗鷗聯名組是 ₩9,900，一般色號是 ₩13,000；"
        "頁面共 40 多個色號，這裡只收錄部分",
        [
            ("[酷洛米組] 03 Bare Grape", 9900, 40),
            ("[酷洛米組] 43 Peanut Beige", 9900, 40),
            ("[人魚漢頓組] 02 Nucadamia", 9900, 40),
            ("[人魚漢頓組] 04 Fig Fig", 9900, 40),
            ("05 Jujube", 13000, 40),
            ("07 Cherry Bomb", 13000, 40),
        ],
    ),
    (
        "Kérastase 卡詩免沖洗護髮系列（케라스타즈 노워시 트리트먼트 기획/단품）",
        "Kérastase",
        "Olive Young",
        "韓國美妝／護髮",
        "https://www.oliveyoung.co.kr/store/goods/getGoodsDetail.do?goodsNo=A000000225644",
        "價格為查詢當日特價（原價 ₩67,000 起）；套用購物車優惠券後顯示 ₩48,750 起，需確認使用條件；"
        "[單品] Ciment 150ml 查詢時缺貨；組合包重量不明",
        [
            ("[單品] Genesis 熱活髮乳 150ml", 49500, 250),
            ("[單品] Nutritive Nectar 熱活髮乳 150ml", 49500, 250),
            ("[單品] Chroma Absolu 熱活髮乳 150ml", 49500, 250),
            ("[單品] Ciment 熱活髮乳 150ml", 50250, 250),
            ("[組合] Ciment 本品 + Genesis 洗髮精 80ml", 50250, None),
        ],
    ),
]

# (顧客電話, 狀態, 付款狀態, 總價, [(商品索引, 規格索引, 數量)])
# 總價依商業規則 v1.0 估算：除數 38.7、運費 ₩6,880/kg、毛利率 15%，進位至 NT$10
ORDERS = [
    ("0922-111-222", "kr_received", "deposit_paid", 960, [(0, 0, 1)]),
    ("0933-555-777", "shipped_tw", "deposit_paid", 620, [(2, 0, 2)]),
    ("0933-555-777", "pending_review", "unpaid", 1560, [(3, 1, 1)]),
]


def seed() -> None:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        users = {phone: User(name=name, phone=phone) for name, phone in CUSTOMERS}
        db.add_all(users.values())
        db.add(User(name="Cherry Pick.ver 管理者", phone="0900-000-000", role="seller"))

        products = []
        for name, brand, platform, category, url, note, variants in PRODUCTS:
            product = Product(
                name=name,
                brand=brand,
                platform=platform,
                category=category,
                source_url=url,
                checked_at=CHECKED_AT,
                note=note,
            )
            product.variants = [
                ProductVariant(
                    version=v,
                    price_krw=p,
                    weight_g=w,
                    weight_source=EST if w else "未知，需人工輸入",
                )
                for v, p, w in variants
            ]
            products.append(product)
        db.add_all(products)
        db.flush()

        for phone, status, paid, total, items in ORDERS:
            order = Order(user=users[phone], status=status, payment_status=paid, total_twd=total)
            for p_idx, v_idx, qty in items:
                variant = products[p_idx].variants[v_idx]
                order.items.append(
                    OrderItem(
                        variant_id=variant.id,
                        product_name=products[p_idx].name,
                        version=variant.version,
                        qty=qty,
                    )
                )
            db.add(order)
        db.commit()
    print("已建立模擬資料。")


if __name__ == "__main__":
    seed()
