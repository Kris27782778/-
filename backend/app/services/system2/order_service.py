"""訂單狀態流程（System 2）。System 1 的 app/services/order_service.py 刻意不加防護，不修改。

    draft → pending_review → accepted → ordered → kr_received
          → awaiting_consolidation → shipped_tw → arrived
    分支：pending_review → rejected → pending_review（顧客看過修正後的內容重新確認）
          draft / pending_review / rejected / accepted → cancelled

規則（2026-12-01 與 A 負責人確認）：
- 只能照順序一步一步走，跳關或倒退一律拒絕；每次變更記錄是誰、何時改的，並通知顧客。
- 接單就是鎖價：用當日除數與這筆的毛利率重算，產生 locked 報價。重算金額和顧客確認的
  不同時不能接單，只能退回，顧客不會在沒看過的情況下被改價。
- 退回必填原因；可同時修改品項與毛利率，系統依最新商品資料重算預估價。
- 已接單但還沒付訂金（也沒有待核對的匯款證明）時，顧客本人或管理者可以取消。
- 未付訂金（含待核對）不能進入 ordered（開始採購）。
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.system2 import (
    Order,
    OrderItem,
    OrderStatusHistory,
    PaymentProof,
    PricingSettings,
    ProductVariant,
    Quote,
    QuoteItem,
)
from app.schemas.system2.cards import (
    CardLine,
    OrderConfirmCard,
    OrderStatusCard,
    StatusHistoryEntry,
)
from app.schemas.system2.enums import OrderStatus, PaymentKind, PaymentStatus, ProofStatus
from app.services.system2 import (
    fx_service,
    notification_service,
    pricing_service,
    product_service,
)
from app.services.system2.errors import (
    InvalidTransition,
    NotFound,
    PriceChanged,
    ValidationFailed,
)
from app.services.system2.permission_service import Action, Actor, require
from app.services.system2.pricing_service import LineInput, Payment, QuoteCalculation

S = OrderStatus

# 物流段的順序：只能往下一步
LOGISTICS_FLOW: tuple[OrderStatus, ...] = (
    S.ACCEPTED,
    S.ORDERED,
    S.KR_RECEIVED,
    S.AWAITING_CONSOLIDATION,
    S.SHIPPED_TW,
    S.ARRIVED,
)

TRANSITIONS: dict[OrderStatus, frozenset[OrderStatus]] = {
    S.DRAFT: frozenset({S.PENDING_REVIEW, S.CANCELLED}),
    S.PENDING_REVIEW: frozenset({S.ACCEPTED, S.REJECTED, S.CANCELLED}),
    S.REJECTED: frozenset({S.PENDING_REVIEW, S.CANCELLED}),
    S.ACCEPTED: frozenset({S.ORDERED, S.CANCELLED}),
    S.ORDERED: frozenset({S.KR_RECEIVED}),
    S.KR_RECEIVED: frozenset({S.AWAITING_CONSOLIDATION}),
    S.AWAITING_CONSOLIDATION: frozenset({S.SHIPPED_TW}),
    S.SHIPPED_TW: frozenset({S.ARRIVED}),
    S.ARRIVED: frozenset(),
    S.CANCELLED: frozenset(),
}

STATUS_LABELS: dict[OrderStatus, str] = {
    S.DRAFT: "草稿",
    S.PENDING_REVIEW: "待審核",
    S.ACCEPTED: "已接單，待付訂金",
    S.ORDERED: "已完成訂購",
    S.KR_RECEIVED: "韓國端已收貨",
    S.AWAITING_CONSOLIDATION: "等待集運",
    S.SHIPPED_TW: "已寄往臺灣",
    S.ARRIVED: "已到貨",
    S.REJECTED: "退回，待顧客重新確認",
    S.CANCELLED: "已取消",
}


# ─────────────────────────── 狀態檢查（純函式，verify-mcp 也用） ───────────────────────────


def can_transition(from_status: OrderStatus, to_status: OrderStatus) -> bool:
    """只看狀態圖：這一步合不合法。付款等條件另外由 check_transition 檢查。"""
    return to_status in TRANSITIONS.get(from_status, frozenset())


def has_pending_proof(order: Order) -> bool:
    return any(p.status == ProofStatus.PENDING for p in order.proofs)


def check_transition(order: Order, to_status: OrderStatus) -> tuple[bool, str]:
    """狀態圖加上付款條件。回傳 (是否允許, 不允許的原因)。"""
    current = order.status
    if not can_transition(current, to_status):
        return (
            False,
            f"訂單目前是「{STATUS_LABELS[current]}」，不能改成「{STATUS_LABELS[to_status]}」",
        )
    if current == S.ACCEPTED and to_status == S.ORDERED:
        if order.payment_status != PaymentStatus.DEPOSIT_PAID:
            reason = "訂金待核對" if has_pending_proof(order) else "還沒付訂金"
            return False, f"{reason}，不能開始採購"
    if current == S.ACCEPTED and to_status == S.CANCELLED:
        if order.payment_status != PaymentStatus.UNPAID:
            return False, "已付訂金的訂單不能取消，請聯絡管理者"
        if has_pending_proof(order):
            return False, "有待核對的匯款證明，請等管理者核對後再取消"
    return True, ""


def _change_status(
    db: Session,
    order: Order,
    to_status: OrderStatus,
    actor: Actor,
    *,
    note: str = "",
    notify_kind: str | None = None,
    **notify_params: Any,
) -> None:
    allowed, reason = check_transition(order, to_status)
    if not allowed:
        raise InvalidTransition(reason, order_id=order.id, to_status=str(to_status))
    order.history.append(
        OrderStatusHistory(
            from_status=order.status, to_status=to_status, changed_by=actor.id, note=note
        )
    )
    order.status = to_status
    order.updated_at = datetime.now(UTC)
    if notify_kind:
        notification_service.notify(
            db, order.user_id, notify_kind, order_id=order.id, **notify_params
        )


# ─────────────────────────── 讀取 ───────────────────────────


def _order_query():  # type: ignore[no-untyped-def]
    return select(Order).options(
        selectinload(Order.items)
        .selectinload(OrderItem.variant)
        .selectinload(ProductVariant.product),
        selectinload(Order.history),
        selectinload(Order.proofs),
        selectinload(Order.payments),
        selectinload(Order.quote).selectinload(Quote.items).selectinload(QuoteItem.variant),
    )


def load_order(db: Session, order_id: int) -> Order:
    order = db.scalar(_order_query().where(Order.id == order_id))
    if order is None:
        raise NotFound("找不到這筆訂單", order_id=order_id)
    return order


def get_order(db: Session, actor: Actor, order_id: int) -> Order:
    order = load_order(db, order_id)
    require(actor, Action.VIEW_ORDER, owner_id=order.user_id)
    return order


def list_my_orders(db: Session, actor: Actor) -> list[Order]:
    """本人訂單（GET /api/orders/me、order-mcp.get_my_orders）。草稿不列出。"""
    stmt = _order_query().where(Order.user_id == actor.id, Order.status != S.DRAFT)
    return list(db.scalars(stmt.order_by(Order.id.desc())))


def list_orders(
    db: Session,
    actor: Actor,
    *,
    status: OrderStatus | None = None,
    payment_status: PaymentStatus | None = None,
    user_id: int | None = None,
) -> list[Order]:
    """所有訂單，只有管理者能用（GET /api/orders、order-mcp.list_orders）。"""
    require(actor, Action.LIST_ALL_ORDERS)
    stmt = _order_query()
    if status is not None:
        stmt = stmt.where(Order.status == status)
    if payment_status is not None:
        stmt = stmt.where(Order.payment_status == payment_status)
    if user_id is not None:
        stmt = stmt.where(Order.user_id == user_id)
    return list(db.scalars(stmt.order_by(Order.id.desc())))


# ─────────────────────────── 金額 ───────────────────────────


def deposit_received(order: Order) -> int:
    return sum(p.amount_twd for p in order.payments if p.kind == PaymentKind.DEPOSIT)


def order_payment(db: Session, order: Order, settings: PricingSettings | None = None) -> Payment:
    """這筆訂單目前的付款明細。已收訂金（可能多付）以實收為準，多付從尾款扣。

    一次算很多筆時（後台總覽）先讀好 settings 傳進來，不用每筆都查一次。
    """
    settings = settings or pricing_service.get_pricing_settings(db)
    received = deposit_received(order) or None
    return pricing_service.calculate_payment(
        order.price_twd,
        deposit_rate=settings.deposit_rate,
        tw_shipping_twd=order.tw_shipping_twd,
        deposit_received=received,
    )


def _apply_quote(db: Session, order: Order, quote: Quote, calc: QuoteCalculation) -> None:
    """把報價寫進訂單：品項、金額與顧客會看到的確認卡快照。"""
    order.quote = quote
    order.price_twd = calc.price_twd
    order.deposit_twd = calc.payment.deposit_twd
    order.tw_shipping_twd = calc.payment.tw_shipping_twd
    order.items = [
        OrderItem(variant_id=line.variant.id, qty=line.qty, unit_price_krw=line.unit_price_krw)
        for line in calc.lines
    ]
    order.quote_snapshot = _snapshot(quote, calc)


def _card_lines_from_calc(calc: QuoteCalculation) -> list[CardLine]:
    return [
        CardLine(
            variant_id=line.variant.id,
            product_name=line.variant.product.name,
            brand=line.variant.product.brand,
            spec=line.variant.spec,
            qty=line.qty,
            unit_price_krw=line.unit_price_krw,
            weight_g=line.unit_weight_g,
            weight_type=line.weight_type,
        )
        for line in calc.lines
    ]


def _snapshot(quote: Quote, calc: QuoteCalculation) -> dict[str, Any]:
    """顧客看到的內容（不含除數、成本、毛利，C5）。之後比對確認卡與對話一致用（C14）。"""
    return {
        "quote_id": quote.id,
        "items": [line.model_dump(mode="json") for line in _card_lines_from_calc(calc)],
        "payment": calc.payment.to_card().model_dump(mode="json"),
        "divisor_confirmed_at": calc.divisor.confirmed_at.isoformat(),
        "weight_is_estimated": calc.weight_is_estimated,
    }


def _lines_of(order: Order) -> list[LineInput]:
    return [LineInput(item.variant_id, item.qty) for item in order.items]


# ─────────────────────────── 卡片 ───────────────────────────


def build_order_confirm_card(order: Order) -> OrderConfirmCard:
    """確認卡內容一律來自訂單快照，不靠 LLM 記住（C14）。"""
    snap = order.quote_snapshot
    return OrderConfirmCard(
        draft_order_id=order.id,
        quote_id=snap["quote_id"],
        items=snap["items"],
        payment=snap["payment"],
    )


def build_order_status_card(db: Session, actor: Actor, order: Order) -> OrderStatusCard:
    require(actor, Action.VIEW_ORDER, owner_id=order.user_id)
    return OrderStatusCard(
        order_id=order.id,
        status=order.status,
        payment_status=order.payment_status,
        items=order.quote_snapshot["items"],
        payment=order_payment(db, order).to_card(),
        history=[
            StatusHistoryEntry(status=h.to_status, changed_at=h.changed_at) for h in order.history
        ],
    )


# ─────────────────────────── 顧客的操作 ───────────────────────────


def create_draft_order(db: Session, actor: Actor, items: Iterable[LineInput]) -> Order:
    """建立草稿訂單（order-mcp.create_draft_order）。AI 只能建草稿，成立訂單要顧客按確認。"""
    require(actor, Action.CREATE_DRAFT_ORDER, owner_id=actor.id)
    items = list(items)
    product_service.require_listed(db, [line.variant_id for line in items])
    calc = pricing_service.calculate_quote(db, items, divisor=fx_service.require_latest_divisor(db))
    quote = pricing_service.save_quote(db, actor.id, calc)
    order = Order(user_id=actor.id, status=S.DRAFT, payment_status=PaymentStatus.UNPAID)
    _apply_quote(db, order, quote, calc)
    db.add(order)
    db.commit()
    return load_order(db, order.id)


def update_draft_items(
    db: Session, actor: Actor, order_id: int, items: Iterable[LineInput]
) -> Order:
    """顧客中途改規格或數量時，用最新內容重算草稿（C14）。"""
    order = load_order(db, order_id)
    require(actor, Action.CREATE_DRAFT_ORDER, owner_id=order.user_id)
    if order.status != S.DRAFT:
        raise InvalidTransition("只有草稿可以修改品項", order_id=order_id)
    items = list(items)
    product_service.require_listed(db, [line.variant_id for line in items])
    calc = pricing_service.calculate_quote(db, items, divisor=fx_service.require_latest_divisor(db))
    quote = pricing_service.save_quote(db, order.user_id, calc)
    _apply_quote(db, order, quote, calc)
    db.commit()
    return load_order(db, order_id)


def confirm_order(db: Session, actor: Actor, order_id: int) -> Order:
    """顧客按「確認下單」：draft → pending_review。不經過 LLM。"""
    order = load_order(db, order_id)
    require(actor, Action.CONFIRM_ORDER, owner_id=order.user_id)
    if order.status != S.DRAFT:
        raise InvalidTransition("這筆訂單已經確認過了", order_id=order_id)
    # 建草稿後商品才被下架，確認時再擋一次
    product_service.require_listed(db, [line.variant_id for line in _lines_of(order)])
    _change_status(db, order, S.PENDING_REVIEW, actor, notify_kind="order_confirmed")
    db.commit()
    return order


def reconfirm_order(db: Session, actor: Actor, order_id: int) -> Order:
    """顧客看過退回後修正的內容，按「重新確認」：rejected → pending_review。"""
    order = load_order(db, order_id)
    require(actor, Action.RECONFIRM_ORDER, owner_id=order.user_id)
    if order.status != S.REJECTED:
        raise InvalidTransition("只有被退回的訂單需要重新確認", order_id=order_id)
    product_service.require_listed(db, [line.variant_id for line in _lines_of(order)])
    _change_status(db, order, S.PENDING_REVIEW, actor, notify_kind="order_reconfirmed")
    order.reject_reason = None
    db.commit()
    return order


def cancel_order(db: Session, actor: Actor, order_id: int, reason: str = "") -> Order:
    """取消：草稿、待審核、退回，或已接單但還沒付訂金時。顧客本人或管理者都可以。"""
    order = load_order(db, order_id)
    require(actor, Action.CANCEL_ORDER, owner_id=order.user_id)
    reason = reason.strip()
    _change_status(
        db,
        order,
        S.CANCELLED,
        actor,
        note=reason,
        notify_kind="order_cancelled",
        reason=f"原因：{reason}" if reason else "",
    )
    db.commit()
    return order


# ─────────────────────────── 管理者審核 ───────────────────────────


@dataclass(frozen=True)
class ReviewPreview:
    """審核畫面的試算：照目前的拉桿與當日除數，接單會是多少錢。"""

    calc: QuoteCalculation
    confirmed_price_twd: int  # 顧客確認時的售價
    divisor_is_today: bool

    @property
    def price_changed(self) -> bool:
        return self.calc.price_twd != self.confirmed_price_twd

    @property
    def can_accept(self) -> bool:
        return self.divisor_is_today and not self.price_changed


def _margin_for(order: Order, margin_override: Decimal | float | str | None) -> Decimal | None:
    if margin_override is not None:
        return pricing_service.validate_margin(margin_override)
    return order.margin_override


def preview_review(
    db: Session,
    actor: Actor,
    order_id: int,
    margin_override: Decimal | float | str | None = None,
) -> ReviewPreview:
    """GET /api/orders/{id}/review-preview：拉桿每動一次就呼叫，不寫入資料庫。"""
    require(actor, Action.REVIEW_ORDER)
    order = load_order(db, order_id)
    divisor = fx_service.require_latest_divisor(db)
    calc = pricing_service.calculate_quote(
        db, _lines_of(order), divisor=divisor, margin_override=_margin_for(order, margin_override)
    )
    return ReviewPreview(
        calc=calc,
        confirmed_price_twd=order.price_twd,
        divisor_is_today=fx_service.is_confirmed_today(divisor),
    )


def accept_order(
    db: Session,
    actor: Actor,
    order_id: int,
    margin_override: Decimal | float | str | None = None,
) -> Order:
    """接單＝鎖價：用當日除數重算，金額和顧客確認的一樣才接單，並存成 locked 報價。"""
    require(actor, Action.REVIEW_ORDER)
    order = load_order(db, order_id)
    if order.status != S.PENDING_REVIEW:
        raise InvalidTransition("只有待審核的訂單可以接單", order_id=order_id)
    divisor = fx_service.require_today_divisor(db)
    margin = _margin_for(order, margin_override)
    calc = pricing_service.calculate_quote(
        db, _lines_of(order), divisor=divisor, margin_override=margin
    )
    if calc.price_twd != order.price_twd:
        raise PriceChanged(
            f"重算後售價是 NT${calc.price_twd}，和顧客確認的 NT${order.price_twd} 不同，"
            "請退回讓顧客看過新價格後重新確認",
            new_price_twd=calc.price_twd,
            confirmed_price_twd=order.price_twd,
        )
    quote = pricing_service.save_quote(db, order.user_id, calc, locked_by=actor.id)
    _apply_quote(db, order, quote, calc)
    order.margin_override = margin
    _change_status(
        db,
        order,
        S.ACCEPTED,
        actor,
        notify_kind="order_accepted",
        price_twd=calc.price_twd,
        deposit_twd=calc.payment.deposit_twd,
    )
    db.commit()
    return order


def reject_order(
    db: Session,
    actor: Actor,
    order_id: int,
    reason: str,
    *,
    items: Iterable[LineInput] | None = None,
    margin_override: Decimal | float | str | None = None,
) -> Order:
    """退回：原因必填。可同時修改品項（換規格、改數量、刪品項）與毛利率，系統依最新資料重算預估價。

    要改商品規格本身的價格或重量，先用 product_service.update_variant，再退回。
    """
    require(actor, Action.REVIEW_ORDER)
    reason = (reason or "").strip()
    if not reason:
        raise ValidationFailed("退回一定要寫原因")
    order = load_order(db, order_id)
    if order.status != S.PENDING_REVIEW:
        raise InvalidTransition("只有待審核的訂單可以退回", order_id=order_id)
    margin = _margin_for(order, margin_override)
    lines = list(items) if items is not None else _lines_of(order)
    calc = pricing_service.calculate_quote(
        db, lines, divisor=fx_service.require_latest_divisor(db), margin_override=margin
    )
    quote = pricing_service.save_quote(db, order.user_id, calc)
    _apply_quote(db, order, quote, calc)
    order.margin_override = margin
    order.reject_reason = reason
    _change_status(
        db, order, S.REJECTED, actor, note=reason, notify_kind="order_rejected", reason=reason
    )
    db.commit()
    return load_order(db, order_id)


def update_status(
    db: Session, actor: Actor, order_id: int, to_status: OrderStatus, note: str = ""
) -> Order:
    """更新物流狀態（PATCH /api/orders/{id}/status、order-mcp.update_status）。只能往下一步。"""
    require(actor, Action.UPDATE_ORDER_STATUS)
    order = load_order(db, order_id)
    if to_status not in LOGISTICS_FLOW[1:]:
        raise InvalidTransition(
            "這裡只能更新物流狀態；接單、退回、取消請用對應的按鈕", to_status=str(to_status)
        )
    params: dict[str, Any] = {}
    if to_status == S.ARRIVED:
        params["cod_twd"] = order_payment(db, order).cod_twd
    _change_status(
        db, order, to_status, actor, note=note.strip(), notify_kind=f"order_{to_status}", **params
    )
    db.commit()
    return order


def pending_proof(order: Order) -> PaymentProof | None:
    return next((p for p in order.proofs if p.status == ProofStatus.PENDING), None)
