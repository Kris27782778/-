"""商品牆、和 AI 共用的購物車、結帳、商品圖片與上架／下架（2026-12-06）。"""

from pathlib import Path

import pytest

from app.models.system2 import Order, Product, SessionState
from app.schemas.system2.enums import OrderStatus
from app.services.system2 import cart_service, order_service
from app.services.system2.errors import CannotQuote
from app.services.system2.pricing_service import LineInput

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'


def _product_id(api, index: int) -> int:
    return api.db.query(Product).order_by(Product.id).all()[index].id


def _delist(api, index: int) -> int:
    product_id = _product_id(api, index)
    res = api.client("admin").patch(f"/api/products/{product_id}", json={"listed": False})
    assert res.status_code == 200, res.text
    assert res.json()["listed"] is False
    assert res.json()["listed_changed_at"]
    return product_id


# ─────────────────────────── 商品牆 ───────────────────────────


def test_storefront_lists_listed_products_with_estimates(api):
    res = api.client("customer1").get("/api/storefront")
    assert res.status_code == 200
    body = res.json()
    assert "預估" in body["estimate_note"]
    products = body["products"]
    assert len(products) == api.db.query(Product).count()
    first = products[0]
    assert first["image_src"].startswith("https://")
    assert first["source_url"].startswith("https://")  # 憲法第三條第 6 款
    variant = first["variants"][0]
    assert variant["orderable"] is True
    assert variant["estimate_twd"] > 0
    # 只給售價，不給除數、成本、毛利（C5）
    text = res.text
    for secret in ("divisor", "cost", "margin"):
        assert secret not in text


def test_storefront_marks_unverified_variant_not_orderable(api):
    products = api.client("customer1").get("/api/storefront").json()["products"]
    kerastase = next(p for p in products if p["brand"] == "Kérastase")
    blocked = [v for v in kerastase["variants"] if not v["orderable"]]
    assert blocked
    assert all(v["estimate_twd"] is None and "確認" in v["reason"] for v in blocked)


def test_storefront_requires_login(api):
    assert api.client().get("/api/storefront").status_code == 401


def test_delisted_product_hidden_from_customers_but_not_seller(api):
    product_id = _delist(api, 0)
    customer = api.client("customer1")
    assert product_id not in [
        p["product_id"] for p in customer.get("/api/storefront").json()["products"]
    ]
    assert product_id not in [p["id"] for p in customer.get("/api/products").json()]
    seller_products = api.client("admin").get("/api/products").json()
    assert product_id in [p["id"] for p in seller_products]


def test_customer_cannot_change_listing(api):
    product_id = _product_id(api, 0)
    res = api.client("customer1").patch(f"/api/products/{product_id}", json={"listed": False})
    assert res.status_code == 403


def test_relist_shows_product_again(api):
    product_id = _delist(api, 0)
    api.client("admin").patch(f"/api/products/{product_id}", json={"listed": True})
    products = api.client("customer1").get("/api/storefront").json()["products"]
    assert product_id in [p["product_id"] for p in products]


# ─────────────────────────── 購物車與結帳 ───────────────────────────


def test_add_to_cart_merges_and_estimates(api):
    client = api.client("customer1")
    client.post("/api/cart/items", json={"variant_id": api.v[0][0], "qty": 1})
    res = client.post("/api/cart/items", json={"variant_id": api.v[0][0], "qty": 2})
    assert res.status_code == 200
    cart = res.json()
    assert [(i["variant_id"], i["qty"]) for i in cart["items"]] == [(api.v[0][0], 3)]
    assert cart["estimate_twd"] > 0
    assert "預估" in cart["message"]


def test_cart_is_shared_with_ai_session(api):
    """商品牆加入的品項寫進 session_state，AI 的下單 Agent 看得到；開新對話也帶過去。"""
    client = api.client("customer1")
    session_id = client.post("/api/cart/items", json={"variant_id": api.v[0][0], "qty": 1}).json()[
        "session_id"
    ]
    api.db.expire_all()
    assert api.db.get(SessionState, session_id).cart == [{"variant_id": api.v[0][0], "qty": 1}]

    new_state = cart_service.new_session(api.db, api.an.id)
    api.db.commit()
    assert new_state.cart == [{"variant_id": api.v[0][0], "qty": 1}]
    # 新對話成為目前的購物車
    assert client.get("/api/cart").json()["session_id"] == new_state.session_id


def test_cannot_add_delisted_or_unverified_variant(api):
    client = api.client("customer1")
    _delist(api, 0)
    res = client.post("/api/cart/items", json={"variant_id": api.v[0][0], "qty": 1})
    assert res.status_code == 409
    assert "下架" in res.json()["message"]


def test_cart_keeps_delisted_item_but_blocks_estimate(api):
    client = api.client("customer1")
    client.post("/api/cart/items", json={"variant_id": api.v[0][0], "qty": 1})
    _delist(api, 0)
    cart = client.get("/api/cart").json()
    assert cart["items"][0]["orderable"] is False
    assert cart["estimate_twd"] is None
    # 可以移除
    res = client.put("/api/cart", json={"items": []})
    assert res.status_code == 200 and res.json()["items"] == []


