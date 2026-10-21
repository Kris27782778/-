"""建立資料表並填入模擬資料。執行：python -m app.seed

商品名稱為虛構，顧客與訂單皆為模擬資料。重新執行會清空並重建資料庫。
"""

from app.db import Base, SessionLocal, engine
from app.models import Order, OrderItem, Product, ProductVariant, User

CUSTOMERS = [
    ("王小安", "0912-345-678"),
    ("陳大明", "0922-111-222"),
    ("林美美", "0933-555-777"),
]

PRODUCTS = [
    (
        "aespa 6th Mini Album《DREAM ODYSSEY》",
        "aespa",
        True,
        [("Karina 版", 35000), ("Winter 版", 35000), ("Giselle 版", 35000), ("Ningning 版", 35000)],
    ),
    ("IVE 官方手燈 Ver.2", "IVE", False, [("標準版", 45000)]),
    ("NewJeans 寫真書《Summer Diary》", "NewJeans", True, [("A 版", 52000), ("B 版", 52000)]),
    ("SEVENTEEN 官方海報組", "SEVENTEEN", False, [("單一版本", 18000)]),
]

# (顧客電話, 狀態, 付款狀態, 總價, [(商品索引, 版本索引, 數量)])
ORDERS = [
    ("0922-111-222", "kr_received", "paid", 2140, [(0, 0, 2)]),
    ("0933-555-777", "shipped_tw", "paid", 1260, [(1, 0, 1)]),
    ("0933-555-777", "pending_review", "unpaid", 2580, [(2, 1, 1)]),
]


def seed() -> None:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        users = {phone: User(name=name, phone=phone) for name, phone in CUSTOMERS}
        db.add_all(users.values())
        db.add(User(name="開團者阿凱", phone="0900-000-000", role="seller"))

        products = []
        for name, artist, preorder, variants in PRODUCTS:
            product = Product(name=name, artist=artist, is_preorder=preorder)
            product.variants = [ProductVariant(version=v, price_krw=p) for v, p in variants]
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
