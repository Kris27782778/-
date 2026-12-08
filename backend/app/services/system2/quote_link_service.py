"""代客建單：顧客確認連結（docs/09-assisted-order-status-plan.md 第 2 節）。

流程：管理者報價已確認 → 管理者產生連結並自己貼到 LINE → 顧客登入（沒帳號先註冊）→
顧客在連結頁按「確認訂單」→ 這時才建立訂單，屬於確認的帳號，金額照管理者報價快照、不重算。

- 連結是 32 bytes 隨機值，資料庫只存 SHA-256 雜湊；完整連結只在產生時回傳一次。
- 一張報價同時只有一條有效連結；重新產生或撤回後舊連結失效；確認後不能再用。
- 有效期限跟著報價的 valid_until；過期的報價改成 expired。
- 只有顧客能確認（管理者只能預覽），AI 沒有產生連結、確認或建單的工具（憲法第一條第 2 款）。
- 給顧客的內容不含成本、毛利、除數、內部備註、顧客稱呼、訂單備註（C5）。
"""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.system2 import AdminQuote, Order, OrderItem, Quote, QuoteItem, User
from app.schemas.system2.cards import CardLine
from app.schemas.system2.enums import (
    AdminQuoteStatus,
    FreightCurrency,
    HistoryKind,
    LogisticsStatus,
    OrderSource,
    OrderStatus,
    PaymentStatus,
    QuoteStatus,
    Role,
    WeightType,
)
from app.services.system2 import admin_quote_service as aq
from app.services.system2 import notification_service, order_service, pricing_service
from app.services.system2.errors import (
    CannotQuote,
    InvalidTransition,
    NotFound,
    PermissionDenied,
    ValidationFailed,
)
from app.services.system2.permission_service import Action, Actor, require

TOKEN_BYTES = 32
MAX_NOTE = 500
LINK_SOURCES = frozenset({OrderSource.LINE, OrderSource.OTHER})
LINKABLE = frozenset({AdminQuoteStatus.CONFIRMED, AdminQuoteStatus.PENDING_CONFIRMATION})

# 顧客打開連結時的固定說明（不透露報價內容或是誰的報價）
INVALID_LINK = "這個連結無效或已經撤回，請聯絡我們取得新的連結"
EXPIRED = "這張報價已過期，請聯絡我們重新報價"
CANCELLED = "這張報價已取消，請聯絡我們"
CONFIRMED_BY_YOU = "這張報價已確認成立訂單，請到「我的訂單」查看"
CONFIRMED_BY_OTHER = "這張報價已經由其他帳號確認，如有疑問請聯絡我們"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def link_path(token: str) -> str:
    """網站上的連結路徑；前端自己加上網域。"""
    return f"/q/{token}"


# ─────────────────────────── 管理者：產生、撤回 ───────────────────────────


def linked_order(db: Session, quote: AdminQuote) -> Order | None:
    return db.scalar(select(Order).where(Order.admin_quote_id == quote.id))


def link_blockers(db: Session, quote: AdminQuote, now: datetime | None = None) -> list[str]:
    """產生連結前必須解決的問題；空的才能產生（給按鈕停用時說明原因）。"""
    now = now or datetime.now(UTC)
    if quote.status == AdminQuoteStatus.LOCKED or linked_order(db, quote) is not None:
        return ["這張報價已經轉成訂單"]
    if quote.status == AdminQuoteStatus.EXPIRED:
        return ["報價已過期，請建立新報價"]
    if quote.status == AdminQuoteStatus.CANCELLED:
        return ["報價已取消"]
    if quote.status not in LINKABLE:
        return ["報價要先確認，才能產生顧客確認連結"]
    out: list[str] = []
    if quote.valid_until is None or quote.valid_until <= now:
        out.append("報價已過期，請建立新報價")
    missing = [aq._label(item) for item in quote.items if item.variant_id is None]
    if missing:
        out.append("以下品項還沒存進商品資料庫：" + "、".join(missing))
    return out


def create_link(
    db: Session,
    actor: Actor,
    quote_id: int,
    *,
    source: OrderSource,
    note: str = "",
    now: datetime | None = None,
) -> tuple[AdminQuote, str]:
    """產生（或重新產生）確認連結，回傳報價與完整 token。舊連結同時失效。"""
    now = now or datetime.now(UTC)
    require(actor, Action.MANAGE_ADMIN_QUOTES)
    if source not in LINK_SOURCES:
        raise ValidationFailed("來源只能選 LINE 或其他管道")
    note = note.strip()
    if len(note) > MAX_NOTE:
        raise ValidationFailed(f"訂單備註最多 {MAX_NOTE} 字")
    quote = aq.get_quote(db, actor, quote_id, now=now)
    blockers = link_blockers(db, quote, now)
    if blockers:
        raise CannotQuote("還不能產生確認連結：" + "；".join(blockers), blockers=blockers)

    token = secrets.token_urlsafe(TOKEN_BYTES)
    quote.link_token_hash = hash_token(token)
    quote.link_source = source
    quote.link_note = note
    quote.link_created_by = actor.id
    quote.link_created_at = now
    quote.status = AdminQuoteStatus.PENDING_CONFIRMATION
    db.commit()
    return aq.get_quote(db, actor, quote_id, now=now), token


