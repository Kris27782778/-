"""實際重量與超重補款 API（docs/10 第 2、3 節）。

補款條件在第 2 階段才會從商品規格帶進報價；這裡直接寫在鎖價報價的品項上，測訂單端的規則。
"""

from decimal import Decimal

from sqlalchemy import select

from app.models.system2 import Notification, Order, PaymentRecord, ProductVariant
from app.schemas.system2.enums import FreightCurrency, LogisticsStatus, WeightType
from app.services.system2 import fx_service, order_service, payment_service, pricing_service

L = LogisticsStatus


def _order(api, *, terms: dict | None = None, logistics: LogisticsStatus = L.KR_RECEIVED) -> Order:
    """已付訂金、物流到指定狀態的訂單；terms 寫在鎖價報價的品項上。"""
    order = api.deposit_paid()
    if terms is not None:
        for line in order.quote.items:
            line.surcharge_threshold_g = terms.get("threshold", 1000)
            line.surcharge_currency = terms.get("currency", FreightCurrency.TWD)
            line.surcharge_rate = Decimal(str(terms.get("rate", 200)))
            line.surcharge_note = "超過 1 kg 依實際重量補收運費"
        api.db.commit()
    order_service.update_logistics(api.db, api.seller, order.id, logistics)
    return order_service.load_order(api.db, order.id)


def _put_weight(client, order, grams, **extra):
    item_id = order.items[0].id
    return client.put(
        f"/api/orders/{order.id}/items/{item_id}/actual-weight",
        json={"actual_weight_g": grams, **extra},
    )


TERMS = {"threshold": 1000, "currency": FreightCurrency.TWD, "rate": 200}


# ─────────────────────────── 實際重量 ───────────────────────────


def test_weight_only_after_kr_received(api):
    order = _order(api, logistics=L.PURCHASED)
    client = api.client("admin")
    detail = client.get("/api/orders").json()[0]
    assert detail["items"][0]["can_record_weight"] is False
    assert "韓國倉" in detail["items"][0]["record_weight_reason"]

    res = _put_weight(client, order, 500)
    assert res.status_code == 409


def test_customer_cannot_record_weight(api):
    order = _order(api)
    assert _put_weight(api.client("customer1"), order, 500).status_code == 403


def test_weight_range_is_checked(api):
    order = _order(api)
    client = api.client("admin")
    assert _put_weight(client, order, 0).status_code == 422
    assert _put_weight(client, order, 100_001).status_code == 422


def test_weight_without_terms_creates_no_charge(api):
    order = _order(api)
    res = _put_weight(api.client("admin"), order, 99_000)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["items"][0]["actual_weight_g"] == 99_000
    assert body["items"][0]["surcharge_terms"] is None
    assert body["charges"] == [] and body["surcharge_blockers"] == []
    assert body["history"][-1]["kind"] == "weight"
    assert body["history"][-1]["to_status"] == "99000"


def test_update_variant_writes_measured_weight_per_unit(api):
    order = order_service.create_draft_order(
        api.db, api.an, [pricing_service.LineInput(api.v[0][0], 2)]
    )
    order_service.confirm_order(api.db, api.an, order.id)
    order_service.accept_order(api.db, api.seller, order.id)
    proof = payment_service.submit_proof(
        api.db,
        api.an,
        order.id,
        amount_twd=order.deposit_twd,
        account_last5="12345",
        file_path="x.png",
    )
    payment_service.approve_proof(api.db, api.seller, proof.id)
    order_service.update_logistics(api.db, api.seller, order.id, L.KR_RECEIVED)
    order = order_service.load_order(api.db, order.id)

    res = _put_weight(api.client("admin"), order, 701, update_variant=True)
    assert res.status_code == 200, res.text
    api.db.expire_all()
    variant = api.db.get(ProductVariant, api.v[0][0])
    assert variant.weight_g == 351  # 701 g ÷ 2 件，四捨五入
    assert variant.weight_type == WeightType.MEASURED
    assert variant.weight_source == f"訂單 #{order.id} 實際秤重"
    assert variant.weight_confirmed_by == api.seller.id


# ─────────────────────────── 補款：建議、作廢 ───────────────────────────


