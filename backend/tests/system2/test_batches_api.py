"""集運批次與實際成本（docs/11 第 4 節）：建立、寄出、結算、分攤、實際毛利。"""

from decimal import Decimal

from app.models.system2 import ShippingBatch
from app.schemas.system2.enums import BatchStatus, LogisticsStatus, OrderStatus
from app.services.system2 import batch_service, charge_service, order_service
from app.services.system2.pricing_service import LineInput

L = LogisticsStatus


def _at_warehouse(api, *, grams: int | None = 700, qty: int = 1, customer=None):
    """已付訂金、韓國倉已收貨的訂單；grams 不是 None 就記錄每個品項的實際重量。"""
    customer = customer or api.an
    order = order_service.create_draft_order(api.db, customer, [LineInput(api.v[0][0], qty)])
    order_service.confirm_order(api.db, customer, order.id)
    order = order_service.accept_order(api.db, api.seller, order.id)
    from app.services.system2 import payment_service

    proof = payment_service.submit_proof(
        api.db,
        customer,
        order.id,
        amount_twd=order.deposit_twd,
        account_last5="12345",
        file_path="x.png",
    )
    payment_service.approve_proof(api.db, api.seller, proof.id)
    order_service.update_logistics(api.db, api.seller, order.id, L.KR_RECEIVED)
    order = order_service.load_order(api.db, order.id)
    if grams is not None:
        for item in order.items:
            charge_service.record_actual_weight(api.db, api.seller, order.id, item.id, grams)
    return order_service.load_order(api.db, order.id)


# ─────────────────────────── 純函式 ───────────────────────────


def test_chargeable_kg_rounds_up_with_minimum():
    assert batch_service.chargeable_kg(0) == 1
    assert batch_service.chargeable_kg(300) == 1
    assert batch_service.chargeable_kg(1000) == 1
    assert batch_service.chargeable_kg(1001) == 2
    assert batch_service.chargeable_kg(2400) == 3


def test_allocation_sums_to_bill_and_remainder_goes_to_heaviest():
    shares = batch_service.allocate(10_000, [300, 300, 400])
    assert sum(shares) == 10_000
    assert shares == [3000, 3000, 4000]
    shares = batch_service.allocate(10_001, [1, 1, 1])
    assert sum(shares) == 10_001
    shares = batch_service.allocate(100, [333, 333, 334])
    assert sum(shares) == 100
    assert shares[2] == max(shares)


# ─────────────────────────── 建立、加減訂單 ───────────────────────────


def test_create_batch_moves_orders_to_awaiting_consolidation(api):
    a = _at_warehouse(api)
    b = _at_warehouse(api)
    admin = api.client("admin")
    assert next(o for o in admin.get("/api/orders").json() if o["id"] == a.id)["can_join_batch"]

    res = admin.post("/api/batches", json={"order_ids": [a.id, b.id], "note": "12 月第一批"})
    assert res.status_code == 201, res.text
    batch = res.json()
    assert batch["status"] == "open"
    assert [o["id"] for o in batch["orders"]] == [a.id, b.id]
    assert all(o["logistics_status"] == "awaiting_consolidation" for o in batch["orders"])
    assert batch["can_ship"] is True
    assert batch["total_weight_g"] == 1400
    assert batch["chargeable_kg"] == 2

    # 同一筆訂單不能在兩個批次
    res = admin.post("/api/batches", json={"order_ids": [a.id]})
    assert res.status_code == 409
    assert (
        next(o for o in admin.get("/api/orders").json() if o["id"] == a.id)["batch_id"]
        == (batch["id"])
    )


def test_create_batch_is_all_or_nothing(api):
    ok = _at_warehouse(api)
    not_ready = api.deposit_paid()  # 還沒採購
    res = api.client("admin").post("/api/batches", json={"order_ids": [ok.id, not_ready.id]})
    assert res.status_code == 409
    assert f"#{not_ready.id}" in res.text
    api.db.expire_all()
    assert api.db.query(ShippingBatch).count() == 0
    assert order_service.load_order(api.db, ok.id).batch_id is None


def test_add_and_remove_orders_only_while_open(api):
    a = _at_warehouse(api)
    b = _at_warehouse(api)
    admin = api.client("admin")
    batch = admin.post("/api/batches", json={"order_ids": [a.id]}).json()
    res = admin.post(f"/api/batches/{batch['id']}/orders", json={"order_ids": [b.id]})
    assert res.status_code == 200, res.text
    assert len(res.json()["orders"]) == 2
    res = admin.delete(f"/api/batches/{batch['id']}/orders/{b.id}")
    assert res.status_code == 200
    assert [o["id"] for o in res.json()["orders"]] == [a.id]

    admin.post(f"/api/batches/{batch['id']}/ship")
    res = admin.post(f"/api/batches/{batch['id']}/orders", json={"order_ids": [b.id]})
    assert res.status_code == 409