def revoke_link(
    db: Session, actor: Actor, quote_id: int, *, now: datetime | None = None
) -> AdminQuote:
    """撤回連結：報價回到「管理者已確認」（過期了就是 expired），舊連結失效。"""
    quote = aq.get_quote(db, actor, quote_id, now=now)
    if quote.status != AdminQuoteStatus.PENDING_CONFIRMATION:
        raise InvalidTransition("這張報價沒有可以撤回的連結")
    _clear_link(quote)
    quote.status = AdminQuoteStatus.CONFIRMED
    aq.refresh_expiry(quote, now)
    db.commit()
    return aq.get_quote(db, actor, quote_id, now=now)


def _clear_link(quote: AdminQuote) -> None:
    quote.link_token_hash = None
    quote.link_source = None
    quote.link_note = ""
    quote.link_created_by = None
    quote.link_created_at = None


# ─────────────────────────── 顧客：查看、確認 ───────────────────────────


class LinkState(StrEnum):
    OPEN = "open"  # 可以確認
    EXPIRED = "expired"
    CANCELLED = "cancelled"
    CONFIRMED = "confirmed"  # 已成立訂單


@dataclass(frozen=True)
class LinkView:
    state: LinkState
    message: str
    quote: AdminQuote | None = None  # 只有 OPEN 才附報價內容
    can_confirm: bool = False
    order_id: int | None = None  # 只有確認的本人看得到


def _find(db: Session, token: str) -> AdminQuote:
    if not token or len(token) > 200:
        raise NotFound(INVALID_LINK)
    quote = db.scalar(aq._query().where(AdminQuote.link_token_hash == hash_token(token)))
    if quote is None:
        raise NotFound(INVALID_LINK)
    return quote


def _expire_if_needed(db: Session, quote: AdminQuote, now: datetime) -> None:
    if aq.refresh_expiry(quote, now):
        db.commit()


def view_link(db: Session, actor: Actor, token: str, *, now: datetime | None = None) -> LinkView:
    """登入者打開連結。管理者也能看（預覽），但不能確認。"""
    now = now or datetime.now(UTC)
    quote = _find(db, token)
    _expire_if_needed(db, quote, now)
    if quote.status == AdminQuoteStatus.LOCKED:
        order = linked_order(db, quote)
        if order is not None and order.user_id == actor.id:
            return LinkView(LinkState.CONFIRMED, CONFIRMED_BY_YOU, order_id=order.id)
        return LinkView(LinkState.CONFIRMED, CONFIRMED_BY_OTHER)
    if quote.status == AdminQuoteStatus.EXPIRED:
        return LinkView(LinkState.EXPIRED, EXPIRED)
    if quote.status == AdminQuoteStatus.CANCELLED:
        return LinkView(LinkState.CANCELLED, CANCELLED)
    if quote.status != AdminQuoteStatus.PENDING_CONFIRMATION:
        raise NotFound(INVALID_LINK)
    is_customer = actor.role == Role.CUSTOMER
    message = (
        "請確認商品與金額，按「確認訂單」後訂單才成立"
        if is_customer
        else "管理者預覽：只有顧客登入後可以確認"
    )
    return LinkView(LinkState.OPEN, message, quote=quote, can_confirm=is_customer)


def confirm_link(db: Session, actor: Actor, token: str, *, now: datetime | None = None) -> Order:
    """顧客按「確認訂單」：建立訂單並鎖價，同一筆交易完成。"""
    now = now or datetime.now(UTC)
    if actor.role != Role.CUSTOMER:
        raise PermissionDenied("管理者只能預覽，不能替顧客確認", action="confirm_quote_link")
    quote = _find(db, token)
    _expire_if_needed(db, quote, now)
    view = view_link(db, actor, token, now=now)
    if view.state != LinkState.OPEN:
        raise InvalidTransition(view.message)
    if any(item.variant_id is None for item in quote.items):
        raise InvalidTransition(INVALID_LINK)

    # 兩個帳號同時確認：只有把狀態從 pending_confirmation 改成 locked 的那一個成功
    claimed = db.execute(
        update(AdminQuote)
        .where(
            AdminQuote.id == quote.id,
            AdminQuote.status == AdminQuoteStatus.PENDING_CONFIRMATION,
            AdminQuote.link_token_hash == hash_token(token),
        )
        .values(status=AdminQuoteStatus.LOCKED)
        .execution_options(synchronize_session=False)
    )
    if claimed.rowcount != 1:  # type: ignore[attr-defined]
        db.rollback()
        raise InvalidTransition(CONFIRMED_BY_OTHER)
    try:
        order = _create_order(db, actor, quote, now)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return order_service.load_order(db, order.id)


def _weighted_margin(quote: AdminQuote) -> Decimal:
    total = sum((Decimal(i.line_price_twd) for i in quote.items), Decimal(0))
    if total <= 0:
        return quote.margin_override or quote.default_margin
    weighted = sum(
        (aq.item_target_margin(quote, i) * Decimal(i.line_price_twd) for i in quote.items),
        Decimal(0),
    )
    return (weighted / total).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _stock_of(item: Any) -> dict[str, Any]:
    variant = item.variant
    if variant is None:
        return {}
    return {"stock_status": variant.stock_status, "stock_checked_at": variant.stock_checked_at}