def test_replace_cart_changes_qty(api):
    client = api.client("customer1")
    client.post("/api/cart/items", json={"variant_id": api.v[0][0], "qty": 1})
    res = client.put("/api/cart", json={"items": [{"variant_id": api.v[0][0], "qty": 4}]})
    assert res.json()["items"][0]["qty"] == 4


def test_checkout_creates_draft_and_confirm_still_needs_seller(api):
    client = api.client("customer1")
    client.post("/api/cart/items", json={"variant_id": api.v[0][0], "qty": 2})
    estimate = client.get("/api/cart").json()["estimate_twd"]

    res = client.post("/api/cart/checkout")
    assert res.status_code == 200, res.text
    card = res.json()
    assert card["type"] == "order_confirm"
    assert card["quote_status"] == "estimate"
    assert card["payment"]["price_twd"] == estimate
    order_id = card["draft_order_id"]
    assert api.db.get(Order, order_id).status == OrderStatus.DRAFT

    confirmed = client.post(f"/api/orders/{order_id}/confirm")
    assert confirmed.status_code == 200
    # 送出後是「待管理者確認」，不是成立
    assert confirmed.json()["status"] == "pending_review"
    assert client.get("/api/cart").json()["items"] == []


def test_checkout_empty_cart_rejected(api):
    res = api.client("customer1").post("/api/cart/checkout")
    assert res.status_code == 422


def test_seller_has_no_cart(api):
    assert (
        api.client("admin")
        .post("/api/cart/items", json={"variant_id": api.v[0][0], "qty": 1})
        .status_code
        == 403
    )


# ─────────────────────────── 下架對訂單的影響 ───────────────────────────


def test_delisted_product_blocks_new_draft(api):
    _delist(api, 0)
    with pytest.raises(CannotQuote):
        order_service.create_draft_order(api.db, api.an, [LineInput(api.v[0][0], 1)])


def test_delisted_after_draft_blocks_confirm(api):
    order = api.draft()
    _delist(api, 0)
    res = api.client("customer1").post(f"/api/orders/{order.id}/confirm")
    assert res.status_code == 409
    assert "下架" in res.json()["message"]


def test_pending_order_can_still_be_accepted_after_delist(api):
    """已送出待審核的訂單由管理者決定接單或退回（2026-12-06 決定）。"""
    order = api.pending()
    _delist(api, 0)
    res = api.client("admin").post(f"/api/orders/{order.id}/review", json={"decision": "accept"})
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "confirmed"


# ─────────────────────────── 商品圖片 ───────────────────────────


@pytest.fixture
def upload_dir(tmp_path) -> Path:
    return tmp_path / "uploads"


def test_seller_sets_image_url(api):
    product_id = _product_id(api, 0)
    seller = api.client("admin")
    url = "https://example.com/a.jpg"
    assert (
        seller.patch(f"/api/products/{product_id}", json={"image_url": url}).json()["image_src"]
        == url
    )
    cleared = seller.patch(f"/api/products/{product_id}", json={"image_url": ""}).json()
    assert cleared["image_url"] is None


def test_rejects_non_http_image_url(api):
    product_id = _product_id(api, 0)
    res = api.client("admin").patch(
        f"/api/products/{product_id}", json={"image_url": "javascript:alert(1)"}
    )
    assert res.status_code == 422


def test_uploaded_image_overrides_url_and_is_served(api, upload_dir):
    product_id = _product_id(api, 0)
    seller = api.client("admin", system2_upload_dir=upload_dir)
    res = seller.post(
        f"/api/products/{product_id}/image",
        files={"file": ("../../evil.png", PNG, "image/png")},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["has_uploaded_image"] is True
    assert body["image_src"].startswith(f"/api/products/{product_id}/image")
    saved = list(upload_dir.rglob("*.png"))
    assert len(saved) == 1 and saved[0].parent.name == "products"

    customer = api.client("customer1", system2_upload_dir=upload_dir)
    image = customer.get(body["image_src"])
    assert image.status_code == 200
    assert image.content == PNG
    assert image.headers["x-content-type-options"] == "nosniff"

    # 換圖會刪掉舊檔；移除後改回官網網址
    seller.post(f"/api/products/{product_id}/image", files={"file": ("b.png", PNG, "image/png")})
    assert len(list(upload_dir.rglob("*.png"))) == 1
    removed = seller.delete(f"/api/products/{product_id}/image").json()
    assert removed["has_uploaded_image"] is False
    assert removed["image_src"] == removed["image_url"]
    assert list(upload_dir.rglob("*.png")) == []


def test_upload_rejects_svg_and_customers(api, upload_dir):
    product_id = _product_id(api, 0)
    seller = api.client("admin", system2_upload_dir=upload_dir)
    res = seller.post(
        f"/api/products/{product_id}/image", files={"file": ("x.png", SVG, "image/png")}
    )
    assert res.status_code == 422
    assert res.json()["message"] == "商品圖片只接受 JPG 或 PNG 圖片"
    customer = api.client("customer1", system2_upload_dir=upload_dir)
    res = customer.post(
        f"/api/products/{product_id}/image", files={"file": ("x.png", PNG, "image/png")}
    )
    assert res.status_code == 403
