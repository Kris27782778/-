"""後台總覽：管理者一登入就看到的待辦數量與本月營收。

設計見 docs/08-dashboard-url-parsing-plan.md 第 4 節。

只讀資料庫，不改任何資料。每個數字的定義：

- 待處理詢價：product_requests.status = open
- 待確認訂單：orders.status = pending_review
- 待核對訂金：payment_proofs.status = pending
- 待採購：accepted 且已付訂金
- 運送中：ordered、kr_received、awaiting_consolidation、shipped_tw
- 已到貨：arrived 且尚未付清；待收尾款是這些訂單取貨時要收的金額（尾款＋台灣運費，賣貨便代收）
- 草稿報價：管理者報價的草稿與已試算
- 營收、毛利：依接單鎖價的時間（quotes.locked_at，臺灣時間）分月，排除已取消的訂單；
  成本是鎖價當下的估算（集運批次的實際運費還沒結算），所以標示「預估」。
  賣貨便運費由顧客付，不算營收。
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models.system2 import (
    AdminQuote,
    Order,
    PaymentProof,
    ProductRequest,
    Quote,
    ShippingBatch,
)
from app.schemas.system2.enums import (
    AdminQuoteStatus,
    BatchStatus,
    LogisticsStatus,
    OrderStatus,
    PaymentStatus,
    ProductRequestStatus,
    ProofStatus,
    QuoteStatus,
)
from app.services.system2 import batch_service, order_service, pricing_service
from app.services.system2.errors import ValidationFailed
from app.services.system2.fx_service import TAIPEI
from app.services.system2.permission_service import Action, Actor, require

# 運送中：已採購到 7-ELEVEN 寄出前（到店、取貨改看待收尾款）
IN_TRANSIT = (
    LogisticsStatus.PURCHASED,
    LogisticsStatus.KR_RECEIVED,
    LogisticsStatus.AWAITING_CONSOLIDATION,
    LogisticsStatus.SHIPPED_TW,
    LogisticsStatus.ARRIVED_TW,
    LogisticsStatus.PACKING,
)
MONTHS_SHOWN = 3


@dataclass(frozen=True)
class Todo:
    unsettled_batches: int  # 已寄出、還沒結算的集運批次（docs/11 第 4.3 節）
    open_requests: int
    pending_review: int
    pending_proofs: int
    to_purchase: int
    in_transit: int
    arrived_unpaid: int
    balance_due_twd: int
    draft_admin_quotes: int


@dataclass(frozen=True)
class MonthRevenue:
    month: str  # YYYY-MM（臺灣時間）
    order_count: int
    revenue_twd: int
    cost_twd: int
    gross_profit_twd: int
    margin: Decimal | None  # 沒有訂單時為空，不顯示 0%
    # 已結算集運批次的訂單：同一批訂單的預估毛利與實際毛利（docs/11 第 4.3 節）
    settled_count: int = 0
    settled_estimated_profit_twd: int = 0
    settled_actual_profit_twd: int = 0


@dataclass(frozen=True)
class RevenueReport:
    month: str
    months: list[MonthRevenue]  # 選定的月份在最前面，接著往前兩個月
    previous_month: str
    next_month: str | None  # 已經是這個月（臺灣時間）就沒有下個月
    generated_at: datetime


# ─────────────────────────── 月份 ───────────────────────────


def parse_month(value: str | None, now: datetime | None = None) -> tuple[int, int]:
    """'2026-12' → (2026, 12)；沒給就用臺灣時間的這個月。"""
    if not value:
        today = (now or datetime.now(UTC)).astimezone(TAIPEI)
        return today.year, today.month
    try:
        year, month = (int(part) for part in value.split("-"))
    except ValueError:
        raise ValidationFailed("月份格式要是 YYYY-MM，例如 2026-12", month=value) from None
    if not (2000 <= year <= 2100 and 1 <= month <= 12):
        raise ValidationFailed("月份格式要是 YYYY-MM，例如 2026-12", month=value)
    return year, month


def _shift(year: int, month: int, delta: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + delta
    return index // 12, index % 12 + 1


def _label(year: int, month: int) -> str:
    return f"{year:04d}-{month:02d}"


def month_range(year: int, month: int) -> tuple[datetime, datetime]:
    """臺灣時間那個月的開始與下個月的開始，轉成 UTC（資料庫一律存 UTC）。"""
    next_year, next_month = _shift(year, month, 1)
    start = datetime(year, month, 1, tzinfo=TAIPEI).astimezone(UTC)
    end = datetime(next_year, next_month, 1, tzinfo=TAIPEI).astimezone(UTC)
    return start, end


# ─────────────────────────── 計算 ───────────────────────────


def _count(db: Session, model, *conditions) -> int:  # type: ignore[no-untyped-def]
    return db.scalar(select(func.count()).select_from(model).where(*conditions)) or 0


def _todo(db: Session) -> Todo:
    # 待收尾款要用每筆實收的訂金計算（多付從尾款扣），付款紀錄一次載入，設定只讀一次
    # 待收尾款：7-ELEVEN 寄出後付款是「尾款待收」，管理者登記入帳前都算（取貨不等於付清）
    # 取貨付款含已確認的超重補款，補款也一次載入（docs/10 第 3.3 節）
    arrived = db.scalars(
        select(Order)
        .options(selectinload(Order.payments), selectinload(Order.charges))
        .where(
            Order.status == OrderStatus.PROCESSING,
            Order.payment_status == PaymentStatus.BALANCE_PENDING,
        )
    ).all()
    settings = pricing_service.get_pricing_settings(db)
    return Todo(
        unsettled_batches=_count(db, ShippingBatch, ShippingBatch.status == BatchStatus.SHIPPED),
        open_requests=_count(
            db, ProductRequest, ProductRequest.status == ProductRequestStatus.OPEN
        ),
        pending_review=_count(db, Order, Order.status == OrderStatus.PENDING_REVIEW),
        pending_proofs=_count(db, PaymentProof, PaymentProof.status == ProofStatus.PENDING),
        to_purchase=_count(
            db,
            Order,
            Order.status == OrderStatus.CONFIRMED,
            Order.payment_status == PaymentStatus.DEPOSIT_PAID,
        ),
        in_transit=_count(
            db,
            Order,
            Order.status == OrderStatus.PROCESSING,
            Order.logistics_status.in_(IN_TRANSIT),
        ),
        arrived_unpaid=len(arrived),
        balance_due_twd=sum(order_service.order_payment(db, o, settings).cod_twd for o in arrived),
        draft_admin_quotes=_count(
            db,
            AdminQuote,
            AdminQuote.status.in_((AdminQuoteStatus.DRAFT, AdminQuoteStatus.ESTIMATED)),
        ),
    )


def _revenue(db: Session, year: int, month: int) -> MonthRevenue:
    start, end = month_range(year, month)
    rows = db.execute(
        select(func.count(Order.id), func.sum(Quote.price_twd), func.sum(Quote.cost_twd))
        .join(Quote, Order.quote_id == Quote.id)
        .where(
            Quote.status == QuoteStatus.LOCKED,
            Quote.locked_at >= start,
            Quote.locked_at < end,
            Order.status != OrderStatus.CANCELLED,
        )
    ).one()
    count, revenue, cost = rows[0] or 0, int(rows[1] or 0), int(rows[2] or 0)
    profit = revenue - cost
    settled = db.scalars(
        order_service._order_query()
        .join(Quote, Order.quote_id == Quote.id)
        .join(ShippingBatch, Order.batch_id == ShippingBatch.id)
        .where(
            Quote.status == QuoteStatus.LOCKED,
            Quote.locked_at >= start,
            Quote.locked_at < end,
            Order.status != OrderStatus.CANCELLED,
            ShippingBatch.status == BatchStatus.SETTLED,
        )
    ).all()
    settled_estimated = settled_actual = 0
    for order in settled:
        actual = batch_service.actual_cost(db, order)
        if actual is None:
            continue
        settled_estimated += order.quote.price_twd - order.quote.cost_twd
        settled_actual += actual.gross_profit_twd
    margin = (
        (Decimal(profit) / Decimal(revenue)).quantize(Decimal("0.0001"), ROUND_HALF_UP)
        if revenue
        else None
    )
    return MonthRevenue(
        month=_label(year, month),
        order_count=count,
        revenue_twd=revenue,
        cost_twd=cost,
        gross_profit_twd=profit,
        margin=margin,
        settled_count=len(settled),
        settled_estimated_profit_twd=settled_estimated,
        settled_actual_profit_twd=settled_actual,
    )


def get_todo(db: Session, actor: Actor) -> Todo:
    """待辦數量。和月份無關，切換營收月份時不用重算。"""
    require(actor, Action.VIEW_INTERNAL_COST)
    return _todo(db)


def get_revenue(
    db: Session, actor: Actor, month: str | None = None, now: datetime | None = None
) -> RevenueReport:
    """所選月份與前兩個月的預估營收毛利。營收、成本、毛利屬於內部數字，只給管理者（C5）。

    上個月、下個月也由這裡算好，前端不自己算月份。
    """
    require(actor, Action.VIEW_INTERNAL_COST)
    now = now or datetime.now(UTC)
    year, mon = parse_month(month, now)
    current = parse_month(None, now)
    following = _shift(year, mon, 1)
    return RevenueReport(
        month=_label(year, mon),
        months=[_revenue(db, *_shift(year, mon, -i)) for i in range(MONTHS_SHOWN)],
        previous_month=_label(*_shift(year, mon, -1)),
        next_month=_label(*following) if following <= current else None,
        generated_at=now,
    )