def _card_lines(quote: AdminQuote) -> list[CardLine]:
    return [
        CardLine(
            variant_id=int(item.variant_id or 0),
            product_name=item.product_name,
            brand=item.brand,
            spec=item.spec,
            qty=item.qty,
            unit_price_krw=int(item.unit_price_krw or 0),
            weight_g=int(item.unit_weight_g or 0),
            weight_type=item.weight_type,
            surcharge=item.surcharge,
            **_stock_of(item),
        )
        for item in quote.items
    ]


def _snapshot(quote: AdminQuote, locked: Quote) -> dict[str, Any]:
    """顧客看到的內容，格式與網站訂單相同（不含除數、成本、毛利，C5）。"""
    # 金額直接用管理者報價存好的數字，不重算（第 2.2 節）
    payment = pricing_service.Payment(
        price_twd=quote.price_twd,
        deposit_twd=quote.deposit_twd,
        balance_twd=quote.balance_twd,
        tw_shipping_twd=quote.tw_shipping_twd,
        cod_twd=quote.cod_twd,
    )
    return {
        "quote_id": locked.id,
        "admin_quote_id": quote.id,
        "items": [line.model_dump(mode="json") for line in _card_lines(quote)],
        "payment": payment.to_card().model_dump(mode="json"),
        "divisor_confirmed_at": (quote.divisor_confirmed_at or quote.confirmed_at).isoformat(),
        "weight_is_estimated": any(i.weight_type == WeightType.ESTIMATED for i in quote.items),
    }


def _create_order(db: Session, actor: Actor, quote: AdminQuote, now: datetime) -> Order:
    if quote.divisor_id is None:  # 確認報價時就擋過，這裡再保險一次
        raise InvalidTransition(INVALID_LINK)
    cost = int(Decimal(quote.total_cost_twd).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    actual = quote.actual_margin
    if actual is None:
        actual = Decimal(quote.price_twd - cost) / Decimal(quote.price_twd)
    locked = Quote(
        user_id=actor.id,
        divisor_id=quote.divisor_id,
        target_margin=_weighted_margin(quote),
        margin_override=quote.margin_override,
        cost_twd=cost,
        price_twd=quote.price_twd,
        actual_margin=Decimal(actual).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP),
        deposit_twd=quote.deposit_twd,
        tw_shipping_twd=quote.tw_shipping_twd,
        status=QuoteStatus.LOCKED,
        locked_by=quote.confirmed_by,
        locked_at=now,
        admin_quote_id=quote.id,
        items=[
            QuoteItem(
                variant_id=int(item.variant_id or 0),
                qty=item.qty,
                unit_price_krw=int(item.unit_price_krw or 0),
                unit_weight_g=int(item.unit_weight_g or 0),
                weight_type=item.weight_type,
                shipping_krw_per_kg=(
                    int(item.freight_rate) if item.freight_currency == FreightCurrency.KRW else None
                ),
                freight_currency=item.freight_currency,
                freight_rate=item.freight_rate,
                target_margin=aq.item_target_margin(quote, item),
            )
            for item in quote.items
        ],
    )
    # 超重補款條件跟著鎖定報價走：顧客在確認連結頁看過、按確認訂單就是同意（docs/10 第 3.1 節）
    for line, item in zip(locked.items, quote.items, strict=True):
        line.set_surcharge(item.surcharge)
    db.add(locked)
    db.flush()

    source = quote.link_source or OrderSource.OTHER
    order = Order(
        user_id=actor.id,
        quote=locked,
        status=OrderStatus.CONFIRMED,
        payment_status=PaymentStatus.UNPAID,
        logistics_status=LogisticsStatus.NOT_PURCHASED,
        source=source,
        admin_quote_id=quote.id,
        customer_confirmed_at=now,
        note=quote.link_note,
        price_twd=quote.price_twd,
        deposit_twd=quote.deposit_twd,
        tw_shipping_twd=quote.tw_shipping_twd,
        margin_override=quote.margin_override,
        quote_snapshot=_snapshot(quote, locked),
        items=[
            OrderItem(
                variant_id=int(item.variant_id or 0),
                qty=item.qty,
                unit_price_krw=int(item.unit_price_krw or 0),
            )
            for item in quote.items
        ],
    )
    source_label = "LINE" if source == OrderSource.LINE else "其他管道"
    order_service._record(
        order,
        HistoryKind.ORDER,
        None,
        OrderStatus.CONFIRMED,
        actor,
        f"顧客以確認連結確認管理者報價 #{quote.id}（{source_label}）",
    )
    db.add(order)
    db.flush()
    notification_service.notify(
        db,
        actor.id,
        "order_confirmed_by_link",
        order_id=order.id,
        deposit_twd=order.deposit_twd,
    )
    return order


def confirmed_by(db: Session, order: Order | None) -> User | None:
    return db.get(User, order.user_id) if order is not None else None
