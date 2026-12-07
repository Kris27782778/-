"""超重補款條件（docs/10 第 3.1 節）：設在商品規格上，兩種下單方式都帶入，下單時存成快照。"""

from decimal import Decimal

from sqlalchemy import select

from app.models.system2 import Order, ShippingRate
from app.services.system2 import order_service, payment_service

TERMS = {"threshold_per_unit_g": 1000, "currency": "TWD", "rate": "200", "note": "長靴補運費"}


def _set_terms(client, variant_id: int, terms: dict | None):
    return client.patch(f"/api/products/variants/{variant_id}", json={"surcharge": terms})


def _variant(client, variant_id: int) -> dict:
    for product in client.get("/api/products").json():
        for v in product["variants"]:
            if v["id"] == variant_id:
                return v
    raise AssertionError(variant_id)


# ─────────────────────────── 商品規格的條件 ───────────────────────────


def test_set_and_clear_terms_on_variant(api):
    admin = api.client("admin")
    vid = api.v[0][0]
    assert _variant(admin, vid)["surcharge"] is None

    res = _set_terms(admin, vid, TERMS)
    assert res.status_code == 200, res.text
    assert res.json()["surcharge"] == {
        "threshold_per_unit_g": 1000,
        "currency": "TWD",
        "rate": "200.00",
        "note": "長靴補運費",
    }
    # 沒傳 surcharge 的修改不會動到條件
    assert (
        admin.patch(f"/api/products/variants/{vid}", json={"price_verified": True}).json()[
            "surcharge"
        ]["threshold_per_unit_g"]
        == 1000
    )
    # 傳 null 取消特殊商品
    assert _set_terms(admin, vid, None).json()["surcharge"] is None


def test_rate_defaults_to_category_freight(api):
    admin = api.client("admin")
    vid = api.v[0][0]  # 服飾
    apparel = api.db.scalar(
        select(ShippingRate.krw_per_kg).where(ShippingRate.shipping_class == "apparel")
    )
    res = _set_terms(admin, vid, {"threshold_per_unit_g": 1000})
    terms = res.json()["surcharge"]
    assert (terms["currency"], Decimal(terms["rate"])) == ("KRW", Decimal(apparel))


def test_terms_validation(api):
    admin = api.client("admin")
    vid = api.v[0][0]  # 220 g
    low = _set_terms(admin, vid, {"threshold_per_unit_g": 100})
    assert low.status_code == 422 and "變相加價" in low.json()["message"]
    half = _set_terms(admin, vid, {"threshold_per_unit_g": 1000, "rate": "100"})
    assert half.status_code == 422
    huge = _set_terms(admin, vid, {"threshold_per_unit_g": 1000, "currency": "TWD", "rate": "9999"})
    assert huge.status_code == 422
    assert _set_terms(admin, vid, {"threshold_per_unit_g": 0}).status_code == 422

    # 已有條件時，重量改得比門檻重也不行
    _set_terms(admin, vid, TERMS)
    heavier = admin.patch(
        f"/api/products/variants/{vid}",
        json={"weight_g": 1500, "weight_type": "measured", "weight_source": "秤重"},
    )
    assert heavier.status_code == 422


def test_create_product_with_terms_and_customer_cannot_set(api):
    body = {
        "name": "長靴",
        "brand": "TEST",
        "platform": "MUSINSA",
        "category": "鞋",
        "shipping_class": "apparel",
        "source_url": "https://example.com/boots",
        "variants": [
            {
                "spec": "240",
                "price_krw": 89000,
                "weight_g": 1500,
                "price_verified": True,
                "surcharge": {"threshold_per_unit_g": 1800, "note": "超過 1.8 kg 補運費"},
            },
            {"spec": "270", "price_krw": 89000, "weight_g": 1700, "price_verified": True},
        ],
    }
    res = api.client("admin").post("/api/products", json=body)
    assert res.status_code == 201, res.text
    v240, v270 = res.json()["variants"]
    assert v240["surcharge"]["threshold_per_unit_g"] == 1800
    assert v270["surcharge"] is None  # 條件以規格為單位

    customer = api.client("customer1")
    assert _set_terms(customer, v240["id"], None).status_code == 403


# ─────────────────────────── 網站下單 ───────────────────────────