def test_customer_cannot_use_batches(api):
    customer = api.client("customer1")
    assert customer.get("/api/batches").status_code == 403
    assert customer.post("/api/batches", json={"order_ids": [1]}).status_code == 403


# ─────────────────────────── 寄出 ───────────────────────────


def test_ship_requires_actual_weight_for_every_item(api):
    a = _at_warehouse(api)
    b = _at_warehouse(api, grams=None)
    admin = api.client("admin")
    batch = admin.post("/api/batches", json={"order_ids": [a.id, b.id]}).json()
    assert batch["can_ship"] is False
    assert any(f"#{b.id}" in x for x in batch["ship_blockers"])
    assert batch["chargeable_kg"] is None

    res = admin.post(f"/api/batches/{batch['id']}/ship")
    assert res.status_code == 409
    api.db.expire_all()
    assert order_service.load_order(api.db, a.id).logistics_status == L.AWAITING_CONSOLIDATION


def test_ship_moves_whole_batch_and_single_update_is_blocked(api):
    a = _at_warehouse(api)
    b = _at_warehouse(api)
    admin = api.client("admin")
    batch = admin.post("/api/batches", json={"order_ids": [a.id, b.id]}).json()

    # 批次還沒寄出：單筆不能改成已寄往台灣
    res = admin.patch(f"/api/orders/{a.id}/logistics", json={"to_status": "shipped_tw"})
    assert res.status_code == 409
    assert "批次" in res.text

    res = admin.post(f"/api/batches/{batch['id']}/ship", json={"note": "EMS 單號 X"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "shipped"
    assert body["can_settle"] is True
    assert all(o["logistics_status"] == "shipped_tw" for o in body["orders"])
    assert body["total_weight_g"] == 1400


# ─────────────────────────── 結算 ───────────────────────────


def _shipped(api, grams=(700, 1100)):
    orders = [_at_warehouse(api, grams=g) for g in grams]
    admin = api.client("admin")
    batch = admin.post("/api/batches", json={"order_ids": [o.id for o in orders]}).json()
    admin.post(f"/api/batches/{batch['id']}/ship")
    return admin, batch["id"], orders


def test_settlement_preview_expected_bill(api):
    admin, batch_id, orders = _shipped(api)
    res = admin.get(f"/api/batches/{batch_id}/settlement-preview")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["total_weight_g"] == 1800
    assert body["chargeable_kg"] == 2  # 1.8 kg 無條件進位
    rate = Decimal(orders[0].quote.items[0].shipping_krw_per_kg)
    assert body["expected_cost_krw"] == int(rate * 2)
    assert body["difference_krw"] == 0
    assert sum(a["cost_krw"] for a in body["allocations"]) == body["expected_cost_krw"]


def test_settle_with_different_bill_needs_acceptance_and_reason(api):
    admin, batch_id, orders = _shipped(api)
    expected = admin.get(f"/api/batches/{batch_id}/settlement-preview").json()
    bill = expected["expected_cost_krw"] + 1234

    res = admin.post(
        f"/api/batches/{batch_id}/settle", json={"billed_kg": 2, "actual_cost_krw": bill}
    )
    assert res.status_code == 422
    assert "以帳單為準" in res.text
    res = admin.post(
        f"/api/batches/{batch_id}/settle",
        json={"billed_kg": 2, "actual_cost_krw": bill, "accept_difference": True},
    )
    assert res.status_code == 422  # 沒寫原因

    res = admin.post(
        f"/api/batches/{batch_id}/settle",
        json={
            "billed_kg": 2,
            "actual_cost_krw": bill,
            "accept_difference": True,
            "reason": "集運商加收燃油附加費",
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "settled"
    assert body["actual_cost_krw"] == bill
    assert body["bill_reason"] == "集運商加收燃油附加費"
    allocations = body["allocations"]
    assert sum(a["cost_krw"] for a in allocations) == bill
    # 照重量比例：1100 g 的分得比 700 g 多；台幣用各訂單鎖價時的除數
    by_order = {a["order_id"]: a for a in allocations}
    assert by_order[orders[1].id]["cost_krw"] > by_order[orders[0].id]["cost_krw"]
    for order in orders:
        divisor = Decimal(order.quote.divisor.value)
        line = by_order[order.id]
        assert Decimal(line["divisor"]) == divisor
        assert Decimal(line["cost_twd"]) == (Decimal(line["cost_krw"]) / divisor).quantize(
            Decimal("0.01")
        )

    # 結算後鎖住：不能再結算、不能改重量
    res = admin.post(
        f"/api/batches/{batch_id}/settle", json={"billed_kg": 2, "actual_cost_krw": bill}
    )
    assert res.status_code == 409
    seller_order = next(o for o in admin.get("/api/orders").json() if o["id"] == orders[0].id)
    assert seller_order["items"][0]["can_record_weight"] is False
    assert "已結算" in seller_order["items"][0]["record_weight_reason"]


def test_correct_settlement_requires_reason_and_keeps_history(api):
    admin, batch_id, _ = _shipped(api)
    expected = admin.get(f"/api/batches/{batch_id}/settlement-preview").json()
    admin.post(
        f"/api/batches/{batch_id}/settle",
        json={"billed_kg": 2, "actual_cost_krw": expected["expected_cost_krw"]},
    )
    res = admin.post(
        f"/api/batches/{batch_id}/correct", json={"billed_kg": 2, "actual_cost_krw": 20000}
    )
    assert res.status_code == 422
    res = admin.post(
        f"/api/batches/{batch_id}/correct",
        json={"billed_kg": 2, "actual_cost_krw": 20000, "reason": "帳單金額填錯"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["actual_cost_krw"] == 20000
    assert sum(a["cost_krw"] for a in body["allocations"]) == 20000
    assert [s["actual_cost_krw"] for s in body["settlements"]] == [
        expected["expected_cost_krw"],
        20000,
    ]


# ─────────────────────────── 實際成本與毛利 ───────────────────────────


def test_actual_cost_uses_purchase_price_and_allocated_freight(api):
    order = api.deposit_paid()
    item = order.items[0]
    quoted_krw = item.unit_price_krw
    admin = api.client("admin")
    res = admin.patch(
        f"/api/orders/{order.id}/logistics",
        json={
            "to_status": "purchased",
            "purchase_prices": [{"item_id": item.id, "unit_price_krw": quoted_krw - 1000}],
        },
    )
    assert res.status_code == 200, res.text
    assert res.json()["items"][0]["actual_unit_price_krw"] == quoted_krw - 1000

    # 實際採購價只在改成已採購時填
    res = admin.patch(
        f"/api/orders/{order.id}/logistics",
        json={
            "to_status": "kr_received",
            "purchase_prices": [{"item_id": item.id, "unit_price_krw": 1}],
        },
    )
    assert res.status_code == 422

    admin.patch(f"/api/orders/{order.id}/logistics", json={"to_status": "kr_received"})
    api.db.expire_all()  # 物流是用 API（另一個 session）改的
    charge_service.record_actual_weight(api.db, api.seller, order.id, item.id, 500)
    batch = admin.post("/api/batches", json={"order_ids": [order.id]}).json()
    assert next(o for o in admin.get("/api/orders").json() if o["id"] == order.id)["actual"] is None
    admin.post(f"/api/batches/{batch['id']}/ship")
    admin.post(
        f"/api/batches/{batch['id']}/settle",
        json={"billed_kg": 1, "actual_cost_krw": 5000, "accept_difference": True, "reason": "帳單"},
    )

    api.db.expire_all()
    loaded = order_service.load_order(api.db, order.id)
    divisor = Decimal(loaded.quote.divisor.value)
    terms = batch_service.line_terms(api.db, loaded, loaded.items[0])
    expected_cost = (
        Decimal(loaded.quote.cost_twd)
        - terms.quoted_purchase_twd
        - terms.quoted_freight_twd
        + Decimal(quoted_krw - 1000) * item.qty / divisor
        + (Decimal(5000) / divisor).quantize(Decimal("0.01"))
    )
    actual = next(o for o in admin.get("/api/orders").json() if o["id"] == order.id)["actual"]
    assert actual["cost_twd"] == int(expected_cost.to_integral_value())
    assert actual["gross_profit_twd"] == loaded.price_twd - actual["cost_twd"]
    assert actual["purchase_diff_twd"] < 0  # 買得比報價便宜

    # 總覽：已結算的訂單有實際毛利
    revenue = admin.get("/api/dashboard/revenue").json()["months"][0]
    assert revenue["settled_count"] == 1
    assert revenue["settled_actual_profit_twd"] == actual["gross_profit_twd"]
    assert revenue["settled_estimated_profit_twd"] == loaded.quote.price_twd - (
        loaded.quote.cost_twd
    )


def test_dashboard_counts_unsettled_batches(api):
    admin, batch_id, _ = _shipped(api)
    assert admin.get("/api/dashboard/todo").json()["unsettled_batches"] == 1
    expected = admin.get(f"/api/batches/{batch_id}/settlement-preview").json()
    admin.post(
        f"/api/batches/{batch_id}/settle",
        json={"billed_kg": 2, "actual_cost_krw": expected["expected_cost_krw"]},
    )
    assert admin.get("/api/dashboard/todo").json()["unsettled_batches"] == 0
    assert api.db.get(ShippingBatch, batch_id).status == BatchStatus.SETTLED
    assert order_service.load_order(api.db, _[0].id).status == OrderStatus.PROCESSING
