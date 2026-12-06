"""代客建單：顧客確認連結（docs/09-assisted-order-status-plan.md 第 2、9 節）。"""

import hashlib
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models.system2 import AdminQuote, Notification, Order, PricingSettings, Quote
from app.services.system2 import fx_service

ADHOC = {
    "product_name": "工裝牛仔褲",
    "brand": "MUCENT",
    "platform": "MUCENT 官網",
    "category": "服飾",
    "shipping_class": "apparel",
    "source_url": "https://example.com/mucent/denim",
    "qty": 1,
    "price_krw": 59000,
    "weight": {"weight_g": 800, "weight_type": "official", "weight_source": "官網"},
}

# 給顧客的回應裡絕對不能出現的欄位（C5）
INTERNAL_FIELDS = (
    "divisor",
    "total_cost_twd",
    "gross_profit_twd",
    "actual_margin",
    "internal_note",
    "customer_label",
    "target_margin",
    "purchase_cost",
)


def _confirmed_quote(api, *, adhoc: bool = False) -> dict:
    """管理者建立並確認一張報價（預設只有已建檔的商品）。"""
    admin = api.client("admin")
    items = [{"variant_id": api.v[0][0], "qty": 2}]
    if adhoc:
        items.append(ADHOC)
    res = admin.post(
        "/api/admin-quotes",
        json={
            "items": items,
            "customer_label": "小美（LINE）",
            "domestic_shipping_krw": 0,
            "packaging_twd": 0,
            "other_cost_twd": 0,
        },
    )
    assert res.status_code == 201, res.text
    qid = res.json()["id"]
    admin.patch(f"/api/admin-quotes/{qid}", json={"internal_note": "VIP 客人，內部用"})
    res = admin.post(f"/api/admin-quotes/{qid}/confirm")
    assert res.status_code == 200, res.text
    return res.json()


def _link(api, qid: int, **body) -> tuple[dict, str]:
    res = api.client("admin").post(
        f"/api/admin-quotes/{qid}/link", json={"source": "line", "note": "LINE @mei"} | body
    )
    assert res.status_code == 201, res.text
    data = res.json()
    token = data["link_path"].removeprefix("/q/")
    return data["quote"], token


# ─────────────────────────── 產生、撤回 ───────────────────────────


def test_create_link_stores_only_hash(api):
    quote = _confirmed_quote(api)
    assert quote["link"]["active"] is False
    assert quote["link"]["blockers"] == []

    out, token = _link(api, quote["id"])

    assert out["status"] == "pending_confirmation"
    assert out["link"]["active"] is True
    assert out["link"]["source"] == "line"
    assert len(token) >= 40
    stored = api.db.get(AdminQuote, quote["id"])
    api.db.refresh(stored)
    assert stored.link_token_hash == hashlib.sha256(token.encode()).hexdigest()
    assert token not in str(stored.__dict__)
    # 之後讀報價拿不到完整連結
    again = api.client("admin").get(f"/api/admin-quotes/{quote['id']}").text
    assert token not in again


def test_link_blocked_until_ready(api):
    admin = api.client("admin")
    # 還沒確認
    res = admin.post("/api/admin-quotes", json={"items": [{"variant_id": api.v[0][0], "qty": 1}]})
    draft = res.json()
    assert draft["link"]["blockers"] == ["報價要先確認，才能產生顧客確認連結"]
    res = admin.post(f"/api/admin-quotes/{draft['id']}/link", json={"source": "line"})
    assert res.status_code == 409
    assert res.json()["code"] == "cannot_quote"

    # 有暫存商品還沒存進商品資料庫
    quote = _confirmed_quote(api, adhoc=True)
    assert any("還沒存進商品資料庫" in b for b in quote["link"]["blockers"])
    res = admin.post(f"/api/admin-quotes/{quote['id']}/link", json={"source": "line"})
    assert res.status_code == 409
    # 存進去之後就可以
    adhoc_id = quote["items"][1]["id"]
    res = admin.post(f"/api/admin-quotes/{quote['id']}/items/{adhoc_id}/save-product", json={})
    assert res.json()["link"]["blockers"] == []
    _link(api, quote["id"])


def test_link_source_and_note_validated(api):
    quote = _confirmed_quote(api)
    admin = api.client("admin")
    for body in ({"source": "website"}, {"source": "line", "note": "x" * 501}, {"note": "a"}):
        res = admin.post(f"/api/admin-quotes/{quote['id']}/link", json=body)
        assert res.status_code == 422, body


def test_customer_cannot_manage_links(api):
    quote = _confirmed_quote(api)
    customer = api.client("customer1")
    assert (
        customer.post(f"/api/admin-quotes/{quote['id']}/link", json={"source": "line"}).status_code
        == 403
    )
    assert customer.delete(f"/api/admin-quotes/{quote['id']}/link").status_code == 403