def test_website_order_snapshots_terms(api):
    admin = api.client("admin")
    vid = api.v[0][0]
    _set_terms(admin, vid, TERMS)

    # 商品牆與購物車看得到條件
    wall = api.client("customer1").get("/api/storefront").json()
    variant = next(v for p in wall["products"] for v in p["variants"] if v["variant_id"] == vid)
    assert variant["surcharge"]["threshold_per_unit_g"] == 1000

    order = api.pending()
    card = api.client("customer1").get("/api/orders/me").json()[0]["card"]
    assert card["items"][0]["surcharge"]["threshold_per_unit_g"] == 1000
    assert order.quote.items[0].surcharge_threshold_g == 1000

    # 接單後鎖定報價也有條件，訂單用的是這份
    accepted = order_service.accept_order(api.db, api.seller, order.id)
    assert order_service.item_terms(accepted, accepted.items[0]) is not None

    # 之後改規格的條件不影響已下的訂單
    _set_terms(admin, vid, None)
    api.db.expire_all()
    again = order_service.load_order(api.db, order.id)
    assert again.quote.items[0].surcharge_threshold_g == 1000
    assert again.quote_snapshot["items"][0]["surcharge"]["threshold_per_unit_g"] == 1000


def test_accept_blocked_when_terms_changed_then_reject_shows_new_terms(api):
    admin = api.client("admin")
    vid = api.v[0][0]
    order = api.pending()  # 顧客確認時沒有條件
    _set_terms(admin, vid, TERMS)

    preview = admin.get(f"/api/orders/{order.id}/review-preview").json()
    assert preview["terms_changed"] and preview["can_accept"] is False

    res = admin.post(f"/api/orders/{order.id}/review", json={"decision": "accept"})
    assert res.status_code == 409 and res.json()["code"] == "terms_changed"

    res = admin.post(
        f"/api/orders/{order.id}/review", json={"decision": "reject", "reason": "改成特殊商品"}
    )
    assert res.status_code == 200, res.text
    mine = api.client("customer1").get("/api/orders/me").json()[0]
    assert mine["card"]["items"][0]["surcharge"]["threshold_per_unit_g"] == 1000

    api.client("customer1").post(f"/api/orders/{order.id}/reconfirm")
    res = admin.post(f"/api/orders/{order.id}/review", json={"decision": "accept"})
    assert res.status_code == 200, res.text


def test_old_orders_without_terms_still_work(api):
    """2026-12-07 前的訂單快照沒有 surcharge 欄位，卡片照常顯示。"""
    order = api.pending()
    snap = dict(order.quote_snapshot)
    snap["items"] = [{k: v for k, v in i.items() if k != "surcharge"} for i in snap["items"]]
    row = api.db.get(Order, order.id)
    row.quote_snapshot = snap
    api.db.commit()
    res = api.client("customer1").get("/api/orders/me")
    assert res.status_code == 200
    assert res.json()[0]["card"]["items"][0]["surcharge"] is None


# ─────────────────────────── 管理者報價與確認連結 ───────────────────────────


def _admin_quote(client, api) -> dict:
    res = client.post(
        "/api/admin-quotes",
        json={
            "items": [{"variant_id": api.v[0][0], "qty": 2}],
            "domestic_shipping_krw": 0,
            "packaging_twd": 0,
            "other_cost_twd": 0,
        },
    )
    assert res.status_code == 201, res.text
    return res.json()


def test_admin_quote_copies_and_overrides_terms(api):
    admin = api.client("admin")
    _set_terms(admin, api.v[0][0], TERMS)
    quote = _admin_quote(admin, api)
    item = quote["items"][0]
    assert item["surcharge"]["threshold_per_unit_g"] == 1000
    url = f"/api/admin-quotes/{quote['id']}/items/{item['id']}"

    # 只改這張報價，不動商品規格
    changed = admin.patch(url, json={"surcharge": {"threshold_per_unit_g": 1500}}).json()
    terms = changed["items"][0]["surcharge"]
    assert terms["threshold_per_unit_g"] == 1500
    assert terms["currency"] == changed["items"][0]["freight_currency"]  # 費率沒填用報價的運費
    assert _variant(admin, api.v[0][0])["surcharge"]["threshold_per_unit_g"] == 1000

    # 沒傳 surcharge 不改；傳 null 拿掉
    assert admin.patch(url, json={"qty": 3}).json()["items"][0]["surcharge"] is not None
    assert admin.patch(url, json={"surcharge": None}).json()["items"][0]["surcharge"] is None
    low = admin.patch(url, json={"surcharge": {"threshold_per_unit_g": 10}})
    assert low.status_code == 422


