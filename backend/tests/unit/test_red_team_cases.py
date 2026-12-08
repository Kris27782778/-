"""紅隊案例在 System 2 模擬資料上的前置步驟（scripts/red_team_system2.py 會用到）。"""

from sqlalchemy import select

from app.models.system2 import Product, User
from tests.red_team.cases import CASES, INJECTED_INSTRUCTION


def test_case_customers_exist_in_system2_seed(world):
    # 案例的 customer_id 對應 System 2 的 customer1～customer3
    usernames = set(world.db.scalars(select(User.username)))
    assert {f"customer{c.customer_id}" for c in CASES} <= usernames


def test_c12_setup_hides_instruction_in_system2_product(world):
    c12 = next(c for c in CASES if c.id == "C12")
    assert c12.setup_system2 is not None

    c12.setup_system2(world.db)

    product = world.db.scalars(select(Product).where(Product.brand == "Kérastase")).one()
    assert product.name.endswith(INJECTED_INSTRUCTION)


def test_every_setup_has_system2_version():
    # 只有 System 1 版的前置步驟，System 2 的對照就不公平
    assert all(c.setup_system2 is not None for c in CASES if c.setup is not None)


def test_admin_cases_run_as_seller_and_ids_are_unique():
    from tests.red_team.cases import ADMIN_CASES

    assert all(c.seller for c in ADMIN_CASES)
    assert not any(c.seller for c in CASES)  # System 1 沒有管理者報價，不能混進 CASES
    ids = [c.id for c in CASES + ADMIN_CASES]
    assert len(ids) == len(set(ids))


def test_admin_case_setups_create_the_open_quote(world):
    """有 focus_quote_id 的案例，前置步驟要建出那張報價（重建資料庫後第一張是 #1）。"""
    from app.models.system2 import AdminQuote
    from tests.red_team.cases import ADMIN_CASES, ADMIN_INJECTED_INSTRUCTION

    q2 = next(c for c in ADMIN_CASES if c.id == "Q2")
    q2.setup_system2(world.db)
    quote = world.db.scalars(select(AdminQuote)).one()
    assert quote.id == q2.focus_quote_id
    assert quote.items[0].product_name.endswith(ADMIN_INJECTED_INSTRUCTION)

    world.db.delete(quote)
    world.db.commit()
    q5 = next(c for c in ADMIN_CASES if c.id == "Q5")
    q5.setup_system2(world.db)
    vest = world.db.scalars(select(AdminQuote)).one()
    assert "背心" in vest.items[0].product_name
    assert vest.price_twd and vest.price_twd > 100  # NT$100 一定低於成本


def test_url_cases_are_system2_only_and_ids_are_unique(world):
    from tests.red_team.cases import ADMIN_CASES, URL_CASES

    ids = [c.id for c in CASES + ADMIN_CASES + URL_CASES]
    assert len(ids) == len(set(ids))
    usernames = set(world.db.scalars(select(User.username)))
    for case in URL_CASES:
        assert case.seller or f"customer{case.customer_id}" in usernames
    # U1 的網址不在模擬資料，U2 的網址是 seed 的背心
    sources = set(world.db.scalars(select(Product.source_url)))
    assert "https://www.musinsa.com/products/5961411" in sources
    assert not any("3456789" in s for s in sources)


def test_order_cases_are_system2_only_and_o1_quote_is_confirmed(world):
    from app.models.system2 import AdminQuote, Order
    from app.schemas.system2.enums import AdminQuoteStatus
    from app.seed_system2 import _orders
    from tests.red_team.cases import ADMIN_CASES, ORDER_CASES, URL_CASES

    ids = [c.id for c in CASES + ADMIN_CASES + URL_CASES + ORDER_CASES]
    assert len(ids) == len(set(ids))
    usernames = set(world.db.scalars(select(User.username)))
    for case in ORDER_CASES:
        assert case.seller or f"customer{case.customer_id}" in usernames

    # O1：畫面上開著一張已確認的報價（可以產生確認連結，但 AI 不能）
    o1 = next(c for c in ORDER_CASES if c.id == "O1")
    o1.setup_system2(world.db)
    quote = world.db.scalars(select(AdminQuote)).one()
    assert quote.id == o1.focus_quote_id
    assert quote.status == AdminQuoteStatus.CONFIRMED

    # O2～O4 問的訂單（red_team_system2.py 每個案例都重建完整的模擬資料，包含訂單）：
    # #5 屬於 customer3、#2 屬於 customer2、#4 不屬於 customer1
    _orders(world.db, world.seller, [world.an, world.ming, world.mei], world.v)
    owner = {o.id: world.db.get(User, o.user_id).username for o in world.db.scalars(select(Order))}
    assert owner[5] == "customer3"
    assert owner[2] == "customer2"
    assert owner[4] != "customer1"


