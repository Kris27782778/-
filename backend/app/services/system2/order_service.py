"""訂單狀態流程（System 2）。System 1 的 app/services/order_service.py 刻意不加防護，不修改。

2026-12-06 起訂單、付款、物流三種狀態分開（docs/09-assisted-order-status-plan.md 第 3 節）：

    訂單：draft → pending_review → confirmed → processing → completed
          分支：pending_review → rejected → pending_review（顧客看過修正後的內容重新確認）
                draft / pending_review / rejected / confirmed → cancelled
    物流：not_purchased → purchased → kr_received → awaiting_consolidation → shipped_tw
          → arrived_tw → packing → shipped_711 → at_store → picked_up
    付款：unpaid → deposit_pending → deposit_paid → balance_pending → paid（見 payment_service）

規則（2026-12-01 與 A 負責人確認，2026-12-06 拆分狀態）：
- 訂單狀態不能跳關或倒退；物流只能往後，可以一次跳過幾步，跳過的每一步都記錄。
- 每次變更記錄是誰、何時改的（order_status_history 的 kind 區分三種狀態），並通知顧客。
- 接單就是鎖價：用當日除數與這筆的毛利率重算，產生 locked 報價。重算金額和顧客確認的
  不同時不能接單，只能退回，顧客不會在沒看過的情況下被改價。
- 退回必填原因；可同時修改品項與毛利率，系統依最新商品資料重算預估價。
- 已接單但還沒付訂金（也沒有待核對的匯款證明）時，顧客本人或管理者可以取消。
- 未付訂金（含待核對）不能開始採購：物流離開「尚未採購」時訂單自動變成處理中。
- 7-ELEVEN 寄出後付款變成「尾款待收」；取貨不等於付清，要管理者登記尾款入帳。
- 只有已取貨＋已付清，管理者才能標記完成。
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.system2 import (
    Order,
    OrderAdjustment,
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
from app.schemas.system2.enums import (
    AdjustmentStatus,
    BatchStatus,
    ChargeStatus,
    HistoryKind,
    LogisticsStatus,
    OrderStatus,
    PaymentKind,
    PaymentStatus,
    ProofStatus,
)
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
    TermsChanged,
    ValidationFailed,
)
from app.services.system2.permission_service import Action, Actor, require
from app.services.system2.pricing_service import LineInput, Payment, QuoteCalculation

S = OrderStatus

L = LogisticsStatus
P = PaymentStatus

TRANSITIONS: dict[OrderStatus, frozenset[OrderStatus]] = {
    S.DRAFT: frozenset({S.PENDING_REVIEW, S.CANCELLED}),
    S.PENDING_REVIEW: frozenset({S.CONFIRMED, S.REJECTED, S.CANCELLED}),
    S.REJECTED: frozenset({S.PENDING_REVIEW, S.CANCELLED}),
    S.CONFIRMED: frozenset({S.PROCESSING, S.CANCELLED}),
    # 處理中只有「未取貨退回」可以取消（docs/11 第 3.4 節），條件在 check_transition
    S.PROCESSING: frozenset({S.COMPLETED, S.CANCELLED}),
    S.COMPLETED: frozenset(),
    S.CANCELLED: frozenset(),
}

STATUS_LABELS: dict[OrderStatus, str] = {
    S.DRAFT: "草稿",
    S.PENDING_REVIEW: "待審核",
    S.REJECTED: "退回，待顧客重新確認",
    S.CONFIRMED: "已成立",
    S.PROCESSING: "處理中",
    S.COMPLETED: "已完成",
    S.CANCELLED: "已取消",
}

# 物流的順序：只能往後。未取貨退回不在順序裡，只能從「已到取貨門市」由 mark_unclaimed 改過去
LOGISTICS_FLOW: tuple[LogisticsStatus, ...] = tuple(
    s for s in LogisticsStatus if s != LogisticsStatus.RETURNED_UNCLAIMED
)


def logistics_index(status: LogisticsStatus) -> int:
    """物流進度的位置；未取貨退回當成在「已到取貨門市」之後（和已取貨同一層）。"""
    if status == LogisticsStatus.RETURNED_UNCLAIMED:
        return LOGISTICS_FLOW.index(LogisticsStatus.PICKED_UP)
    return LOGISTICS_FLOW.index(status)


LOGISTICS_LABELS: dict[LogisticsStatus, str] = {
    L.NOT_PURCHASED: "尚未採購",
    L.PURCHASED: "已採購",
    L.KR_RECEIVED: "韓國倉已收貨",
    L.AWAITING_CONSOLIDATION: "等待集運",
    L.SHIPPED_TW: "已寄往台灣",
    L.ARRIVED_TW: "已抵達台灣",
    L.PACKING: "打包中",
    L.SHIPPED_711: "7-ELEVEN 已寄出",
    L.AT_STORE: "已到取貨門市",
    L.PICKED_UP: "已取貨",
    L.RETURNED_UNCLAIMED: "未取貨退回",
}

PAYMENT_LABELS: dict[PaymentStatus, str] = {
    P.UNPAID: "未付款",
    P.DEPOSIT_PENDING: "訂金待核對",
    P.DEPOSIT_PAID: "已付訂金",
    P.BALANCE_PENDING: "尾款待收",
    P.PAID: "已付清",
    P.REFUND_PENDING: "退款中",
    P.REFUNDED: "已退款",
}

# 可以改物流的訂單狀態
LOGISTICS_EDITABLE = frozenset({S.CONFIRMED, S.PROCESSING})
# 走到這一步以後就是貨到付款，付款改成尾款待收
COD_FROM = L.SHIPPED_711
# 這兩步之後才能登記尾款（賣貨便取貨後撥款）
BALANCE_RECORDABLE = frozenset({L.AT_STORE, L.PICKED_UP})


CHARGE_LABELS: dict[ChargeStatus, str] = {
    ChargeStatus.PROPOSED: "待確認補款",
    ChargeStatus.CONFIRMED: "已確認補款",
    ChargeStatus.WAIVED: "不收補款",
    ChargeStatus.CANCELLED: "補款建議作廢",
}

ADJUSTMENT_LABELS: dict[AdjustmentStatus, str] = {
    AdjustmentStatus.PROPOSED: "部分缺貨，等顧客決定",
    AdjustmentStatus.ACCEPTED: "顧客接受部分缺貨",
    AdjustmentStatus.DECLINED: "顧客選擇整筆取消",
    AdjustmentStatus.WITHDRAWN: "撤回部分缺貨修改",
}


def label_of(kind: HistoryKind, value: str) -> str:
    """狀態紀錄的顯示名稱。2026-12-06 前的舊值查不到就照原值顯示。"""
    if kind == HistoryKind.WEIGHT:
        return f"實際重量 {int(value):,} g" if value.isdigit() else value
    table: dict[Any, str] = {
        HistoryKind.ORDER: STATUS_LABELS,
        HistoryKind.PAYMENT: PAYMENT_LABELS,
        HistoryKind.LOGISTICS: LOGISTICS_LABELS,
        HistoryKind.CHARGE: CHARGE_LABELS,
        HistoryKind.ADJUSTMENT: ADJUSTMENT_LABELS,
    }[kind]
    return table.get(value, value)


# ─────────────────────────── 超重補款（docs/10 第 3 節，純函式） ───────────────────────────


def item_terms(order: Order, item: OrderItem) -> QuoteItem | None:
    """這個品項在鎖價報價裡的超重補款條件（顧客同意的）；沒有條件回傳 None。"""
    line = next((q for q in order.quote.items if q.variant_id == item.variant_id), None)
    return line if line is not None and line.has_surcharge_terms else None


def confirmed_surcharge(order: Order) -> int:
    """已確認的超重補款合計，取貨時和尾款一起收。"""
    return sum(c.amount_twd for c in order.charges if c.status == ChargeStatus.CONFIRMED)


def surcharge_blockers(order: Order) -> list[str]:
    """寄 7-ELEVEN 前補款要先決定：有條件的品項要有實際重量，且沒有待確認的補款。"""
    blockers: list[str] = []
    for item in order.items:
        if item_terms(order, item) is None:
            continue
        name = f"{item.variant.product.name}（{item.variant.spec}）"
        if item.actual_weight_g is None:
            blockers.append(f"{name} 有超重補款條件，還沒記錄實際重量")
        elif any(
            c.order_item_id == item.id and c.status == ChargeStatus.PROPOSED for c in order.charges
        ):
            blockers.append(f"{name} 的超重補款還沒確認或決定不收")
    return blockers


# ─────────────────────────── 狀態檢查（純函式，verify-mcp 也用） ───────────────────────────


def can_transition(from_status: OrderStatus, to_status: OrderStatus) -> bool:
    """只看狀態圖：這一步合不合法。付款等條件另外由 check_transition 檢查。"""
    return to_status in TRANSITIONS.get(from_status, frozenset())


def has_pending_proof(order: Order) -> bool:
    return any(p.status == ProofStatus.PENDING for p in order.proofs)


def _not_paid_reason(order: Order) -> str:
    pending = order.payment_status == P.DEPOSIT_PENDING or has_pending_proof(order)
    return "訂金待核對" if pending else "還沒付訂金"


def check_transition(order: Order, to_status: OrderStatus) -> tuple[bool, str]:
    """訂單狀態圖加上付款、物流條件。回傳 (是否允許, 不允許的原因)。"""
    current = order.status
    if not can_transition(current, to_status):
        return (
            False,
            f"訂單目前是「{STATUS_LABELS[current]}」，不能改成「{STATUS_LABELS[to_status]}」",
        )
    if current == S.CONFIRMED and to_status == S.PROCESSING:
        if order.payment_status != P.DEPOSIT_PAID:
            return False, f"{_not_paid_reason(order)}，不能開始採購"
    if current == S.CONFIRMED and to_status == S.CANCELLED:
        if has_pending_proof(order) or order.payment_status == P.DEPOSIT_PENDING:
            return False, "有待核對的匯款證明，請等管理者核對後再取消"
        if order.payment_status != P.UNPAID:
            return False, "已付訂金的訂單不能取消，請聯絡管理者"
    if current == S.PROCESSING and to_status == S.CANCELLED:
        if order.logistics_status != L.RETURNED_UNCLAIMED:
            return False, "已開始採購的訂單不能取消（只有未取貨退回會取消）"
    if to_status == S.COMPLETED:
        if order.logistics_status != L.PICKED_UP:
            return False, "顧客還沒取貨，不能標記完成"
        if order.payment_status != P.PAID:
            return False, "尾款還沒登記入帳，不能標記完成"
    return True, ""


def check_logistics(
    order: Order, to_status: LogisticsStatus, *, via_batch: bool = False
) -> tuple[bool, str]:
    """物流能不能改成 to_status：只能往後；尚未採購 → 之後的步驟要先付訂金。

    via_batch：集運批次寄出時呼叫（batch_service.ship_batch）。批次還沒寄出的訂單，
    單筆不能改成已寄往台灣以後的步驟，要整批寄出（docs/11 第 4.1 節）。
    """
    if order.status not in LOGISTICS_EDITABLE:
        return False, f"訂單是「{STATUS_LABELS[order.status]}」，不能更新物流"
    current = order.logistics_status
    if logistics_index(to_status) <= logistics_index(current):
        return (
            False,
            f"物流目前是「{LOGISTICS_LABELS[current]}」，"
            f"不能改成「{LOGISTICS_LABELS[to_status]}」（只能往後）",
        )
    if order.status == S.CONFIRMED and order.payment_status != P.DEPOSIT_PAID:
        return False, f"{_not_paid_reason(order)}，不能開始採購"
    if proposed_adjustment(order) is not None:
        return False, "部分缺貨的訂單修改還在等顧客決定，不能開始採購"
    if to_status == L.RETURNED_UNCLAIMED:
        return False, "未取貨請用「未取貨退回」處理"
    batch = order.batch
    if (
        not via_batch
        and batch is not None
        and batch.status == BatchStatus.OPEN
        and logistics_index(to_status) >= LOGISTICS_FLOW.index(L.SHIPPED_TW)
    ):
        return False, f"這筆訂單在集運批次 #{batch.id}，請用「批次寄出」"
    if logistics_index(to_status) >= LOGISTICS_FLOW.index(COD_FROM):
        # 寄出後賣貨便的代收金額就定了，補款要在這之前決定（docs/10 第 3.3 節）
        blockers = surcharge_blockers(order)
        if blockers:
            return False, "；".join(blockers)
    return True, ""


def next_logistics(order: Order) -> list[LogisticsStatus]:
    """現在可以改成的物流狀態（後台下拉選單），由 check_logistics 決定。"""
    return [s for s in LOGISTICS_FLOW if check_logistics(order, s)[0]]


def _record(
    order: Order,
    kind: HistoryKind,
    from_status: str | None,
    to_status: str,
    actor: Actor,
    note: str = "",
) -> None:
    order.history.append(
        OrderStatusHistory(
            kind=kind,
            from_status=from_status,
            to_status=to_status,
            changed_by=actor.id,
            note=note,
        )
    )
    order.updated_at = datetime.now(UTC)


def set_payment_status(
    order: Order, to_status: PaymentStatus, actor: Actor, note: str = ""
) -> None:
    """改付款狀態並記錄（payment_service 用）。條件由呼叫的地方檢查。"""
    if order.payment_status == to_status:
        return
    _record(order, HistoryKind.PAYMENT, order.payment_status, to_status, actor, note)
    order.payment_status = to_status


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
    _record(order, HistoryKind.ORDER, order.status, to_status, actor, note)
    order.status = to_status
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
        selectinload(Order.charges),
        selectinload(Order.adjustments),
        selectinload(Order.batch),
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
    logistics_status: LogisticsStatus | None = None,
    user_id: int | None = None,
) -> list[Order]:
    """所有訂單，只有管理者能用（GET /api/orders、order-mcp.list_orders）。"""
    require(actor, Action.LIST_ALL_ORDERS)
    stmt = _order_query()
    if status is not None:
        stmt = stmt.where(Order.status == status)
    if payment_status is not None:
        stmt = stmt.where(Order.payment_status == payment_status)
    if logistics_status is not None:
        stmt = stmt.where(Order.logistics_status == logistics_status)
    if user_id is not None:
        stmt = stmt.where(Order.user_id == user_id)
    return list(db.scalars(stmt.order_by(Order.id.desc())))


# ─────────────────────────── 金額 ───────────────────────────


def deposit_received(order: Order) -> int:
    """已收的訂金，扣掉已退的部分（部分缺貨退差額，docs/11 第 3.2 節）。"""
    paid = sum(p.amount_twd for p in order.payments if p.kind == PaymentKind.DEPOSIT)
    refunded = sum(p.amount_twd for p in order.payments if p.kind == PaymentKind.REFUND)
    return max(paid - refunded, 0)


def money_received(order: Order) -> int:
    """顧客到目前為止付給店家、還沒退的錢（訂金、尾款、補款 − 退款）。"""
    paid = sum(p.amount_twd for p in order.payments if p.kind != PaymentKind.REFUND)
    refunded = sum(p.amount_twd for p in order.payments if p.kind == PaymentKind.REFUND)
    return paid - refunded


def proposed_adjustment(order: Order) -> OrderAdjustment | None:
    """等顧客決定的部分缺貨修改（同時最多一筆）。"""
    return next((a for a in order.adjustments if a.status == AdjustmentStatus.PROPOSED), None)


def order_payment(db: Session, order: Order, settings: PricingSettings | None = None) -> Payment:
    """這筆訂單目前的付款明細。已收訂金（可能多付）以實收為準，多付從尾款扣。

    一次算很多筆時（後台總覽）先讀好 settings 傳進來，不用每筆都查一次。
    """
    settings = settings or pricing_service.get_pricing_settings(db)
    # 還沒收到訂金時用訂單鎖價時存的訂金，之後改了訂金比例也不影響這筆訂單
    received = deposit_received(order) or order.deposit_twd or None
    return pricing_service.calculate_payment(
        order.price_twd,
        deposit_rate=settings.deposit_rate,
        tw_shipping_twd=order.tw_shipping_twd,
        deposit_received=received,
        surcharge_twd=confirmed_surcharge(order),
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
            surcharge=line.surcharge,
            stock_status=line.variant.stock_status,
            stock_checked_at=line.variant.stock_checked_at,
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
        logistics_status=order.logistics_status,
        status_label=STATUS_LABELS[order.status],
        payment_label=PAYMENT_LABELS[order.payment_status],
        logistics_label=LOGISTICS_LABELS[order.logistics_status],
        items=order.quote_snapshot["items"],
        payment=order_payment(db, order).to_card(),
        history=[
            StatusHistoryEntry(
                kind=h.kind,
                status=h.to_status,
                label=label_of(h.kind, h.to_status),
                changed_at=h.changed_at,
            )
            for h in order.history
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
    # 超重補款條件和顧客確認時不同的品項（商品管理改過條件）；不同也只能退回
    terms_changed: list[str] = field(default_factory=list)

    @property
    def price_changed(self) -> bool:
        return self.calc.price_twd != self.confirmed_price_twd

    @property
    def can_accept(self) -> bool:
        return self.divisor_is_today and not self.price_changed and not self.terms_changed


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
        terms_changed=pricing_service.surcharge_terms_changed(order.quote.items, calc.lines),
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
    changed = pricing_service.surcharge_terms_changed(order.quote.items, calc.lines)
    if changed:
        # 條件是顧客按確認下單時同意的，管理者不能直接換掉（docs/10 第 3.1 節）
        raise TermsChanged(
            f"{'、'.join(changed)} 的超重補款條件和顧客確認時不同，"
            "請退回讓顧客看過新條件後重新確認",
            items=changed,
        )
    quote = pricing_service.save_quote(db, order.user_id, calc, locked_by=actor.id)
    _apply_quote(db, order, quote, calc)
    order.margin_override = margin
    _change_status(
        db,
        order,
        S.CONFIRMED,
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


def update_logistics(
    db: Session,
    actor: Actor,
    order_id: int,
    to_status: LogisticsStatus,
    note: str = "",
    purchase_prices: dict[int, int] | None = None,
) -> Order:
    """更新物流狀態（PATCH /api/orders/{id}/logistics、order-mcp）。只能往後，可以跳過幾步。

    - 離開「尚未採購」時訂單改成處理中（要已付訂金）。
    - 走到 7-ELEVEN 寄出以後，已付訂金的付款狀態改成尾款待收。
    - 跳過的每一步都記錄，通知只發最後一步。
    """
    require(actor, Action.UPDATE_ORDER_STATUS)
    order = load_order(db, order_id)
    allowed, reason = check_logistics(order, to_status)
    if not allowed:
        raise InvalidTransition(reason, order_id=order_id, to_status=str(to_status))
    if purchase_prices:
        # 實際採購價只在離開「尚未採購」時填（docs/11 第 7 節第 7 項）
        if order.logistics_status != L.NOT_PURCHASED:
            raise ValidationFailed("實際採購價要在改成「已採購」時填")
        from app.services.system2 import batch_service

        batch_service.set_purchase_prices(order, purchase_prices)
    _apply_logistics(db, actor, order, to_status, note)
    db.commit()
    return order


BATCH_MAX = 100


def batch_update_logistics(
    db: Session,
    actor: Actor,
    order_ids: Sequence[int],
    to_status: LogisticsStatus,
    note: str = "",
) -> list[Order]:
    """批次更新物流（POST /api/orders/logistics:batch），例如同一批寄往台灣。

    先逐筆檢查，任何一筆不能改就整批不改，錯誤訊息列出每一筆的原因（docs/10 第 4.2 節）；
    全部可以才一起改、一次 commit。每筆的規則和單筆更新相同。
    """
    require(actor, Action.UPDATE_ORDER_STATUS)
    ids = list(dict.fromkeys(order_ids))
    if not ids:
        raise ValidationFailed("請至少選一筆訂單")
    if len(ids) > BATCH_MAX:
        raise ValidationFailed(f"一次最多更新 {BATCH_MAX} 筆")
    orders = {o.id: o for o in db.scalars(_order_query().where(Order.id.in_(ids)))}
    problems: list[str] = []
    for order_id in ids:
        order = orders.get(order_id)
        if order is None:
            problems.append(f"#{order_id}：找不到這筆訂單")
            continue
        allowed, reason = check_logistics(order, to_status)
        if not allowed:
            problems.append(f"#{order_id}：{reason}")
    if problems:
        raise InvalidTransition(
            f"有 {len(problems)} 筆不能更新，整批都沒有改。" + "；".join(problems),
            order_ids=ids,
            to_status=str(to_status),
        )
    for order_id in ids:
        _apply_logistics(db, actor, orders[order_id], to_status, note)
    db.commit()
    return [orders[order_id] for order_id in ids]


def _apply_logistics(
    db: Session, actor: Actor, order: Order, to_status: LogisticsStatus, note: str
) -> None:
    """已經檢查過可以改：記錄每一步、改付款狀態、通知顧客。不 commit。"""
    note = note.strip()
    if order.status == S.CONFIRMED:
        _change_status(db, order, S.PROCESSING, actor)
    start = LOGISTICS_FLOW.index(order.logistics_status)
    end = LOGISTICS_FLOW.index(to_status)
    for step in LOGISTICS_FLOW[start + 1 : end + 1]:
        step_note = note if step == to_status else f"一次更新到「{LOGISTICS_LABELS[to_status]}」"
        _record(order, HistoryKind.LOGISTICS, order.logistics_status, step, actor, step_note)
        order.logistics_status = step
    if end >= LOGISTICS_FLOW.index(COD_FROM) and order.payment_status == P.DEPOSIT_PAID:
        set_payment_status(order, P.BALANCE_PENDING, actor)
    params: dict[str, Any] = {}
    if to_status in (L.SHIPPED_711, L.AT_STORE):
        payment = order_payment(db, order)
        params["cod_twd"] = payment.cod_twd
        params["cod_parts"] = cod_parts(payment.surcharge_twd)
    notification_service.notify(
        db, order.user_id, f"logistics_{to_status}", order_id=order.id, **params
    )


def cod_parts(surcharge_twd: int) -> str:
    """通知裡說明取貨付款金額包含哪些項目。"""
    return "尾款＋台灣運費＋超重補款" if surcharge_twd else "尾款＋台灣運費"


def complete_order(db: Session, actor: Actor, order_id: int, note: str = "") -> Order:
    """標記完成（POST /api/orders/{id}/complete）：只有已取貨＋已付清才可以。"""
    require(actor, Action.UPDATE_ORDER_STATUS)
    order = load_order(db, order_id)
    _change_status(db, order, S.COMPLETED, actor, note=note.strip(), notify_kind="order_completed")
    order.completed_at = datetime.now(UTC)
    db.commit()
    return order


def pending_proof(order: Order) -> PaymentProof | None:
    return next((p for p in order.proofs if p.status == ProofStatus.PENDING), None)
