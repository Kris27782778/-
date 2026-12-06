"""把資料庫的訂單轉成 API 回應格式。

只負責組資料；「現在能做什麼」一律問 services 的規則（check_transition、check_record_balance），
這裡不自己判斷狀態流程（憲法第四條第 2 款：商業規則只有一份）。
"""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.system2 import Order, User
from app.schemas.system2.domain import (
    CustomerOrderOut,
    PaymentProofOut,
    SellerOrderOut,
    StatusHistoryOut,
)
from app.schemas.system2.enums import OrderStatus
from app.services.system2 import order_service, payment_service, pricing_service
from app.services.system2.permission_service import Action, Actor, check

# 每種狀態變更由哪個操作完成，用來問 permission_service「這個人能不能做」。
# 例如退回後改回待審核是顧客按「重新確認」，管理者畫面就不該出現這個按鈕。
_ACTION_FOR: dict[OrderStatus, Action] = {
    OrderStatus.PENDING_REVIEW: Action.RECONFIRM_ORDER,
    OrderStatus.CONFIRMED: Action.REVIEW_ORDER,
    OrderStatus.REJECTED: Action.REVIEW_ORDER,
    OrderStatus.CANCELLED: Action.CANCEL_ORDER,
    # 處理中由物流更新帶動（allowed_logistics），完成用「標記完成」
    OrderStatus.PROCESSING: Action.UPDATE_ORDER_STATUS,
    OrderStatus.COMPLETED: Action.UPDATE_ORDER_STATUS,
}

# 不在 allowed_transitions 裡出現的狀態：由別的操作帶動，沒有自己的按鈕
_IMPLICIT = frozenset({OrderStatus.PROCESSING})


def _can(actor: Actor, order: Order, to_status: OrderStatus) -> bool:
    """狀態流程（check_transition）與權限（permission_service）都允許才算可以。"""
    if not order_service.check_transition(order, to_status)[0]:
        return False
    return check(actor, _ACTION_FOR[to_status], owner_id=order.user_id).allowed


def _status_changed_at(order: Order) -> datetime:
    return order.history[-1].changed_at if order.history else order.created_at


def _latest_proof(order: Order) -> PaymentProofOut | None:
    if not order.proofs:
        return None
    return PaymentProofOut.model_validate(max(order.proofs, key=lambda p: p.id))


def customer_order(db: Session, actor: Actor, order: Order) -> CustomerOrderOut:
    return CustomerOrderOut(
        id=order.id,
        status=order.status,
        status_label=order_service.STATUS_LABELS[order.status],
        payment_status=order.payment_status,
        payment_label=order_service.PAYMENT_LABELS[order.payment_status],
        logistics_status=order.logistics_status,
        logistics_label=order_service.LOGISTICS_LABELS[order.logistics_status],
        source=order.source,
        card=order_service.build_order_status_card(db, actor, order),
        reject_reason=order.reject_reason,
        has_pending_proof=order_service.has_pending_proof(order),
        latest_proof=_latest_proof(order),
        can_upload_proof=payment_service.check_submit_proof(order)[0]
        and check(actor, Action.SUBMIT_PAYMENT_PROOF, owner_id=order.user_id).allowed,
        can_cancel=_can(actor, order, OrderStatus.CANCELLED),
        can_reconfirm=order.status == OrderStatus.REJECTED
        and _can(actor, order, OrderStatus.PENDING_REVIEW),
        created_at=order.created_at,
        updated_at=order.updated_at,
    )


def seller_orders(db: Session, actor: Actor, orders: Sequence[Order]) -> list[SellerOrderOut]:
    # 一次查出所有顧客名稱，不要每筆訂單各查一次
    user_ids = {o.user_id for o in orders}
    rows = db.execute(select(User.id, User.name).where(User.id.in_(user_ids)))
    names = {user_id: name for user_id, name in rows}
    return [_seller_order(db, actor, o, names.get(o.user_id, "")) for o in orders]


def seller_order(db: Session, actor: Actor, order: Order) -> SellerOrderOut:
    return seller_orders(db, actor, [order])[0]


def _seller_order(db: Session, actor: Actor, order: Order, customer_name: str) -> SellerOrderOut:
    return SellerOrderOut(
        id=order.id,
        user_id=order.user_id,
        customer_name=customer_name,
        status=order.status,
        status_label=order_service.STATUS_LABELS[order.status],
        payment_status=order.payment_status,
        payment_label=order_service.PAYMENT_LABELS[order.payment_status],
        logistics_status=order.logistics_status,
        logistics_label=order_service.LOGISTICS_LABELS[order.logistics_status],
        source=order.source,
        note=order.note,
        customer_confirmed_at=order.customer_confirmed_at,
        quote=pricing_service.build_seller_quote_card(db, actor, order.quote),
        payment=order_service.order_payment(db, order).to_card(),
        margin_override=order.margin_override,
        reject_reason=order.reject_reason,
        has_pending_proof=order_service.has_pending_proof(order),
        latest_proof=_latest_proof(order),
        allowed_transitions=sorted(
            (
                s
                for s in order_service.TRANSITIONS[order.status]
                if s not in _IMPLICIT and _can(actor, order, s)
            ),
            key=list(OrderStatus).index,
        ),
        allowed_logistics=order_service.next_logistics(order)
        if check(actor, Action.UPDATE_ORDER_STATUS).allowed
        else [],
        can_complete=_can(actor, order, OrderStatus.COMPLETED),
        can_record_balance=payment_service.check_record_balance(order)[0],
        history=[StatusHistoryOut.model_validate(h) for h in order.history],
        status_changed_at=_status_changed_at(order),
        created_at=order.created_at,
    )
