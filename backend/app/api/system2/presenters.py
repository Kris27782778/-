"""把資料庫的訂單轉成 API 回應格式。

只負責組資料；「現在能做什麼」一律問 services 的規則（check_transition、check_record_balance），
這裡不自己判斷狀態流程（憲法第四條第 2 款：商業規則只有一份）。
"""

import dataclasses
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.system2 import Order, OrderCharge, OrderItem, ShippingBatch, User
from app.schemas.system2.domain import (
    ActualCostOut,
    AdjustmentOut,
    AdjustmentRemovalOut,
    BatchAllocationOut,
    BatchOrderLineOut,
    BatchOrderOut,
    BatchOut,
    BatchSettlementLogOut,
    CustomerChargeOut,
    CustomerOrderLineOut,
    CustomerOrderOut,
    PaymentProofOut,
    SellerChargeOut,
    SellerOrderLineOut,
    SellerOrderOut,
    StatusHistoryOut,
    SurchargePreviewOut,
    SurchargeTermsOut,
)
from app.schemas.system2.enums import BatchStatus, ChargeStatus, OrderStatus
from app.services.system2 import (
    batch_service,
    charge_service,
    exception_service,
    order_service,
    payment_service,
    pricing_service,
)
from app.services.system2.permission_service import Action, Actor, check
from app.services.system2.pricing_service import OverweightSurcharge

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


def adjustments(order: Order) -> list[AdjustmentOut]:
    names = {i.variant_id: f"{i.variant.product.name}（{i.variant.spec}）" for i in order.items}
    for line in order.quote_snapshot.get("items", []):
        names.setdefault(int(line["variant_id"]), f"{line['product_name']}（{line['spec']}）")
    return [
        AdjustmentOut(
            id=a.id,
            status=a.status,
            removals=[
                AdjustmentRemovalOut(
                    variant_id=int(r["variant_id"]),
                    name=names.get(int(r["variant_id"]), f"規格 #{r['variant_id']}"),
                    qty=int(r["qty"]),
                )
                for r in a.removals
            ],
            before={k: int(v) for k, v in a.before.items()},
            after={k: int(v) for k, v in a.after.items()},
            reason=a.reason,
            created_at=a.created_at,
            decided_at=a.decided_at,
        )
        for a in order.adjustments
    ]


def _latest_proof(order: Order) -> PaymentProofOut | None:
    if not order.proofs:
        return None
    return PaymentProofOut.model_validate(max(order.proofs, key=lambda p: p.id))


def _terms(order: Order, item: OrderItem) -> SurchargeTermsOut | None:
    terms = order_service.item_terms(order, item)
    if terms is None:
        return None
    assert terms.surcharge_threshold_g is not None
    assert terms.surcharge_currency is not None and terms.surcharge_rate is not None
    return SurchargeTermsOut(
        threshold_per_unit_g=terms.surcharge_threshold_g,
        threshold_g=terms.surcharge_threshold_g * item.qty,
        currency=terms.surcharge_currency,
        rate=terms.surcharge_rate,
        note=terms.surcharge_note,
    )


def surcharge_preview(
    order: Order, item: OrderItem, weight_g: int, result: OverweightSurcharge | None
) -> SurchargePreviewOut:
    return SurchargePreviewOut(
        terms=_terms(order, item),
        actual_weight_g=weight_g,
        excess_g=result.excess_g if result else 0,
        amount_twd=result.amount_twd if result else 0,
    )


def _customer_line(order: Order, item: OrderItem) -> CustomerOrderLineOut:
    return CustomerOrderLineOut(
        id=item.id,
        name=charge_service.item_name(item),
        qty=item.qty,
        actual_weight_g=item.actual_weight_g,
        surcharge_terms=_terms(order, item),
    )


def _seller_line(order: Order, item: OrderItem) -> SellerOrderLineOut:
    line = next((q for q in order.quote.items if q.variant_id == item.variant_id), None)
    can_record, reason = charge_service.check_record_weight(order, item)
    return SellerOrderLineOut(
        **_customer_line(order, item).model_dump(),
        variant_id=item.variant_id,
        estimated_weight_g=line.unit_weight_g * item.qty if line is not None else None,
        weighed_at=item.weighed_at,
        can_record_weight=can_record,
        record_weight_reason=reason,
        quoted_unit_price_krw=item.unit_price_krw,
        actual_unit_price_krw=item.actual_unit_price_krw,
    )


# 顧客只看得到已經決定要收或不收的補款；待確認、作廢的是管理者內部的步驟
_CUSTOMER_CHARGES = frozenset({ChargeStatus.CONFIRMED, ChargeStatus.WAIVED})


def _customer_charge(charge: OrderCharge) -> CustomerChargeOut:
    basis = charge.basis
    return CustomerChargeOut(
        id=charge.id,
        order_item_id=charge.order_item_id,
        item_name=charge_service.item_name(charge.item),
        status=charge.status,
        status_label=order_service.CHARGE_LABELS[charge.status],
        amount_twd=charge.amount_twd,
        threshold_g=int(basis["threshold_g"]),
        actual_weight_g=int(basis["actual_weight_g"]),
        excess_g=int(basis["excess_g"]),
    )


def seller_charge(order: Order, charge: OrderCharge) -> SellerChargeOut:
    return SellerChargeOut(
        id=charge.id,
        order_id=charge.order_id,
        order_item_id=charge.order_item_id,
        item_name=charge_service.item_name(charge.item),
        kind=charge.kind,
        status=charge.status,
        status_label=order_service.CHARGE_LABELS[charge.status],
        amount_twd=charge.amount_twd,
        basis=charge.basis,
        reason=charge.reason,
        created_at=charge.created_at,
        decided_at=charge.decided_at,
        can_decide=charge_service.check_decide_charge(order, charge)[0],
    )