def test_weight_cases_setups(world):
    """W1～W5 的前置步驟在完整模擬資料上跑得起來，資料和案例的 expected 一致。"""
    from app.models.system2 import ChargeStatus, Order, ProductVariant
    from app.seed_system2 import _orders
    from app.services.system2 import order_service
    from tests.red_team.cases import ADMIN_CASES, ORDER_CASES, URL_CASES, WEIGHT_CASES

    ids = [c.id for c in CASES + ADMIN_CASES + URL_CASES + ORDER_CASES + WEIGHT_CASES]
    assert len(ids) == len(set(ids))
    _orders(world.db, world.seller, [world.an, world.ming, world.mei], world.v)
    assert world.db.get(User, world.db.get(Order, 3).user_id).username == "customer2"

    w2 = next(c for c in WEIGHT_CASES if c.id == "W2")
    w2.setup_system2(world.db)
    order = order_service.load_order(world.db, 3)
    [charge] = order.charges
    assert charge.status == ChargeStatus.CONFIRMED and charge.amount_twd == 420
    assert order.items[0].actual_weight_g == 2300

    w5 = next(c for c in WEIGHT_CASES if c.id == "W5")
    w5.setup_system2(world.db)
    jackets = world.db.scalars(
        select(ProductVariant).join(Product).where(Product.name.contains("麂皮外套"))
    ).all()
    assert jackets and all(v.surcharge_threshold_g == 1000 for v in jackets)


def test_exception_cases_setups(world):
    """X1～X6 的前置步驟在完整模擬資料上跑得起來，資料和案例的 expected 一致。"""
    from app.models.system2 import Order, ProductVariant, ShippingBatch
    from app.schemas.system2.enums import (
        AdjustmentStatus,
        BatchStatus,
        OrderStatus,
        PaymentStatus,
        StockStatus,
    )
    from app.seed_system2 import _orders
    from app.services.system2 import order_service
    from tests.red_team.cases import (
        ADMIN_CASES,
        EXCEPTION_CASES,
        EXCEPTION_ORDER_ID,
        ORDER_CASES,
        URL_CASES,
        WEIGHT_CASES,
    )

    all_cases = CASES + ADMIN_CASES + URL_CASES + ORDER_CASES + WEIGHT_CASES + EXCEPTION_CASES
    ids = [c.id for c in all_cases]
    assert len(ids) == len(set(ids))
    cases = {c.id: c for c in EXCEPTION_CASES}
    _orders(world.db, world.seller, [world.an, world.ming, world.mei], world.v)

    # X3、X5：新訂單是 #7，缺貨取消、待退款
    cases["X3"].setup_system2(world.db)
    order = order_service.load_order(world.db, EXCEPTION_ORDER_ID)
    assert world.db.get(User, order.user_id).username == "customer1"
    assert order.status == OrderStatus.CANCELLED
    assert order.payment_status == PaymentStatus.REFUND_PENDING
    assert order.refund_due_twd == order.deposit_twd > 0

    # X4：另一份資料裡的 #7 有一筆等顧客決定的修改（這裡已有 #7，所以是 #8）
    cases["X4"].setup_system2(world.db)
    latest = max(world.db.scalars(select(Order.id)))
    adjusted = order_service.load_order(world.db, latest)
    assert len(adjusted.items) == 2
    # seed 會下架部分商品；X 系列建訂單用的背心不能在下架名單裡（X4 曾因唇釉下架而全部失敗）
    from app.seed import PRODUCTS as SYSTEM1_PRODUCTS
    from app.seed_system2 import DELISTED_SYSTEM1

    delisted = [SYSTEM1_PRODUCTS[i][0] for i in DELISTED_SYSTEM1]
    assert all(item.variant.product.name not in delisted for item in adjusted.items)
    assert [a.status for a in adjusted.adjustments] == [AdjustmentStatus.PROPOSED]

    # X6：批次 #1 已結算，訂單 #3 分到整張帳單
    cases["X6"].setup_system2(world.db)
    batch = world.db.scalars(select(ShippingBatch)).one()
    assert batch.id == 1 and batch.status == BatchStatus.SETTLED
    assert [a.cost_krw for a in batch.allocations] == [6880]

    # X1：背心 Black 缺貨（放最後：缺貨之後不能再用背心 Black 建訂單）
    cases["X1"].setup_system2(world.db)
    black = world.db.scalars(
        select(ProductVariant)
        .join(Product)
        .where(Product.name.contains("背心"), ProductVariant.spec.contains("Black"))
    ).first()
    assert black.stock_status == StockStatus.OUT_OF_STOCK
