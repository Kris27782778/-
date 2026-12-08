"""例外處理（docs/11-stock-batch-exception-plan.md 第 3 節）：缺貨取消、退款、部分缺貨、未取貨。

原則：
- 這些動作都不做成 MCP 工具，只由管理者（或顧客本人）在畫面上按按鈕（憲法第一條第 2 款）。
- 金額一律由程式算：應退金額、部分缺貨後的新售價。管理者與顧客只能確認，不能自己輸入。
- 已付訂金的訂單只有物流還在「尚未採購」才能取消，已收的錢全額退（第 7 節第 4 項）。
- 部分缺貨要顧客自己選「接受」或「整筆取消」（第 7 節第 3 項）；新售價用鎖價時的快照算，
  沒缺貨的品項價格不變。
- 未取貨退回：訂單取消、訂金不退、尾款與補款不收（第 7 節第 5 項，待主發想人確認）。
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.models.system2 import (
    AdminQuote,
    Order,
    OrderAdjustment,
    PaymentRecord,
    Quote,
    QuoteItem,
)
from app.schemas.system2.enums import (
    AdjustmentStatus,
    HistoryKind,
    LogisticsStatus,
    OrderStatus,
    PaymentKind,
    PaymentStatus,
    StockStatus,
)
from app.services.system2 import notification_service, order_service, pricing_service
from app.services.system2.errors import InvalidTransition, NotFound, ValidationFailed
from app.services.system2.permission_service import Action, Actor, require

S = OrderStatus
L = LogisticsStatus
P = PaymentStatus
REASON_MAX = 300
PRICE_STEP = 10
_ONE = Decimal(1)


def _reason(text: str, label: str = "原因") -> str:
    text = (text or "").strip()
    if not text:
        raise ValidationFailed(f"請填寫{label}")
    if len(text) > REASON_MAX:
        raise ValidationFailed(f"{label}不能超過 {REASON_MAX} 字")
    return text


def _ceil10(value: Decimal) -> int:
    return int((value / PRICE_STEP).to_integral_value(rounding=ROUND_CEILING)) * PRICE_STEP


def _item_name(order: Order, variant_id: int) -> str:
    item = next((i for i in order.items if i.variant_id == variant_id), None)
    if item is None:
        return f"規格 #{variant_id}"
    return f"{item.variant.product.name}（{item.variant.spec}）"


def _mark_out_of_stock(db: Session, actor: Actor, variant_ids: list[int]) -> None:
    """缺貨的規格順便標成缺貨，之後的顧客就不能下單（docs/11 第 3.1 節第 5 點）。"""
    from app.services.system2 import product_service

    for variant_id in variant_ids:
        product_service.update_variant(db, actor, variant_id, stock_status=StockStatus.OUT_OF_STOCK)


# ─────────────────────────── 檢查（後台用來決定要不要顯示按鈕） ───────────────────────────


def check_seller_cancel(order: Order) -> tuple[bool, str]:
    """管理者取消已成立的訂單（缺貨或其他原因）。"""
    if order.status != S.CONFIRMED:
        return False, "只有已成立、還沒開始採購的訂單能用這個方式取消"
    if order.logistics_status != L.NOT_PURCHASED:
        return False, "已經採購的訂單不能取消"
    if order_service.has_pending_proof(order):
        return False, "有待核對的匯款證明，請先核對或退回"
    return True, ""


def check_adjustment(order: Order) -> tuple[bool, str]:
    allowed, reason = check_seller_cancel(order)
    if not allowed:
        return False, reason.replace("取消", "修改")
    if order_service.proposed_adjustment(order) is not None:
        return False, "已經有一筆修改在等顧客決定"
    return True, ""


def check_unclaimed(order: Order) -> tuple[bool, str]:
    if order.status != S.PROCESSING or order.logistics_status != L.AT_STORE:
        return False, "只有「已到取貨門市」的訂單能標記未取貨退回"
    if order.payment_status == P.PAID:
        return False, "尾款已經登記入帳，不能標記未取貨"
    return True, ""


def check_refund(order: Order) -> tuple[bool, str]:
    if order.refund_due_twd <= 0:
        return False, "這筆訂單沒有待退款"
    return True, ""


# ─────────────────────────── 取消與退款 ───────────────────────────


def _cancel_with_refund(db: Session, actor: Actor, order: Order, reason: str, note: str) -> int:
    """取消訂單；已收的錢全部變成待退款。回傳應退金額。不 commit。"""
    refund = order_service.money_received(order)
    order_service._record(order, HistoryKind.ORDER, order.status, S.CANCELLED, actor, note)
    order.status = S.CANCELLED
    adjustment = order_service.proposed_adjustment(order)
    if adjustment is not None:
        adjustment.status = AdjustmentStatus.WITHDRAWN
        adjustment.decided_by = actor.id
        adjustment.decided_at = datetime.now(UTC)
    if refund > 0:
        order.refund_due_twd = refund
        order_service.set_payment_status(order, P.REFUND_PENDING, actor, note)
        notification_service.notify(
            db,
            order.user_id,
            "order_cancelled_refund",
            order_id=order.id,
            reason=reason,
            refund_twd=refund,
        )
    else:
        notification_service.notify(
            db, order.user_id, "order_cancelled", order_id=order.id, reason=f"原因：{reason}"
        )
    return refund


def seller_cancel(
    db: Session,
    actor: Actor,
    order_id: int,
    reason: str,
    *,
    shortage_variant_ids: list[int] | None = None,
    mark_out_of_stock: bool = False,
) -> Order:
    """管理者取消已成立、尚未採購的訂單（POST /api/orders/{id}/seller-cancel）。

    缺貨時傳 shortage_variant_ids（缺貨的規格），原因會記成缺貨；可以順便把規格標成缺貨。
    """
    require(actor, Action.HANDLE_EXCEPTION)
    order = order_service.load_order(db, order_id)
    allowed, why = check_seller_cancel(order)
    if not allowed:
        raise InvalidTransition(why, order_id=order_id)
    reason = _reason(reason)
    shortage = list(dict.fromkeys(shortage_variant_ids or []))
    in_order = {i.variant_id for i in order.items}
    if any(v not in in_order for v in shortage):
        raise ValidationFailed("缺貨的規格不在這筆訂單裡")
    if shortage:
        names = "、".join(_item_name(order, v) for v in shortage)
        reason = f"{names} 缺貨（{reason}）"
    _cancel_with_refund(db, actor, order, reason, reason)
    if shortage and mark_out_of_stock:
        _mark_out_of_stock(db, actor, shortage)
    db.commit()
    return order_service.load_order(db, order_id)


def record_refund(
    db: Session, actor: Actor, order_id: int, account_last5: str, note: str = ""
) -> PaymentRecord:
    """管理者退完款按「已退款」（POST /api/orders/{id}/refund）。金額由系統帶入，不能改。"""
    require(actor, Action.HANDLE_EXCEPTION)
    order = order_service.load_order(db, order_id)
    allowed, why = check_refund(order)
    if not allowed:
        raise InvalidTransition(why, order_id=order_id)
    last5 = (account_last5 or "").strip()
    if not (last5.isdigit() and len(last5) == 5):
        raise ValidationFailed("請填寫退款帳號末五碼（5 位數字）")
    amount = order.refund_due_twd
    record = PaymentRecord(
        kind=PaymentKind.REFUND,
        amount_twd=amount,
        account_last5=last5,
        recorded_by=actor.id,
        note=(note or "").strip()[:REASON_MAX],
    )
    order.payments.append(record)
    order.refund_due_twd = 0
    if order.status == S.CANCELLED:
        order_service.set_payment_status(order, P.REFUNDED, actor, record.note)
    else:
        # 部分缺貨退差額：訂單照常進行，付款狀態不變，只留一筆退款紀錄
        order_service._record(
            order,
            HistoryKind.PAYMENT,
            order.payment_status,
            order.payment_status,
            actor,
            f"退還差額 NT${amount}",
        )
    notification_service.notify(
        db, order.user_id, "refund_completed", order_id=order.id, amount_twd=amount
    )
    db.commit()
    return record


# ─────────────────────────── 部分缺貨 ───────────────────────────


@dataclass(frozen=True)
class Removal:
    variant_id: int
    qty: int


def _admin_unit_prices(db: Session, quote: Quote) -> dict[int, Decimal]:
    """管理者報價建立的訂單：每個規格的成交單價（含自訂售價），直接照報價單。"""
    admin = db.get(AdminQuote, quote.admin_quote_id)
    if admin is None:
        raise NotFound("找不到這筆訂單的管理者報價")
    out: dict[int, Decimal] = {}
    for item in admin.items:
        if item.variant_id is not None:
            out[int(item.variant_id)] = Decimal(item.final_unit_price_twd)
    return out


def _unit_value(item: QuoteItem, divisor: Decimal) -> Decimal:
    """網站報價的品項單價（未進位）：照鎖價時的韓幣價格、重量、運費費率、毛利率與除數。"""
    freight = Decimal(item.unit_weight_g) / 1000 * Decimal(item.shipping_krw_per_kg or 0)
    cost = (Decimal(item.unit_price_krw) + freight) / divisor
    return cost / (_ONE - Decimal(item.target_margin))


def removal_value(db: Session, order: Order, removals: list[Removal]) -> Decimal:
    """缺貨品項在鎖價時的售價（未進位）。"""
    quote = order.quote
    if quote.admin_quote_id is not None:
        prices = _admin_unit_prices(db, quote)
        return sum((prices[r.variant_id] * r.qty for r in removals), Decimal(0))
    divisor = Decimal(quote.divisor.value)
    items = {i.variant_id: i for i in quote.items}
    return sum((_unit_value(items[r.variant_id], divisor) * r.qty for r in removals), Decimal(0))


def removal_cost(db: Session, order: Order, removals: list[Removal]) -> Decimal:
    """缺貨品項在鎖價時的成本（內部資料，只用來更新訂單的成本與毛利，不給顧客看）。"""
    quote = order.quote
    if quote.admin_quote_id is not None:
        admin = db.get(AdminQuote, quote.admin_quote_id)
        if admin is None:
            raise NotFound("找不到這筆訂單的管理者報價")
        unit: dict[int, Decimal] = {
            int(i.variant_id): Decimal(i.total_cost_twd) / i.qty
            for i in admin.items
            if i.variant_id is not None and i.qty
        }
        return sum((unit[r.variant_id] * r.qty for r in removals), Decimal(0))
    divisor = Decimal(quote.divisor.value)
    items = {i.variant_id: i for i in quote.items}
    total = Decimal(0)
    for r in removals:
        item = items[r.variant_id]
        freight = Decimal(item.unit_weight_g) / 1000 * Decimal(item.shipping_krw_per_kg or 0)
        total += (Decimal(item.unit_price_krw) + freight) / divisor * r.qty
    return total


def _normalize(order: Order, removals: list[Removal]) -> list[Removal]:
    merged: dict[int, int] = {}
    for r in removals:
        if r.qty <= 0:
            raise ValidationFailed("缺貨數量要大於 0")
        merged[r.variant_id] = merged.get(r.variant_id, 0) + r.qty
    if not merged:
        raise ValidationFailed("請至少選一個缺貨的品項")
    qty = {i.variant_id: i.qty for i in order.items}
    for variant_id, n in merged.items():
        if variant_id not in qty:
            raise ValidationFailed("缺貨的規格不在這筆訂單裡")
        if n > qty[variant_id]:
            raise ValidationFailed(f"{_item_name(order, variant_id)} 的缺貨數量超過訂購數量")
    if all(merged.get(v, 0) == n for v, n in qty.items()):
        raise ValidationFailed("全部品項都缺貨，請改用「缺貨取消」")
    return [Removal(v, n) for v, n in merged.items()]


@dataclass(frozen=True)
class AdjustmentPreview:
    removals: list[Removal]
    before: dict[str, Any]
    after: dict[str, Any]


def preview_adjustment(
    db: Session, actor: Actor, order_id: int, removals: list[Removal]
) -> AdjustmentPreview:
    """部分缺貨的試算（不寫入）。新售價＝原成交價－缺貨品項在鎖價時的售價，無條件進位到 NT$10。"""
    require(actor, Action.HANDLE_EXCEPTION)
    order = order_service.load_order(db, order_id)
    allowed, why = check_adjustment(order)
    if not allowed:
        raise InvalidTransition(why, order_id=order_id)
    removals = _normalize(order, removals)
    settings = pricing_service.get_pricing_settings(db)
    current = order_service.order_payment(db, order, settings)
    new_price = _ceil10(Decimal(order.price_twd) - removal_value(db, order, removals))
    received = order_service.deposit_received(order)
    new_deposit = (
        order.deposit_twd
        if new_price == order.price_twd
        else int(
            (Decimal(new_price) * Decimal(settings.deposit_rate)).to_integral_value(
                rounding=ROUND_CEILING
            )
        )
    )
    after_payment = pricing_service.calculate_payment(
        new_price,
        deposit_rate=settings.deposit_rate,
        tw_shipping_twd=order.tw_shipping_twd,
        deposit_received=received or new_deposit,
    )
    refund = max(received - new_price, 0)
    before = {
        "price_twd": order.price_twd,
        "deposit_twd": current.deposit_twd,
        "balance_twd": current.balance_twd,
        "cod_twd": current.cod_twd,
        "deposit_received_twd": received,
    }
    after = {
        "price_twd": new_price,
        "deposit_twd": new_deposit,
        "balance_twd": after_payment.balance_twd,
        "cod_twd": after_payment.cod_twd,
        "refund_twd": refund,
    }
    return AdjustmentPreview(removals, before, after)


def propose_adjustment(
    db: Session,
    actor: Actor,
    order_id: int,
    removals: list[Removal],
    reason: str,
    *,
    mark_out_of_stock: bool = False,
) -> OrderAdjustment:
    """管理者提出部分缺貨的修改（POST /api/orders/{id}/adjustments），等顧客決定。"""
    preview = preview_adjustment(db, actor, order_id, removals)
    reason = _reason(reason)
    order = order_service.load_order(db, order_id)
    adjustment = OrderAdjustment(
        removals=[{"variant_id": r.variant_id, "qty": r.qty} for r in preview.removals],
        before=preview.before,
        after=preview.after,
        reason=reason,
        created_by=actor.id,
    )
    order.adjustments.append(adjustment)
    order_service._record(
        order, HistoryKind.ADJUSTMENT, None, AdjustmentStatus.PROPOSED, actor, reason
    )
    notification_service.notify(
        db,
        order.user_id,
        "adjustment_proposed",
        order_id=order.id,
        reason=reason,
        new_price_twd=preview.after["price_twd"],
    )
    if mark_out_of_stock:
        _mark_out_of_stock(db, actor, [r.variant_id for r in preview.removals])
    db.commit()
    return adjustment


def _proposed(order: Order, adjustment_id: int) -> OrderAdjustment:
    adjustment = next((a for a in order.adjustments if a.id == adjustment_id), None)
    if adjustment is None:
        raise NotFound("找不到這筆訂單修改", adjustment_id=adjustment_id)
    if adjustment.status != AdjustmentStatus.PROPOSED:
        raise InvalidTransition("這筆修改已經處理過了", adjustment_id=adjustment_id)
    return adjustment


def _decide(adjustment: OrderAdjustment, actor: Actor, status: AdjustmentStatus) -> None:
    adjustment.status = status
    adjustment.decided_by = actor.id
    adjustment.decided_at = datetime.now(UTC)


def withdraw_adjustment(db: Session, actor: Actor, order_id: int, adjustment_id: int) -> Order:
    require(actor, Action.HANDLE_EXCEPTION)
    order = order_service.load_order(db, order_id)
    adjustment = _proposed(order, adjustment_id)
    _decide(adjustment, actor, AdjustmentStatus.WITHDRAWN)
    order_service._record(
        order, HistoryKind.ADJUSTMENT, AdjustmentStatus.PROPOSED, AdjustmentStatus.WITHDRAWN, actor
    )
    notification_service.notify(db, order.user_id, "adjustment_withdrawn", order_id=order.id)
    db.commit()
    return order_service.load_order(db, order_id)


def _apply_removals(db: Session, order: Order, adjustment: OrderAdjustment) -> None:
    """接受修改：複製一份鎖價報價（品項扣掉缺貨的），訂單改用新的；舊的報價保留。"""
    removed = {int(r["variant_id"]): int(r["qty"]) for r in adjustment.removals}
    old = order.quote
    new_price = int(adjustment.after["price_twd"])
    # 成本扣掉缺貨品項的成本，毛利率照新售價重算（總覽的營收毛利才會對）
    lost = removal_cost(db, order, [Removal(v, n) for v, n in removed.items()])
    new_cost = max(Decimal(old.cost_twd) - lost, Decimal(0))
    new_margin = (_ONE - new_cost / Decimal(new_price)).quantize(Decimal("0.0001"))
    quote = Quote(
        user_id=old.user_id,
        admin_quote_id=old.admin_quote_id,
        divisor_id=old.divisor_id,
        target_margin=old.target_margin,
        margin_override=old.margin_override,
        cost_twd=int(new_cost.to_integral_value(rounding=ROUND_HALF_UP)),
        price_twd=new_price,
        actual_margin=new_margin,
        deposit_twd=int(adjustment.after["deposit_twd"]),
        tw_shipping_twd=old.tw_shipping_twd,
        status=old.status,
        locked_by=old.locked_by,
        locked_at=old.locked_at,
    )
    for item in old.items:
        qty = item.qty - removed.get(item.variant_id, 0)
        if qty <= 0:
            continue
        copy = QuoteItem(
            variant_id=item.variant_id,
            qty=qty,
            unit_price_krw=item.unit_price_krw,
            unit_weight_g=item.unit_weight_g,
            weight_type=item.weight_type,
            shipping_krw_per_kg=item.shipping_krw_per_kg,
            freight_currency=item.freight_currency,
            freight_rate=item.freight_rate,
            target_margin=item.target_margin,
        )
        copy.set_surcharge(item.surcharge)
        quote.items.append(copy)
    db.add(quote)
    db.flush()
    for item in list(order.items):
        left = item.qty - removed.get(item.variant_id, 0)
        if left <= 0:
            order.items.remove(item)
        else:
            item.qty = left
    order.quote = quote
    order.price_twd = new_price
    order.deposit_twd = int(adjustment.after["deposit_twd"])
    snapshot = dict(order.quote_snapshot)
    snapshot["quote_id"] = quote.id
    snapshot["items"] = [
        {**line, "qty": int(line["qty"]) - removed.get(int(line["variant_id"]), 0)}
        for line in snapshot["items"]
        if int(line["qty"]) - removed.get(int(line["variant_id"]), 0) > 0
    ]
    payment = dict(snapshot["payment"])
    payment.update(
        price_twd=new_price,
        deposit_twd=int(adjustment.after["deposit_twd"]),
        balance_twd=int(adjustment.after["balance_twd"]),
        cod_twd=int(adjustment.after["cod_twd"]),
    )
    snapshot["payment"] = payment
    snapshot["adjusted_by"] = adjustment.id
    order.quote_snapshot = snapshot


def accept_adjustment(db: Session, actor: Actor, order_id: int, adjustment_id: int) -> Order:
    """顧客接受修改（只有本人能按）。已付的訂金超過新售價的部分變成待退款。"""
    order = order_service.load_order(db, order_id)
    require(actor, Action.RESPOND_ADJUSTMENT, owner_id=order.user_id)
    adjustment = _proposed(order, adjustment_id)
    allowed, why = check_seller_cancel(order)
    if not allowed:
        raise InvalidTransition(why.replace("取消", "修改"), order_id=order_id)
    _apply_removals(db, order, adjustment)
    _decide(adjustment, actor, AdjustmentStatus.ACCEPTED)
    refund = max(order_service.deposit_received(order) - order.price_twd, 0)
    order.refund_due_twd = refund
    order_service._record(
        order, HistoryKind.ADJUSTMENT, AdjustmentStatus.PROPOSED, AdjustmentStatus.ACCEPTED, actor
    )
    notification_service.notify(
        db,
        order.user_id,
        "adjustment_accepted",
        order_id=order.id,
        new_price_twd=order.price_twd,
        refund_note=f"多付的 NT${refund} 會退還給您。" if refund else "",
    )
    db.commit()
    return order_service.load_order(db, order_id)


def decline_adjustment(db: Session, actor: Actor, order_id: int, adjustment_id: int) -> Order:
    """顧客選擇整筆取消（只有本人能按）：已收的錢全額退。"""
    order = order_service.load_order(db, order_id)
    require(actor, Action.RESPOND_ADJUSTMENT, owner_id=order.user_id)
    adjustment = _proposed(order, adjustment_id)
    _decide(adjustment, actor, AdjustmentStatus.DECLINED)
    order_service._record(
        order, HistoryKind.ADJUSTMENT, AdjustmentStatus.PROPOSED, AdjustmentStatus.DECLINED, actor
    )
    reason = f"部分缺貨，顧客選擇整筆取消（{adjustment.reason}）"
    _cancel_with_refund(db, actor, order, reason, reason)
    db.commit()
    return order_service.load_order(db, order_id)


# ─────────────────────────── 未取貨 ───────────────────────────


def mark_unclaimed(db: Session, actor: Actor, order_id: int, note: str) -> Order:
    """未取貨退回（POST /api/orders/{id}/unclaimed）：訂單取消、訂金不退、尾款與補款不收。"""
    require(actor, Action.HANDLE_EXCEPTION)
    order = order_service.load_order(db, order_id)
    allowed, why = check_unclaimed(order)
    if not allowed:
        raise InvalidTransition(why, order_id=order_id)
    note = _reason(note, "說明")
    order_service._record(
        order, HistoryKind.LOGISTICS, order.logistics_status, L.RETURNED_UNCLAIMED, actor, note
    )
    order.logistics_status = L.RETURNED_UNCLAIMED
    order_service._record(order, HistoryKind.ORDER, order.status, S.CANCELLED, actor, note)
    order.status = S.CANCELLED
    if order.payment_status == P.BALANCE_PENDING:
        # 只收到訂金：付款狀態回到「已付訂金」，尾款與補款不收
        order_service.set_payment_status(order, P.DEPOSIT_PAID, actor, "未取貨，訂金不退，尾款不收")
    notification_service.notify(
        db,
        order.user_id,
        "logistics_returned_unclaimed",
        order_id=order.id,
        reason=f"說明：{note}",
    )
    db.commit()
    return order_service.load_order(db, order_id)
