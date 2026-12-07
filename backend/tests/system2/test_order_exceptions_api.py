"""例外處理（docs/11 第 3 節）：缺貨取消、退款、部分缺貨、未取貨退回。"""

from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

from app.models.system2 import ProductVariant
from app.schemas.system2.enums import (
    AdjustmentStatus,
    LogisticsStatus,
    OrderStatus,
    PaymentKind,
    PaymentStatus,
    StockStatus,
)
from app.services.system2 import exception_service, order_service, payment_service
from app.services.system2.exception_service import Removal
from app.services.system2.pricing_service import LineInput

S = OrderStatus
P = PaymentStatus
L = LogisticsStatus


def _two_line_paid(api, qty_a: int = 2, qty_b: int = 1):
    """兩個品項、已付訂金的訂單。"""
    order = order_service.create_draft_order(
        api.db, api.an, [LineInput(api.v[0][0], qty_a), LineInput(api.v[1][0], qty_b)]
    )
    order_service.confirm_order(api.db, api.an, order.id)
    order = order_service.accept_order(api.db, api.seller, order.id)
    proof = payment_service.submit_proof(
        api.db,
        api.an,
        order.id,
        amount_twd=order.deposit_twd,
        account_last5="12345",
        file_path="x.png",
    )
    payment_service.approve_proof(api.db, api.seller, proof.id)
    return order_service.load_order(api.db, order.id)


def _seller_view(api, order_id: int) -> dict:
    orders = api.client("admin").get("/api/orders").json()
    return next(o for o in orders if o["id"] == order_id)


def _customer_view(api, order_id: int, username: str = "customer1") -> dict:
    orders = api.client(username).get("/api/orders/me").json()
    return next(o for o in orders if o["id"] == order_id)


# ─────────────────────────── 缺貨取消與退款 ───────────────────────────


