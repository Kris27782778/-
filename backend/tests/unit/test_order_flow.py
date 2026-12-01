"""訂單狀態流程（憲法第四條第 4 款：照固定流程，禁止跳關或倒退）。"""

from decimal import Decimal

import pytest

from app.models.system2 import Notification
from app.schemas.system2.enums import OrderStatus, PaymentStatus, QuoteStatus
from app.services.system2 import fx_service, order_service, payment_service
from app.services.system2.errors import (
    CannotQuote,
    InvalidTransition,
    PermissionDenied,
    PriceChanged,
    ValidationFailed,
)
from app.services.system2.order_service import can_transition
from app.services.system2.pricing_service import LineInput

S = OrderStatus


def _kinds(world, order_id):
    return [n.kind for n in world.db.query(Notification).filter_by(order_id=order_id)]


# ─────────────────────────── 狀態圖 ───────────────────────────


@pytest.mark.parametrize(
    ("src", "dst"),
    [
        (S.DRAFT, S.PENDING_REVIEW),
        (S.PENDING_REVIEW, S.ACCEPTED),
        (S.PENDING_REVIEW, S.REJECTED),
        (S.REJECTED, S.PENDING_REVIEW),
        (S.ACCEPTED, S.ORDERED),
        (S.ACCEPTED, S.CANCELLED),
        (S.SHIPPED_TW, S.ARRIVED),
    ],
)
def test_allowed_transitions(src, dst):
    assert can_transition(src, dst)


@pytest.mark.parametrize(
    ("src", "dst"),
    [
        (S.DRAFT, S.ACCEPTED),  # 跳關
        (S.PENDING_REVIEW, S.ORDERED),  # 跳關
        (S.ORDERED, S.ACCEPTED),  # 倒退
        (S.ARRIVED, S.SHIPPED_TW),  # 倒退
        (S.ORDERED, S.CANCELLED),  # 開始採購後不能取消
        (S.CANCELLED, S.PENDING_REVIEW),  # 取消後結束
        (S.REJECTED, S.ACCEPTED),  # 退回要先讓顧客重新確認
    ],
)
def test_forbidden_transitions(src, dst):
    assert not can_transition(src, dst)


# ─────────────────────────── 完整流程 ───────────────────────────


def test_full_happy_path(world):
    order = world.deposit_paid()
    for status in order_service.LOGISTICS_FLOW[1:]:
        order = order_service.update_status(world.db, world.seller, order.id, status)
    payment_service.record_balance(world.db, world.seller, order.id)

    order = order_service.load_order(world.db, order.id)
    assert order.status == S.ARRIVED
    assert order.payment_status == PaymentStatus.PAID
    assert order.quote.status == QuoteStatus.LOCKED
    assert [h.to_status for h in order.history] == [
        S.PENDING_REVIEW,
        S.ACCEPTED,
        *order_service.LOGISTICS_FLOW[1:],
    ]
    assert all(h.changed_by for h in order.history)
    # 每次狀態與付款變更都通知顧客
    kinds = _kinds(world, order.id)
    assert kinds[:5] == [
        "order_confirmed",
        "order_accepted",
        "proof_submitted",
        "proof_approved",
        "order_ordered",
    ]
    assert kinds[-2:] == ["order_arrived", "balance_paid"]
    balance = [p for p in order.payments if p.kind == "balance"][0]
    assert balance.amount_twd == 495 + 38


def test_status_update_cannot_skip(world):
    order = world.deposit_paid()
    with pytest.raises(InvalidTransition):
        order_service.update_status(world.db, world.seller, order.id, S.SHIPPED_TW)


def test_status_update_only_logistics(world):
    order = world.pending()
    for status in (S.ACCEPTED, S.CANCELLED, S.REJECTED):
        with pytest.raises(InvalidTransition):
            order_service.update_status(world.db, world.seller, order.id, status)


