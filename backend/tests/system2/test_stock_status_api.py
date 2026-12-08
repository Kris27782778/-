"""商品規格的庫存狀態（docs/11 第 2 節）：只有管理者能改、缺貨不能下單、已成立的訂單不受影響。"""

from app.models.system2 import ProductVariant
from app.schemas.system2.enums import StockStatus
from app.services.system2 import order_service
from app.services.system2.errors import CannotQuote
from app.services.system2.pricing_service import LineInput


def _set_stock(api, variant_id: int, status: str):
    return api.client("admin").patch(
        f"/api/products/variants/{variant_id}", json={"stock_status": status}
    )


def test_seller_sets_stock_with_checked_time(api):
    res = _set_stock(api, api.v[0][0], "in_stock")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["stock_status"] == "in_stock"
    assert body["stock_checked_at"]

    # 改回「未確認」：確認時間清掉
    body = _set_stock(api, api.v[0][0], "unknown").json()
    assert body["stock_status"] == "unknown"
    assert body["stock_checked_at"] is None


def test_customer_cannot_set_stock(api):
    res = api.client("customer1").patch(
        f"/api/products/variants/{api.v[0][0]}", json={"stock_status": "in_stock"}
    )
    assert res.status_code == 403


def test_new_variant_defaults_to_unknown(api):
    variant = api.db.get(ProductVariant, api.v[0][0])
    assert variant.stock_status == StockStatus.UNKNOWN
    assert variant.stock_checked_at is None


def test_out_of_stock_is_not_orderable(api):
    assert _set_stock(api, api.v[0][0], "out_of_stock").status_code == 200
    customer = api.client("customer1")

    products = customer.get("/api/storefront").json()["products"]
    variant = next(v for p in products for v in p["variants"] if v["variant_id"] == api.v[0][0])
    assert variant["orderable"] is False
    assert "缺貨" in variant["reason"]
    assert variant["stock_status"] == "out_of_stock"

    res = customer.put("/api/cart", json={"items": [{"variant_id": api.v[0][0], "qty": 1}]})
    assert res.status_code >= 400
    assert "缺貨" in res.text

    api.db.expire_all()
    try:
        order_service.create_draft_order(api.db, api.an, [LineInput(api.v[0][0], 1)])
        raise AssertionError("缺貨的規格不能建立草稿")
    except CannotQuote as exc:
        assert "缺貨" in exc.message


def test_draft_cannot_be_confirmed_after_out_of_stock(api):
    draft = api.draft()
    assert _set_stock(api, api.v[0][0], "out_of_stock").status_code == 200
    res = api.client("customer1").post(f"/api/orders/{draft.id}/confirm")
    assert res.status_code >= 400
    assert "缺貨" in res.text


def test_confirmed_order_is_not_affected(api):
    order = api.accepted()
    assert _set_stock(api, api.v[0][0], "out_of_stock").status_code == 200
    res = api.client("customer1").get("/api/orders/me")
    assert res.status_code == 200
    mine = next(o for o in res.json() if o["id"] == order.id)
    assert mine["status"] == "confirmed"


def test_quote_card_shows_stock(api):
    _set_stock(api, api.v[0][0], "in_stock")
    api.db.expire_all()
    order = api.draft()
    card = order_service.build_order_confirm_card(order)
    assert card.items[0].stock_status == StockStatus.IN_STOCK
    assert card.items[0].stock_checked_at is not None