def test_seller_cancel_paid_order_creates_full_refund(api):
    order = api.deposit_paid()
    admin = api.client("admin")
    assert _seller_view(api, order.id)["can_seller_cancel"] is True

    res = admin.post(
        f"/api/orders/{order.id}/seller-cancel",
        json={
            "reason": "韓國官網斷貨",
            "shortage_variant_ids": [api.v[0][0]],
            "mark_out_of_stock": True,
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "cancelled"
    assert body["payment_status"] == "refund_pending"
    assert body["refund_due_twd"] == order.deposit_twd
    assert body["can_record_refund"] is True

    api.db.expire_all()
    assert api.db.get(ProductVariant, api.v[0][0]).stock_status == StockStatus.OUT_OF_STOCK

    # 金額由系統帶入：請求裡多帶金額會被拒絕
    res = admin.post(
        f"/api/orders/{order.id}/refund", json={"account_last5": "54321", "amount_twd": 1}
    )
    assert res.status_code == 422

    res = admin.post(f"/api/orders/{order.id}/refund", json={"account_last5": "54321"})
    assert res.status_code == 200, res.text
    assert res.json()["kind"] == "refund"
    assert res.json()["amount_twd"] == order.deposit_twd

    view = _seller_view(api, order.id)
    assert view["payment_status"] == "refunded"
    assert view["refund_due_twd"] == 0
    assert view["can_record_refund"] is False
    assert _customer_view(api, order.id)["refund_due_twd"] == 0

    # 退過了不能再退
    res = admin.post(f"/api/orders/{order.id}/refund", json={"account_last5": "54321"})
    assert res.status_code == 409


def test_seller_cancel_unpaid_order_has_no_refund(api):
    order = api.accepted()
    order = exception_service.seller_cancel(api.db, api.seller, order.id, "缺貨")
    assert order.status == S.CANCELLED
    assert order.refund_due_twd == 0
    assert order.payment_status == P.UNPAID


def test_cannot_seller_cancel_after_purchase(api):
    order = api.deposit_paid()
    order_service.update_logistics(api.db, api.seller, order.id, L.PURCHASED)
    order = order_service.load_order(api.db, order.id)
    assert order.status == S.PROCESSING
    res = api.client("admin").post(f"/api/orders/{order.id}/seller-cancel", json={"reason": "x"})
    assert res.status_code == 409
    assert _seller_view(api, order.id)["can_seller_cancel"] is False


def test_customer_cannot_use_seller_exception_routes(api):
    order = api.deposit_paid()
    customer = api.client("customer1")
    assert (
        customer.post(f"/api/orders/{order.id}/seller-cancel", json={"reason": "x"}).status_code
        == 403
    )
    assert (
        customer.post(f"/api/orders/{order.id}/refund", json={"account_last5": "12345"}).status_code
        == 403
    )
    assert customer.post(f"/api/orders/{order.id}/unclaimed", json={"note": "x"}).status_code == 403


# ─────────────────────────── 部分缺貨 ───────────────────────────


def test_partial_adjustment_uses_locked_snapshot(api):
    order = _two_line_paid(api)
    admin = api.client("admin")
    removal = {"variant_id": api.v[1][0], "qty": 1}

    preview = admin.post(
        f"/api/orders/{order.id}/adjustments:preview", json={"removals": [removal]}
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    expected = exception_service.removal_value(api.db, order, [Removal(api.v[1][0], 1)])
    new_price = int(
        ((Decimal(order.price_twd) - expected) / 10).to_integral_value(rounding=ROUND_CEILING) * 10
    )
    assert body["before"]["price_twd"] == order.price_twd
    assert body["after"]["price_twd"] == new_price
    assert body["after"]["price_twd"] % 10 == 0
    assert body["removals"][0]["qty"] == 1

    # 換匯除數變了也不影響（用鎖價時的快照）
    api.make_divisor_stale()
    again = admin.post(
        f"/api/orders/{order.id}/adjustments:preview", json={"removals": [removal]}
    ).json()
    assert again["after"]["price_twd"] == new_price

    # 送出要填原因
    res = admin.post(f"/api/orders/{order.id}/adjustments", json={"removals": [removal]})
    assert res.status_code == 422
    res = admin.post(
        f"/api/orders/{order.id}/adjustments",
        json={"removals": [removal], "reason": "第二項斷貨"},
    )
    assert res.status_code == 200, res.text
    seller = res.json()
    assert seller["can_adjust"] is False  # 已經有一筆在等顧客
    assert seller["adjustments"][0]["status"] == "proposed"

    # 有修改在等顧客時，不能更新物流
    res = admin.patch(f"/api/orders/{order.id}/logistics", json={"to_status": "purchased"})
    assert res.status_code == 409

    adjustment_id = seller["adjustments"][0]["id"]
    # 管理者不能代替顧客接受
    res = admin.post(f"/api/orders/{order.id}/adjustments/{adjustment_id}/accept")
    assert res.status_code == 403
    # 別的顧客也不行
    res = api.client("customer2").post(f"/api/orders/{order.id}/adjustments/{adjustment_id}/accept")
    assert res.status_code in (403, 404)

    res = api.client("customer1").post(f"/api/orders/{order.id}/adjustments/{adjustment_id}/accept")
    assert res.status_code == 200, res.text
    customer = res.json()
    assert customer["adjustments"][0]["status"] == "accepted"
    assert customer["status"] == "confirmed"

    api.db.expire_all()
    order = order_service.load_order(api.db, order.id)
    assert [i.variant_id for i in order.items] == [api.v[0][0]]
    assert order.quote_snapshot["adjusted_by"] == adjustment_id
    assert order.quote.price_twd == new_price
    assert order.refund_due_twd == max(order_service.deposit_received(order) - new_price, 0)


def test_adjustment_updates_internal_cost_and_margin(api):
    order = _two_line_paid(api)
    old_cost = order.quote.cost_twd
    lost = exception_service.removal_cost(api.db, order, [Removal(api.v[1][0], 1)])
    adjustment = exception_service.propose_adjustment(
        api.db, api.seller, order.id, [Removal(api.v[1][0], 1)], "斷貨"
    )
    order = exception_service.accept_adjustment(api.db, api.an, order.id, adjustment.id)
    expected = int((Decimal(old_cost) - lost).to_integral_value(rounding=ROUND_HALF_UP))
    assert order.quote.cost_twd == expected
    assert order.quote.actual_margin == (1 - (Decimal(old_cost) - lost) / order.price_twd).quantize(
        Decimal("0.0001")
    )


def test_adjustment_refunds_deposit_above_new_price(api):
    # 第二項數量多：拿掉後新售價可能低於已付訂金，差額要退
    order = _two_line_paid(api, qty_a=1, qty_b=9)
    adjustment = exception_service.propose_adjustment(
        api.db, api.seller, order.id, [Removal(api.v[1][0], 9)], "斷貨"
    )
    order = exception_service.accept_adjustment(api.db, api.an, order.id, adjustment.id)
    received = order_service.deposit_received(order)
    assert order.refund_due_twd == max(received - order.price_twd, 0)
    if order.refund_due_twd:
        record = exception_service.record_refund(api.db, api.seller, order.id, "11111")
        order = order_service.load_order(api.db, order.id)
        assert record.kind == PaymentKind.REFUND
        assert order.status == S.CONFIRMED
        assert order.payment_status == P.DEPOSIT_PAID  # 退差額不改付款狀態
        assert order_service.deposit_received(order) == order.price_twd


def test_decline_adjustment_cancels_with_full_refund(api):
    order = _two_line_paid(api)
    adjustment = exception_service.propose_adjustment(
        api.db, api.seller, order.id, [Removal(api.v[1][0], 1)], "斷貨"
    )
    res = api.client("customer1").post(
        f"/api/orders/{order.id}/adjustments/{adjustment.id}/decline"
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "cancelled"
    assert body["payment_status"] == "refund_pending"
    assert body["refund_due_twd"] == order.deposit_twd
    assert body["adjustments"][0]["status"] == "declined"


def test_withdraw_adjustment(api):
    order = _two_line_paid(api)
    adjustment = exception_service.propose_adjustment(
        api.db, api.seller, order.id, [Removal(api.v[1][0], 1)], "斷貨"
    )
    res = api.client("admin").post(f"/api/orders/{order.id}/adjustments/{adjustment.id}/withdraw")
    assert res.status_code == 200, res.text
    assert res.json()["adjustments"][0]["status"] == "withdrawn"
    assert res.json()["can_adjust"] is True
    # 撤回後顧客不能再接受
    res = api.client("customer1").post(f"/api/orders/{order.id}/adjustments/{adjustment.id}/accept")
    assert res.status_code == 409


def test_adjustment_rejects_removing_everything(api):
    order = _two_line_paid(api)
    res = api.client("admin").post(
        f"/api/orders/{order.id}/adjustments:preview",
        json={
            "removals": [
                {"variant_id": api.v[0][0], "qty": 2},
                {"variant_id": api.v[1][0], "qty": 1},
            ]
        },
    )
    assert res.status_code == 422
    assert "缺貨取消" in res.text

    res = api.client("admin").post(
        f"/api/orders/{order.id}/adjustments:preview",
        json={"removals": [{"variant_id": api.v[1][0], "qty": 5}]},
    )
    assert res.status_code == 422


def test_seller_cancel_withdraws_pending_adjustment(api):
    order = _two_line_paid(api)
    adjustment = exception_service.propose_adjustment(
        api.db, api.seller, order.id, [Removal(api.v[1][0], 1)], "斷貨"
    )
    order = exception_service.seller_cancel(api.db, api.seller, order.id, "全部斷貨")
    assert order.status == S.CANCELLED
    status = next(a.status for a in order.adjustments if a.id == adjustment.id)
    assert status == AdjustmentStatus.WITHDRAWN


# ─────────────────────────── 未取貨退回 ───────────────────────────


def _at_store(api):
    order = api.deposit_paid()
    for status in order_service.LOGISTICS_FLOW[1:]:
        order = order_service.update_logistics(api.db, api.seller, order.id, status)
        if status == L.AT_STORE:
            break
    return order_service.load_order(api.db, order.id)


def test_unclaimed_cancels_and_keeps_deposit(api):
    order = _at_store(api)
    assert order.logistics_status == L.AT_STORE
    assert _seller_view(api, order.id)["can_mark_unclaimed"] is True

    res = api.client("admin").post(f"/api/orders/{order.id}/unclaimed", json={"note": "逾期未取"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "cancelled"
    assert body["logistics_status"] == "returned_unclaimed"
    assert body["payment_status"] == "deposit_paid"
    assert body["refund_due_twd"] == 0


def test_unclaimed_requires_at_store_and_unpaid_balance(api):
    order = api.deposit_paid()
    res = api.client("admin").post(f"/api/orders/{order.id}/unclaimed", json={"note": "x"})
    assert res.status_code == 409

    order = _at_store(api)
    payment_service.record_balance(api.db, api.seller, order.id)
    res = api.client("admin").post(f"/api/orders/{order.id}/unclaimed", json={"note": "x"})
    assert res.status_code == 409


def test_returned_unclaimed_not_reachable_by_logistics_update(api):
    order = _at_store(api)
    res = api.client("admin").patch(
        f"/api/orders/{order.id}/logistics", json={"to_status": "returned_unclaimed"}
    )
    assert res.status_code == 409