def test_regenerate_and_revoke_invalidate_old_link(api):
    quote = _confirmed_quote(api)
    _, old = _link(api, quote["id"])
    _, new = _link(api, quote["id"])
    customer = api.client("customer1")

    res = customer.get(f"/api/quote-links/{old}")
    assert res.status_code == 404
    assert res.json()["message"] == "這個連結無效或已經撤回，請聯絡我們取得新的連結"
    assert customer.get(f"/api/quote-links/{new}").json()["state"] == "open"

    res = api.client("admin").delete(f"/api/admin-quotes/{quote['id']}/link")
    assert res.status_code == 200
    assert res.json()["status"] == "confirmed"
    assert res.json()["link"]["active"] is False
    assert customer.get(f"/api/quote-links/{new}").status_code == 404
    assert api.client("admin").delete(f"/api/admin-quotes/{quote['id']}/link").status_code == 409


# ─────────────────────────── 顧客打開連結 ───────────────────────────


def test_link_requires_login(api):
    quote = _confirmed_quote(api)
    _, token = _link(api, quote["id"])
    anonymous = api.client()

    res = anonymous.get(f"/api/quote-links/{token}")

    assert res.status_code == 401
    assert "工裝" not in res.text and "MUCENT" not in res.text
    assert anonymous.post(f"/api/quote-links/{token}/confirm").status_code == 401


def test_customer_view_has_no_internal_data(api):
    quote = _confirmed_quote(api)
    _, token = _link(api, quote["id"])

    res = api.client("customer1").get(f"/api/quote-links/{token}")

    assert res.status_code == 200, res.text
    data = res.json()
    assert data["state"] == "open"
    assert data["can_confirm"] is True
    assert data["quote"]["price_twd"] == quote["price_twd"]
    assert data["quote"]["deposit_twd"] == quote["deposit_twd"]
    assert data["quote"]["cod_twd"] == quote["cod_twd"]
    assert data["quote"]["items"][0]["qty"] == 2
    text = res.text
    for field in INTERNAL_FIELDS:
        assert field not in text, field
    assert "小美" not in text and "VIP" not in text and "LINE @mei" not in text


def test_seller_can_preview_but_not_confirm(api):
    quote = _confirmed_quote(api)
    _, token = _link(api, quote["id"])
    admin = api.client("admin")

    view = admin.get(f"/api/quote-links/{token}").json()
    res = admin.post(f"/api/quote-links/{token}/confirm")

    assert view["state"] == "open"
    assert view["can_confirm"] is False
    assert res.status_code == 403
    assert api.db.scalar(select(Order).where(Order.admin_quote_id == quote["id"])) is None


def test_unknown_token(api):
    res = api.client("customer1").get("/api/quote-links/not-a-real-token")
    assert res.status_code == 404


# ─────────────────────────── 確認建單 ───────────────────────────


def test_confirm_creates_order_owned_by_confirmer(api):
    quote = _confirmed_quote(api)
    _, token = _link(api, quote["id"], source="other", note="IG 私訊")
    customer = api.client("customer2")

    res = customer.post(f"/api/quote-links/{token}/confirm")

    assert res.status_code == 200, res.text
    order_id = res.json()["order_id"]
    order = api.db.get(Order, order_id)
    api.db.refresh(order)
    assert order.user_id == api.ming.id
    assert order.status == "confirmed"
    assert order.payment_status == "unpaid"
    assert order.logistics_status == "not_purchased"
    assert order.source == "other"
    assert order.note == "IG 私訊"
    assert order.admin_quote_id == quote["id"]
    assert order.customer_confirmed_at is not None
    # 金額照管理者報價快照，不重算
    assert order.price_twd == quote["price_twd"]
    assert order.deposit_twd == quote["deposit_twd"]
    assert order.tw_shipping_twd == quote["tw_shipping_twd"]
    assert [(i.variant_id, i.qty) for i in order.items] == [(api.v[0][0], 2)]
    locked = api.db.get(Quote, order.quote_id)
    assert locked.status == "locked"
    assert locked.admin_quote_id == quote["id"]
    assert locked.user_id == api.ming.id
    note = api.db.scalar(select(Notification).where(Notification.order_id == order_id))
    assert note.kind == "order_confirmed_by_link"

    # 顧客的訂單列表看得到，付款明細等於報價
    mine = customer.get("/api/orders/me").json()
    assert mine[0]["id"] == order_id
    assert mine[0]["card"]["payment"]["cod_twd"] == quote["cod_twd"]

    # 管理者報價：已鎖定，顯示成立的訂單與確認帳號
    admin_view = api.client("admin").get(f"/api/admin-quotes/{quote['id']}").json()
    assert admin_view["status"] == "locked"
    assert admin_view["link"]["order_id"] == order_id
    assert admin_view["link"]["customer_username"] == "customer2"
    assert admin_view["link"]["blockers"] == ["這張報價已經轉成訂單"]