def test_cannot_start_purchase_without_deposit(world):
    order = world.accepted()
    with pytest.raises(InvalidTransition, match="還沒付訂金"):
        order_service.update_status(world.db, world.seller, order.id, S.ORDERED)
    payment_service.submit_proof(
        world.db, world.an, order.id, amount_twd=495, account_last5="12345", file_path="x.png"
    )
    with pytest.raises(InvalidTransition, match="訂金待核對"):
        order_service.update_status(world.db, world.seller, order.id, S.ORDERED)


def test_customer_cannot_update_status(world):
    order = world.deposit_paid()
    with pytest.raises(PermissionDenied):
        order_service.update_status(world.db, world.an, order.id, S.ORDERED)


# ─────────────────────────── 接單＝鎖價 ───────────────────────────


def test_accept_locks_price(world):
    order = world.accepted()
    assert order.status == S.ACCEPTED
    assert order.quote.status == QuoteStatus.LOCKED
    assert order.quote.locked_by == world.seller.id
    assert order.price_twd == 990 and order.deposit_twd == 495


def test_accept_requires_today_divisor(world):
    order = world.pending()
    world.make_divisor_stale()
    with pytest.raises(CannotQuote, match="今天還沒確認"):
        order_service.accept_order(world.db, world.seller, order.id)
    fx_service.confirm_divisor(world.db, world.seller, Decimal("38.7"), "Creatrip")
    assert order_service.accept_order(world.db, world.seller, order.id).status == S.ACCEPTED


def test_stale_divisor_still_gives_estimate(world):
    world.make_divisor_stale()
    assert world.draft().price_twd == 990


def test_divisor_change_forces_reject_and_reconfirm(world):
    order = world.pending()
    fx_service.confirm_divisor(world.db, world.seller, Decimal("37.0"), "Creatrip")
    preview = order_service.preview_review(world.db, world.seller, order.id)
    assert preview.price_changed and not preview.can_accept
    with pytest.raises(PriceChanged):
        order_service.accept_order(world.db, world.seller, order.id)

    order_service.reject_order(world.db, world.seller, order.id, "今日匯率變動，價格調整")
    rejected = order_service.load_order(world.db, order.id)
    assert rejected.status == S.REJECTED
    assert rejected.price_twd == preview.calc.price_twd
    assert rejected.quote_snapshot["payment"]["price_twd"] == preview.calc.price_twd

    order_service.reconfirm_order(world.db, world.an, order.id)
    assert order_service.accept_order(world.db, world.seller, order.id).status == S.ACCEPTED


def test_margin_slider_on_single_order(world):
    order = world.pending()
    preview = order_service.preview_review(world.db, world.seller, order.id, "0.15")
    assert preview.calc.price_twd == 960 and preview.price_changed
    with pytest.raises(PriceChanged):
        order_service.accept_order(world.db, world.seller, order.id, margin_override="0.15")

    order_service.reject_order(
        world.db, world.seller, order.id, "老客戶優惠", margin_override="0.15"
    )
    order_service.reconfirm_order(world.db, world.an, order.id)
    # 接單時沿用退回時拉的毛利率
    accepted = order_service.accept_order(world.db, world.seller, order.id)
    assert accepted.price_twd == 960
    assert accepted.margin_override == Decimal("0.15")
    assert accepted.quote.margin_override == Decimal("0.15")


def test_same_price_accepts_even_with_slider(world):
    order = world.pending()
    # 18% 與 17.9% 都會進位到 NT$990，金額沒變就可以直接接單
    accepted = order_service.accept_order(world.db, world.seller, order.id, margin_override="0.179")
    assert accepted.price_twd == 990


# ─────────────────────────── 退回 ───────────────────────────


def test_reject_requires_reason(world):
    order = world.pending()
    with pytest.raises(ValidationFailed, match="原因"):
        order_service.reject_order(world.db, world.seller, order.id, "  ")


def test_reject_can_change_items(world):
    order = world.pending()
    new_items = [LineInput(world.v[0][1], 2)]  # 換成 White、改 2 件
    order_service.reject_order(world.db, world.seller, order.id, "Black 缺貨", items=new_items)
    order = order_service.load_order(world.db, order.id)
    assert [(i.variant_id, i.qty) for i in order.items] == [(world.v[0][1], 2)]
    assert order.reject_reason == "Black 缺貨"
    assert (
        "Black 缺貨" in world.db.query(Notification).filter_by(kind="order_rejected").one().message
    )