def test_over_threshold_proposes_charge_hidden_from_customer(api):
    order = _order(api, terms=TERMS)
    res = _put_weight(api.client("admin"), order, 1500)
    body = res.json()
    terms = body["items"][0]["surcharge_terms"]
    assert terms["threshold_g"] == 1000 * order.items[0].qty
    [charge] = body["charges"]
    assert charge["status"] == "proposed" and charge["can_decide"] is True
    excess = 1500 - 1000 * order.items[0].qty
    assert charge["amount_twd"] == -(-excess * 200 // 10_000) * 10
    assert charge["basis"]["actual_weight_g"] == 1500
    # 還沒確認，取貨付款不變
    assert body["payment"]["surcharge_twd"] == 0
    assert body["surcharge_blockers"] and "還沒確認" in body["surcharge_blockers"][0]

    mine = api.client("customer1").get("/api/orders/me").json()[0]
    assert mine["charges"] == []  # 待確認是管理者內部的步驟
    assert mine["items"][0]["surcharge_terms"]["threshold_per_unit_g"] == 1000
    assert "divisor" not in str(mine["charges"]) and "basis" not in str(mine)


def test_changing_weight_cancels_old_proposal(api):
    order = _order(api, terms=TERMS)
    client = api.client("admin")
    _put_weight(client, order, 1500)
    body = _put_weight(client, order, 1800).json()
    assert [c["status"] for c in body["charges"]] == ["cancelled", "proposed"]
    body = _put_weight(client, order, 900).json()  # 沒超過門檻
    assert [c["status"] for c in body["charges"]] == ["cancelled", "cancelled"]
    assert body["surcharge_blockers"] == []


def test_krw_rate_uses_locked_quote_divisor(api):
    order = _order(api, terms={"threshold": 1000, "currency": FreightCurrency.KRW, "rate": 6880})
    locked = order.quote.divisor.value
    # 鎖價之後除數改了，補款仍用鎖價報價的除數（顧客同意時的條件）
    fx_service.confirm_divisor(api.db, api.seller, locked + Decimal("3"), "測試")
    [charge] = _put_weight(api.client("admin"), order, 3000).json()["charges"]
    expected = pricing_service.calculate_overweight_surcharge(
        threshold_per_unit_g=1000,
        qty=order.items[0].qty,
        actual_weight_g=3000,
        currency=FreightCurrency.KRW,
        rate=6880,
        divisor=locked,
    )
    assert charge["amount_twd"] == expected.amount_twd > 0
    assert Decimal(charge["basis"]["divisor"]) == locked


# ─────────────────────────── 補款：確認、不收 ───────────────────────────


def test_confirm_adds_to_cod_and_notifies(api):
    order = _order(api, terms=TERMS)
    client = api.client("admin")
    [proposed] = _put_weight(client, order, 1500).json()["charges"]
    before = client.get("/api/orders").json()[0]["payment"]["cod_twd"]

    res = client.post(f"/api/order-charges/{proposed['id']}/confirm")
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "confirmed"

    detail = client.get("/api/orders").json()[0]
    assert detail["payment"]["surcharge_twd"] == proposed["amount_twd"]
    assert detail["payment"]["cod_twd"] == before + proposed["amount_twd"]
    assert detail["items"][0]["can_record_weight"] is False  # 已確認就不能改重量
    assert detail["surcharge_blockers"] == []
    assert client.post(f"/api/order-charges/{proposed['id']}/confirm").status_code == 409

    mine = api.client("customer1").get("/api/orders/me").json()[0]
    [charge] = mine["charges"]
    assert (charge["status"], charge["amount_twd"]) == ("confirmed", proposed["amount_twd"])
    assert mine["card"]["payment"]["surcharge_twd"] == proposed["amount_twd"]
    note = api.db.scalars(select(Notification).order_by(Notification.id.desc())).first()
    assert note.user_id == api.an.id and f"NT${proposed['amount_twd']}" in note.message


def test_waive_requires_reason_and_restores_cod(api):
    order = _order(api, terms=TERMS)
    client = api.client("admin")
    [proposed] = _put_weight(client, order, 1500).json()["charges"]
    client.post(f"/api/order-charges/{proposed['id']}/confirm")
    url = f"/api/order-charges/{proposed['id']}/waive"

    assert client.post(url, json={"reason": ""}).status_code == 422
    assert client.post(url, json={"reason": "   "}).status_code == 422
    res = client.post(url, json={"reason": "老顧客，這次不收"})
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "waived" and res.json()["reason"] == "老顧客，這次不收"

    detail = client.get("/api/orders").json()[0]
    assert detail["payment"]["surcharge_twd"] == 0
    mine = api.client("customer1").get("/api/orders/me").json()[0]
    assert mine["charges"][0]["status"] == "waived"
    assert "老顧客" not in str(mine)  # 不收的原因是內部的
    note = api.db.scalars(select(Notification).order_by(Notification.id.desc())).first()
    assert "不收" in note.message


def test_customer_cannot_decide_or_list_charges(api):
    order = _order(api, terms=TERMS)
    [proposed] = _put_weight(api.client("admin"), order, 1500).json()["charges"]
    customer = api.client("customer1")
    assert customer.post(f"/api/order-charges/{proposed['id']}/confirm").status_code == 403
    waive = customer.post(f"/api/order-charges/{proposed['id']}/waive", json={"reason": "x"})
    assert waive.status_code == 403
    assert customer.get("/api/order-charges").status_code == 403
    assert customer.get("/api/payment-records").status_code == 403


def test_list_charges_by_status(api):
    order = _order(api, terms=TERMS)
    client = api.client("admin")
    _put_weight(client, order, 1500)
    _put_weight(client, order, 1600)
    assert [c["status"] for c in client.get("/api/order-charges").json()] == [
        "proposed",
        "cancelled",
    ]
    pending = client.get("/api/order-charges", params={"status": "proposed"}).json()
    assert len(pending) == 1 and pending[0]["order_id"] == order.id
    assert client.get("/api/order-charges/999/confirm").status_code == 405
    assert client.post("/api/order-charges/999/confirm").status_code == 404


# ─────────────────────────── 7-ELEVEN 寄出前的檢查 ───────────────────────────


def test_cannot_ship_711_before_surcharge_decided(api):
    order = _order(api, terms=TERMS)
    client = api.client("admin")
    ship = {"to_status": "shipped_711"}

    res = client.patch(f"/api/orders/{order.id}/logistics", json=ship)
    assert res.status_code == 409 and "還沒記錄實際重量" in res.json()["message"]
    assert "shipped_711" not in client.get("/api/orders").json()[0]["allowed_logistics"]

    [proposed] = _put_weight(client, order, 1500).json()["charges"]
    res = client.patch(f"/api/orders/{order.id}/logistics", json=ship)
    assert res.status_code == 409 and "還沒確認" in res.json()["message"]

    client.post(f"/api/order-charges/{proposed['id']}/confirm")
    res = client.patch(f"/api/orders/{order.id}/logistics", json=ship)
    assert res.status_code == 200, res.text

    # 寄出後代收金額已定：不能改成不收，也不能再改重量
    after = client.post(f"/api/order-charges/{proposed['id']}/waive", json={"reason": "x"})
    assert after.status_code == 409
    assert res.json()["charges"][0]["can_decide"] is False
    assert _put_weight(client, order, 900).status_code == 409


def test_items_without_terms_do_not_block_711(api):
    order = _order(api)
    res = api.client("admin").patch(
        f"/api/orders/{order.id}/logistics", json={"to_status": "shipped_711"}
    )
    assert res.status_code == 200, res.text


# ─────────────────────────── 尾款與補款分開記錄 ───────────────────────────


def test_balance_and_surcharge_recorded_separately(api):
    order = _order(api, terms=TERMS)
    client = api.client("admin")
    [proposed] = _put_weight(client, order, 1500).json()["charges"]
    client.post(f"/api/order-charges/{proposed['id']}/confirm")
    client.patch(f"/api/orders/{order.id}/logistics", json={"to_status": "at_store"})
    cod = client.get("/api/orders").json()[0]["payment"]["cod_twd"]

    paid = client.post(f"/api/orders/{order.id}/payments")
    assert paid.status_code == 200, paid.text

    records = api.db.scalars(
        select(PaymentRecord).where(PaymentRecord.order_id == order.id).order_by(PaymentRecord.id)
    ).all()
    assert [r.kind for r in records] == ["deposit", "balance", "surcharge"]
    assert records[1].amount_twd + records[2].amount_twd == cod
    assert records[2].charge_id == proposed["id"]

    listed = client.get("/api/payment-records", params={"kind": "surcharge"}).json()
    assert [(r["order_id"], r["amount_twd"]) for r in listed] == [
        (order.id, proposed["amount_twd"])
    ]
    assert listed[0]["customer_name"] == api.an.name
    assert len(client.get("/api/payment-records").json()) == 3
    assert client.get("/api/payment-records", params={"month": "2000-01"}).json() == []
    assert client.get("/api/payment-records", params={"month": "bad"}).status_code == 422