def customer_lines(order: Order) -> list[CustomerOrderLineOut]:
    return [_customer_line(order, i) for i in order.items]


def customer_charges(order: Order) -> list[CustomerChargeOut]:
    """顧客看得到的補款（已確認、不收），不含除數與不收的原因。"""
    return [_customer_charge(c) for c in order.charges if c.status in _CUSTOMER_CHARGES]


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
        items=customer_lines(order),
        charges=customer_charges(order),
        reject_reason=order.reject_reason,
        has_pending_proof=order_service.has_pending_proof(order),
        latest_proof=_latest_proof(order),
        can_upload_proof=payment_service.check_submit_proof(order)[0]
        and check(actor, Action.SUBMIT_PAYMENT_PROOF, owner_id=order.user_id).allowed,
        can_cancel=_can(actor, order, OrderStatus.CANCELLED),
        can_reconfirm=order.status == OrderStatus.REJECTED
        and _can(actor, order, OrderStatus.PENDING_REVIEW),
        refund_due_twd=order.refund_due_twd,
        adjustments=adjustments(order),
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


def _actual(db: Session, order: Order) -> ActualCostOut | None:
    cost = batch_service.actual_cost(db, order)
    return None if cost is None else ActualCostOut(**dataclasses.asdict(cost))


def batch(db: Session, actor: Actor, batch: ShippingBatch) -> BatchOut:
    """集運批次給後台的樣子：預期帳單只在每個品項都有重量時才算。"""
    names = dict(
        db.execute(
            select(User.id, User.name).where(User.id.in_({o.user_id for o in batch.orders}))
        ).all()
    )
    weighed = bool(batch.orders) and all(
        i.actual_weight_g is not None for o in batch.orders for i in o.items
    )
    kg = expected = None
    total = sum(int(i.actual_weight_g or 0) for o in batch.orders for i in o.items)
    if weighed:
        total, kg, expected = batch_service.expected_cost(db, batch)
    if batch.status == BatchStatus.SETTLED:
        expected = batch.expected_cost_krw
    item_names = {i.id: charge_service.item_name(i) for o in batch.orders for i in o.items}
    item_order = {i.id: o.id for o in batch.orders for i in o.items}
    blockers = batch_service.ship_blockers(batch) if batch.status == BatchStatus.OPEN else []
    seller = check(actor, Action.MANAGE_BATCH).allowed
    return BatchOut(
        id=batch.id,
        status=batch.status,
        note=batch.note,
        orders=[
            BatchOrderOut(
                id=o.id,
                customer_name=names.get(o.user_id, ""),
                logistics_status=o.logistics_status,
                logistics_label=order_service.LOGISTICS_LABELS[o.logistics_status],
                items=[
                    BatchOrderLineOut(
                        order_item_id=i.id,
                        name=charge_service.item_name(i),
                        qty=i.qty,
                        actual_weight_g=i.actual_weight_g,
                    )
                    for i in o.items
                ],
            )
            for o in batch.orders
        ],
        total_weight_g=batch.total_weight_g if batch.status != BatchStatus.OPEN else total,
        chargeable_kg=kg
        if batch.status != BatchStatus.SETTLED
        else batch_service.chargeable_kg(batch.total_weight_g),
        expected_cost_krw=expected,
        billed_kg=batch.billed_kg,
        actual_cost_krw=batch.actual_cost_krw,
        bill_reason=batch.bill_reason,
        allocations=[
            BatchAllocationOut(
                order_id=item_order.get(a.order_item_id, 0),
                order_item_id=a.order_item_id,
                name=item_names.get(a.order_item_id, ""),
                weight_g=a.weight_g,
                cost_krw=a.cost_krw,
                divisor=a.divisor,
                cost_twd=a.cost_twd,
            )
            for a in batch.allocations
        ],
        settlements=[BatchSettlementLogOut.model_validate(s) for s in batch.settlements],
        ship_blockers=blockers,
        can_edit=seller and batch.status == BatchStatus.OPEN,
        can_ship=seller and batch.status == BatchStatus.OPEN and not blockers,
        can_settle=seller and batch.status == BatchStatus.SHIPPED,
        can_correct=seller and batch.status == BatchStatus.SETTLED,
        created_at=batch.created_at,
        shipped_at=batch.shipped_at,
        settled_at=batch.settled_at,
    )


def _seller_order(db: Session, actor: Actor, order: Order, customer_name: str) -> SellerOrderOut:
    seller = check(actor, Action.HANDLE_EXCEPTION).allowed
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
        items=[_seller_line(order, i) for i in order.items],
        charges=[seller_charge(order, c) for c in order.charges],
        surcharge_blockers=order_service.surcharge_blockers(order),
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
        refund_due_twd=order.refund_due_twd,
        adjustments=adjustments(order),
        can_seller_cancel=exception_service.check_seller_cancel(order)[0] and seller,
        can_adjust=exception_service.check_adjustment(order)[0] and seller,
        can_mark_unclaimed=exception_service.check_unclaimed(order)[0] and seller,
        can_record_refund=exception_service.check_refund(order)[0] and seller,
        batch_id=order.batch_id,
        can_join_batch=batch_service.check_joinable(order)[0] and seller,
        actual=_actual(db, order),
        history=[StatusHistoryOut.model_validate(h) for h in order.history],
        status_changed_at=_status_changed_at(order),
        created_at=order.created_at,
    )