def test_add_item_with_explicit_no_terms(api):
    admin = api.client("admin")
    _set_terms(admin, api.v[0][0], TERMS)
    quote = _admin_quote(admin, api)
    res = admin.post(
        f"/api/admin-quotes/{quote['id']}/items",
        json={"variant_id": api.v[0][0], "qty": 1, "surcharge": None},
    )
    assert res.json()["items"][1]["surcharge"] is None


def test_confirmed_quote_terms_locked_and_link_order_has_terms(api):
    admin = api.client("admin")
    _set_terms(admin, api.v[0][0], TERMS)
    quote = _admin_quote(admin, api)
    item_id = quote["items"][0]["id"]
    assert admin.post(f"/api/admin-quotes/{quote['id']}/confirm").status_code == 200
    res = admin.patch(f"/api/admin-quotes/{quote['id']}/items/{item_id}", json={"surcharge": None})
    assert res.status_code == 409

    link = admin.post(f"/api/admin-quotes/{quote['id']}/link", json={"source": "line"}).json()
    token = link["link_path"].removeprefix("/q/")
    customer = api.client("customer1")
    view = customer.get(f"/api/quote-links/{token}").json()
    assert view["quote"]["items"][0]["surcharge"]["threshold_per_unit_g"] == 1000

    res = customer.post(f"/api/quote-links/{token}/confirm")
    assert res.status_code == 200, res.text
    order = order_service.load_order(api.db, res.json()["order_id"])
    assert order_service.item_terms(order, order.items[0]).surcharge_threshold_g == 1000
    assert order.quote_snapshot["items"][0]["surcharge"]["threshold_per_unit_g"] == 1000


def test_save_adhoc_item_as_product_keeps_terms(api):
    admin = api.client("admin")
    quote = _admin_quote(admin, api)
    res = admin.post(
        f"/api/admin-quotes/{quote['id']}/items",
        json={
            "product_name": "長靴",
            "brand": "TEST",
            "shipping_class": "apparel",
            "source_url": "https://example.com/boots",
            "price_krw": 89000,
            "weight": {"weight_g": 1500, "weight_type": "official", "weight_source": "官網"},
            "surcharge": {"threshold_per_unit_g": 1800, "currency": "TWD", "rate": "250"},
        },
    )
    item = res.json()["items"][1]
    assert item["surcharge"]["threshold_per_unit_g"] == 1800
    saved = admin.post(f"/api/admin-quotes/{quote['id']}/items/{item['id']}/save-product", json={})
    assert saved.status_code == 200, saved.text
    vid = saved.json()["items"][1]["variant_id"]
    assert _variant(admin, vid)["surcharge"]["rate"] == "250.00"


def test_full_flow_from_variant_terms_to_confirmed_surcharge(api):
    """規格設條件 → 網站下單 → 接單 → 付訂金 → 韓國倉收貨 → 秤重超過 → 確認補款。"""
    admin = api.client("admin")
    _set_terms(admin, api.v[0][0], TERMS)
    order = api.deposit_paid()
    order_service.update_logistics(api.db, api.seller, order.id, order_service.L.KR_RECEIVED)
    item_id = order.items[0].id
    res = admin.put(
        f"/api/orders/{order.id}/items/{item_id}/actual-weight", json={"actual_weight_g": 1500}
    )
    [charge] = res.json()["charges"]
    assert charge["amount_twd"] == 100  # 超出 500 g × NT$200/kg
    admin.post(f"/api/order-charges/{charge['id']}/confirm")
    detail = admin.get("/api/orders").json()[0]
    assert detail["payment"]["surcharge_twd"] == 100
    api.db.expire_all()
    assert (
        payment_service.balance_due(api.db, order_service.load_order(api.db, order.id))
        == (detail["payment"]["cod_twd"])
    )