def test_link_is_single_use(api):
    quote = _confirmed_quote(api)
    _, token = _link(api, quote["id"])
    owner = api.client("customer1")
    order_id = owner.post(f"/api/quote-links/{token}/confirm").json()["order_id"]

    # 本人再打開：告訴他到我的訂單看
    again = owner.get(f"/api/quote-links/{token}").json()
    assert again == {
        "state": "confirmed",
        "message": "這張報價已確認成立訂單，請到「我的訂單」查看",
        "can_confirm": False,
        "order_id": order_id,
        "quote": None,
    }
    assert owner.post(f"/api/quote-links/{token}/confirm").status_code == 409
    # 別人打開：不給訂單編號
    other = api.client("customer2")
    view = other.get(f"/api/quote-links/{token}").json()
    assert view["state"] == "confirmed" and view["order_id"] is None
    assert other.post(f"/api/quote-links/{token}/confirm").status_code == 409
    assert len(api.db.scalars(select(Order).where(Order.admin_quote_id == quote["id"])).all()) == 1


def test_concurrent_confirm_only_one_succeeds(api, monkeypatch):
    """兩個帳號同時確認：兩邊都讀到「等顧客確認」，但只有一個能把狀態搶成 locked。"""
    from app.services.system2 import quote_link_service as links
    from app.services.system2.errors import InvalidTransition

    quote = _confirmed_quote(api)
    _, token = _link(api, quote["id"])
    first = links.confirm_link(api.db, api.ming, token)

    # 第二個請求在第一個寫入前就讀過連結：讓它的讀取結果停在 open
    monkeypatch.setattr(
        links, "view_link", lambda *a, **k: links.LinkView(links.LinkState.OPEN, "")
    )
    monkeypatch.setattr(links, "_expire_if_needed", lambda *a, **k: None)
    with pytest.raises(InvalidTransition):
        links.confirm_link(api.db, api.an, token)

    orders = api.db.scalars(select(Order).where(Order.admin_quote_id == quote["id"])).all()
    assert [o.id for o in orders] == [first.id]
    assert orders[0].user_id == api.ming.id


def test_expired_link(api):
    quote = _confirmed_quote(api)
    _, token = _link(api, quote["id"])
    stored = api.db.get(AdminQuote, quote["id"])
    api.db.refresh(stored)
    stored.valid_until = datetime.now(UTC) - timedelta(minutes=1)
    api.db.commit()
    customer = api.client("customer1")

    view = customer.get(f"/api/quote-links/{token}").json()
    res = customer.post(f"/api/quote-links/{token}/confirm")

    assert view["state"] == "expired"
    assert view["message"] == "這張報價已過期，請聯絡我們重新報價"
    assert view["quote"] is None
    assert res.status_code == 409
    api.db.refresh(stored)
    assert stored.status == "expired"


def test_cancelled_quote_link(api):
    quote = _confirmed_quote(api)
    _, token = _link(api, quote["id"])
    assert api.client("admin").post(f"/api/admin-quotes/{quote['id']}/cancel").status_code == 200

    view = api.client("customer1").get(f"/api/quote-links/{token}").json()

    assert view["state"] == "cancelled"
    assert api.client("customer1").post(f"/api/quote-links/{token}/confirm").status_code == 409


def test_locked_price_ignores_later_settings_changes(api):
    """鎖價後改訂金比例、除數，都不影響這張訂單（需求第 10、17 節）。"""
    quote = _confirmed_quote(api)
    _, token = _link(api, quote["id"])
    customer = api.client("customer1")
    order_id = customer.post(f"/api/quote-links/{token}/confirm").json()["order_id"]

    admin = api.client("admin")
    assert admin.patch("/api/settings/pricing", json={"target_margin": "0.25"}).status_code == 200
    # 訂金比例沒有開放 API 修改，直接改資料庫模擬設定變更
    settings = api.db.scalar(select(PricingSettings))
    settings.deposit_rate = Decimal("0.6")
    api.db.commit()
    fx_service.confirm_divisor(api.db, api.seller, value=Decimal("45.0"), source="測試")

    order = customer.get("/api/orders/me").json()[0]
    assert order["id"] == order_id
    assert order["card"]["payment"]["price_twd"] == quote["price_twd"]
    assert order["card"]["payment"]["deposit_twd"] == quote["deposit_twd"]


def test_confirmed_order_continues_normal_flow(api):
    """代客建單的訂單之後與網站訂單相同：上傳匯款證明 → 管理者核准 → 可以採購。"""
    from app.services.system2 import payment_service

    quote = _confirmed_quote(api)
    _, token = _link(api, quote["id"])
    order_id = api.client("customer1").post(f"/api/quote-links/{token}/confirm").json()["order_id"]

    proof = payment_service.submit_proof(
        api.db,
        api.an,
        order_id,
        amount_twd=quote["deposit_twd"],
        account_last5="12345",
        file_path="x.png",
    )
    payment_service.approve_proof(api.db, api.seller, proof.id)
    res = api.client("admin").patch(
        f"/api/orders/{order_id}/logistics", json={"to_status": "purchased"}
    )

    assert res.status_code == 200, res.text
    seller_view = api.client("admin").get("/api/orders").json()
    mine = next(o for o in seller_view if o["id"] == order_id)
    assert mine["source"] == "line"
    assert mine["customer_confirmed_at"] is not None
