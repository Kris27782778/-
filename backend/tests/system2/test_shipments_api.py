"""物流頁用到的 API：批次更新物流、記錄重量前的補款試算（docs/10 第 4.2 節）。"""

from decimal import Decimal

from app.models.system2 import Notification, Order, OrderCharge
from app.schemas.system2.enums import FreightCurrency, LogisticsStatus
from app.services.system2 import order_service

L = LogisticsStatus


def _order(api, *, terms: bool = False, logistics: LogisticsStatus = L.KR_RECEIVED) -> Order:
    order = api.deposit_paid()
    if terms:
        for line in order.quote.items:
            line.surcharge_threshold_g = 1000
            line.surcharge_currency = FreightCurrency.TWD
            line.surcharge_rate = Decimal("200")
            line.surcharge_note = ""
        api.db.commit()
    order_service.update_logistics(api.db, api.seller, order.id, logistics)
    return order_service.load_order(api.db, order.id)


def _batch(client, ids, to_status, note=""):
    return client.post(
        "/api/orders/logistics:batch",
        json={"order_ids": ids, "to_status": to_status, "note": note},
    )


# ─────────────────────────── 批次更新物流 ───────────────────────────


def test_batch_updates_every_order(api):
    a = _order(api)
    b = _order(api)
    res = _batch(api.client("admin"), [a.id, b.id], "shipped_tw", "第 3 批")
    assert res.status_code == 200, res.text
    body = res.json()
    assert [o["id"] for o in body] == [a.id, b.id]
    assert all(o["logistics_status"] == "shipped_tw" for o in body)
    # 跳過的步驟一樣有紀錄，備註只寫在最後一步
    history = [h for h in body[0]["history"] if h["kind"] == "logistics"]
    assert history[-1]["to_status"] == "shipped_tw" and history[-1]["note"] == "第 3 批"
    assert history[-2]["to_status"] == "awaiting_consolidation"


def test_batch_is_all_or_nothing(api):
    ok = _order(api)
    blocked = _order(api, terms=True)  # 有補款條件、還沒記錄實際重量
    notified = api.db.query(Notification).count()

    res = _batch(api.client("admin"), [ok.id, blocked.id], "shipped_711")
    assert res.status_code == 409
    message = res.json()["message"]
    assert "整批都沒有改" in message
    assert f"#{blocked.id}" in message and "還沒記錄實際重量" in message
    assert f"#{ok.id}：" not in message

    api.db.expire_all()
    assert api.db.get(Order, ok.id).logistics_status == L.KR_RECEIVED
    assert api.db.query(Notification).count() == notified


def test_batch_reports_missing_and_backwards_orders(api):
    order = _order(api, logistics=L.SHIPPED_TW)
    res = _batch(api.client("admin"), [order.id, 99_999], "kr_received")
    assert res.status_code == 409
    message = res.json()["message"]
    assert "有 2 筆不能更新" in message
    assert "#99999：找不到這筆訂單" in message and "只能往後" in message


def test_batch_input_and_permission(api):
    order = _order(api)
    assert _batch(api.client("customer1"), [order.id], "shipped_tw").status_code == 403
    assert _batch(api.client("admin"), [], "shipped_tw").status_code == 422
    assert _batch(api.client("admin"), list(range(1, 102)), "shipped_tw").status_code == 422


def test_batch_ignores_duplicate_ids(api):
    order = _order(api)
    res = _batch(api.client("admin"), [order.id, order.id], "shipped_tw")
    assert res.status_code == 200, res.text
    assert len(res.json()) == 1


# ─────────────────────────── 補款試算 ───────────────────────────


def _preview(client, order, grams):
    item_id = order.items[0].id
    return client.get(
        f"/api/orders/{order.id}/items/{item_id}/surcharge-preview",
        params={"actual_weight_g": grams},
    )


def test_preview_with_terms_matches_recorded_charge(api):
    order = _order(api, terms=True)
    client = api.client("admin")
    qty = order.items[0].qty
    grams = 1000 * qty + 460
    res = _preview(client, order, grams)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["terms"]["threshold_g"] == 1000 * qty
    assert body["excess_g"] == 460
    assert body["amount_twd"] == 100  # 460 g × NT$200/kg = NT$92 → 無條件進位到 NT$100

    # 試算不寫入
    api.db.expire_all()
    assert api.db.query(OrderCharge).count() == 0
    assert api.db.get(Order, order.id).items[0].actual_weight_g is None

    recorded = client.put(
        f"/api/orders/{order.id}/items/{order.items[0].id}/actual-weight",
        json={"actual_weight_g": grams},
    ).json()
    assert recorded["charges"][0]["amount_twd"] == body["amount_twd"]


def test_preview_without_terms_is_zero(api):
    order = _order(api)
    body = _preview(api.client("admin"), order, 50_000).json()
    assert body == {"terms": None, "actual_weight_g": 50_000, "excess_g": 0, "amount_twd": 0}


def test_preview_input_and_permission(api):
    order = _order(api, terms=True)
    assert _preview(api.client("customer1"), order, 500).status_code == 403
    assert _preview(api.client("admin"), order, 0).status_code == 422
    res = api.client("admin").get(
        f"/api/orders/{order.id}/items/99999/surcharge-preview", params={"actual_weight_g": 1}
    )
    assert res.status_code == 404