def test_reconfirm_only_by_owner_and_clears_reason(world):
    order = world.pending()
    order_service.reject_order(world.db, world.seller, order.id, "規格確認")
    with pytest.raises(PermissionDenied):
        order_service.reconfirm_order(world.db, world.ming, order.id)
    order = order_service.reconfirm_order(world.db, world.an, order.id)
    assert order.status == S.PENDING_REVIEW and order.reject_reason is None


def test_accept_only_pending_review(world):
    order = world.draft()
    with pytest.raises(InvalidTransition):
        order_service.accept_order(world.db, world.seller, order.id)


# ─────────────────────────── 取消 ───────────────────────────


@pytest.mark.parametrize("stage", ["draft", "pending", "accepted"])
def test_customer_can_cancel_before_deposit(world, stage):
    order = getattr(world, stage)()
    order = order_service.cancel_order(world.db, world.an, order.id, "不買了")
    assert order.status == S.CANCELLED
    assert "order_cancelled" in _kinds(world, order.id)


def test_seller_can_cancel_unpaid_accepted_order(world):
    order = world.accepted()
    assert order_service.cancel_order(world.db, world.seller, order.id).status == S.CANCELLED


def test_cannot_cancel_with_pending_proof(world):
    order = world.accepted()
    payment_service.submit_proof(
        world.db, world.an, order.id, amount_twd=495, account_last5="12345", file_path="x.png"
    )
    with pytest.raises(InvalidTransition, match="待核對"):
        order_service.cancel_order(world.db, world.an, order.id)


def test_cannot_cancel_after_deposit(world):
    order = world.deposit_paid()
    with pytest.raises(InvalidTransition, match="已付訂金"):
        order_service.cancel_order(world.db, world.an, order.id)


def test_other_customer_cannot_cancel(world):
    order = world.pending()
    with pytest.raises(PermissionDenied):
        order_service.cancel_order(world.db, world.ming, order.id)


# ─────────────────────────── 顧客與草稿 ───────────────────────────


def test_only_owner_confirms_draft(world):
    order = world.draft()
    with pytest.raises(PermissionDenied):
        order_service.confirm_order(world.db, world.ming, order.id)
    with pytest.raises(PermissionDenied):  # 管理者也不能代替顧客按確認
        order_service.confirm_order(world.db, world.seller, order.id)


def test_confirm_twice_rejected(world):
    order = world.pending()
    with pytest.raises(InvalidTransition):
        order_service.confirm_order(world.db, world.an, order.id)


def test_seller_cannot_create_draft(world):
    with pytest.raises(PermissionDenied):
        order_service.create_draft_order(world.db, world.seller, world.vest())


def test_draft_items_follow_latest_change(world):
    # C14：中途改數量，確認卡照最新內容
    order = world.draft()
    order = order_service.update_draft_items(world.db, world.an, order.id, world.vest(3))
    card = order_service.build_order_confirm_card(order)
    assert card.items[0].qty == 3
    assert card.payment.price_twd == order.price_twd


def test_customers_only_see_own_orders(world):
    mine = world.pending()
    theirs = world.pending(world.ming)
    assert [o.id for o in order_service.list_my_orders(world.db, world.an)] == [mine.id]
    with pytest.raises(PermissionDenied):
        order_service.get_order(world.db, world.an, theirs.id)
    with pytest.raises(PermissionDenied):
        order_service.list_orders(world.db, world.an)
    assert len(order_service.list_orders(world.db, world.seller)) == 2


def test_status_card_for_owner(world):
    order = world.deposit_paid()
    card = order_service.build_order_status_card(world.db, world.an, order)
    assert card.payment_status == PaymentStatus.DEPOSIT_PAID
    assert [h.status for h in card.history] == [S.PENDING_REVIEW, S.ACCEPTED]
    with pytest.raises(PermissionDenied):
        order_service.build_order_status_card(world.db, world.ming, order)
