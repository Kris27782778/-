"""管理者報價：AI 報價助手與後台報價共用的商業規則（docs/07-admin-quotation-plan.md）。

與顧客詢價（pricing_service.calculate_quote、quotes 資料表）分開，不影響顧客下單流程。

公式（第 3.3 節，2026-12-06 確認）：

    採購成本     = 韓幣單價 × 數量 ÷ 除數
    國際運費     = 韓幣費率：重量kg × 數量 × 費率₩ ÷ 除數；台幣費率：重量kg × 數量 × 費率NT$
    境內運費分攤 = 境內運費₩ ÷ 除數，依各品項韓幣小計比例分攤（最大餘數法，合計等於總額）
    包裝、其他   = 依件數比例分攤（同上）
    品項總成本   = 以上相加
    建議單價     = ceil10( 品項總成本 ÷ 數量 ÷ (1 − 目標毛利率) )
    最終單價     = 管理者自訂單價（有填時）否則建議單價；品項售價 = 最終單價 × 數量
    合計售價     = Σ 品項售價；訂金、尾款、取貨付款沿用 pricing_service.calculate_payment

- 用毛利率公式，不是成本 × 1.15（C1）。全部用 Decimal。
- 重量不逐件進位到 1kg（整批進位留給集運）。
- 沒填的額外成本存 None＝尚未確認，計算時當 0 但不能確認報價；管理者明確填 0 才算確認。
- 所有輸入與結果都存在報價上（快照），確認後不再重算，設定或除數之後改了也不影響。
- AI 只能建立與修改草稿；確認、存進商品資料庫由管理者按按鈕（REST API）。
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_CEILING, ROUND_DOWN, Decimal
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.system2 import (
    AdminQuote,
    AdminQuoteItem,
    AdminQuotePriceChange,
    FxDivisor,
    ProductVariant,
    WeightEstimate,
)
from app.schemas.system2.enums import (
    AdminQuoteStatus,
    FreightCurrency,
    ShippingClass,
    WeightType,
)
from app.services.system2 import fx_service, pricing_service, product_service
from app.services.system2.errors import (
    BelowCost,
    CannotQuote,
    InvalidTransition,
    NotFound,
    ValidationFailed,
)
from app.services.system2.permission_service import Action, Actor, require
from app.services.system2.product_service import VariantInput

MAX_ITEMS = 20
MAX_QTY = pricing_service.MAX_QTY
MAX_PRICE_KRW = product_service.MAX_PRICE_KRW
MAX_WEIGHT_G = product_service.MAX_WEIGHT_G
MAX_DIVISOR = Decimal(1000)
MAX_FREIGHT_RATE = Decimal(1_000_000)
MAX_COST = 1_000_000  # 境內運費（₩）、包裝、其他成本（NT$）的上限
MAX_PRICE_TWD = 10_000_000
PRICE_STEP = pricing_service.PRICE_STEP

EDITABLE: Final = frozenset({AdminQuoteStatus.DRAFT, AdminQuoteStatus.ESTIMATED})
CANCELLABLE: Final = EDITABLE | {AdminQuoteStatus.CONFIRMED}

_ONE = Decimal(1)
_CENT = Decimal("0.01")
_MARGIN_PLACES = Decimal("0.0001")


class _Unset:
    """參數沒傳（和「傳了 None＝清空」分開）。"""

    def __repr__(self) -> str:
        return "UNSET"


UNSET: Final = _Unset()


# ─────────────────────────── 輸入 ───────────────────────────


@dataclass(frozen=True)
class WeightInput:
    """重量三選一：weight_g（附類型與來源）、備用重量表 weight_estimate_id。"""

    weight_g: int | None = None
    weight_type: WeightType = WeightType.OFFICIAL
    weight_source: str = ""
    weight_estimate_id: int | None = None

    @property
    def given(self) -> bool:
        return self.weight_g is not None or self.weight_estimate_id is not None


@dataclass(frozen=True)
class ItemInput:
    """一個品項：已建檔的規格（variant_id），或管理者手動輸入的暫存商品。

    已建檔的規格會帶入商品資料、價格與重量；有填 price_krw、重量時以管理者輸入為準。
    """

    qty: int = 1
    variant_id: int | None = None
    # 暫存商品（variant_id 為空時必填：名稱、品牌、平台、分類、來源網址、運費分類）
    product_name: str = ""
    brand: str = ""
    platform: str = ""
    category: str = ""
    spec: str = ""
    shipping_class: ShippingClass | None = None
    source_url: str = ""
    image_url: str | None = None
    checked_at: datetime | None = None
    high_risk: bool | None = None
    price_krw: int | None = None
    weight: WeightInput = WeightInput()


# ─────────────────────────── 檢查 ───────────────────────────


def _text(value: str, label: str, max_len: int, *, required: bool = True) -> str:
    value = (value or "").strip()
    if required and not value:
        raise ValidationFailed(f"{label}必填")
    if len(value) > max_len:
        raise ValidationFailed(f"{label}不能超過 {max_len} 字")
    return value


def _check_qty(qty: int) -> int:
    if not 1 <= qty <= MAX_QTY:
        raise ValidationFailed(f"數量必須在 1～{MAX_QTY} 之間")
    return qty


def _check_price_krw(price: int) -> int:
    if not 0 < price <= MAX_PRICE_KRW:
        raise ValidationFailed("韓幣價格不正確")
    return price


def _check_divisor(value: Decimal | float | str) -> Decimal:
    divisor = Decimal(str(value)).quantize(Decimal("0.001"))
    if not Decimal(0) < divisor <= MAX_DIVISOR:
        raise ValidationFailed("採購除數不正確")
    return divisor


def _check_rate(value: Decimal | float | str) -> Decimal:
    rate = Decimal(str(value)).quantize(_CENT)
    if not Decimal(0) < rate <= MAX_FREIGHT_RATE:
        raise ValidationFailed("國際運費費率必須大於 0")
    return rate


def _check_cost(value: int, label: str) -> int:
    if not 0 <= value <= MAX_COST:
        raise ValidationFailed(f"{label}不正確")
    return value


# ─────────────────────────── 讀取 ───────────────────────────


def _query():  # type: ignore[no-untyped-def]
    return select(AdminQuote).options(
        selectinload(AdminQuote.items).selectinload(AdminQuoteItem.price_changes)
    )


def refresh_expiry(quote: AdminQuote, now: datetime | None = None) -> bool:
    """已確認的報價超過有效期限就改成 expired。回傳是否有改。"""
    now = now or datetime.now(UTC)
    if (
        quote.status == AdminQuoteStatus.CONFIRMED
        and quote.valid_until is not None
        and quote.valid_until < now
    ):
        quote.status = AdminQuoteStatus.EXPIRED
        return True
    return False


def get_quote(
    db: Session, actor: Actor, quote_id: int, *, now: datetime | None = None
) -> AdminQuote:
    require(actor, Action.MANAGE_ADMIN_QUOTES)
    quote = db.scalar(_query().where(AdminQuote.id == quote_id))
    if quote is None:
        raise NotFound("找不到這張報價", quote_id=quote_id)
    if refresh_expiry(quote, now):
        db.commit()
    return quote


def list_quotes(
    db: Session,
    actor: Actor,
    *,
    status: AdminQuoteStatus | None = None,
    limit: int = 50,
    now: datetime | None = None,
) -> list[AdminQuote]:
    require(actor, Action.MANAGE_ADMIN_QUOTES)
    quotes = list(
        db.scalars(_query().order_by(AdminQuote.id.desc()).limit(max(1, min(limit, 200))))
    )
    if any([refresh_expiry(q, now) for q in quotes]):
        db.commit()
    if status is not None:
        quotes = [q for q in quotes if q.status == status]
    return quotes


def _editable(db: Session, actor: Actor, quote_id: int) -> AdminQuote:
    quote = get_quote(db, actor, quote_id)
    if quote.status not in EDITABLE:
        raise InvalidTransition("已確認、過期或取消的報價不能修改，請建立新報價")
    return quote


def _item_of(quote: AdminQuote, item_id: int) -> AdminQuoteItem:
    for item in quote.items:
        if item.id == item_id:
            return item
    raise NotFound("這張報價沒有這個品項", item_id=item_id)


# ─────────────────────────── 計算 ───────────────────────────


def allocate(total: Decimal, weights: Sequence[Decimal]) -> list[Decimal]:
    """依比例分攤到分（0.01），最大餘數法，分攤結果加總一定等於 total。

    權重全為 0 時平均分攤。
    """
    if not weights:
        return []
    cents = int((total / _CENT).to_integral_value())
    weights = [max(w, Decimal(0)) for w in weights]
    weight_sum = sum(weights, Decimal(0))
    if weight_sum == 0:
        weights = [_ONE] * len(weights)
        weight_sum = Decimal(len(weights))
    exact = [Decimal(cents) * w / weight_sum for w in weights]
    floors = [int(e.to_integral_value(rounding=ROUND_DOWN)) for e in exact]
    remainder = cents - sum(floors)
    order = sorted(range(len(exact)), key=lambda i: (-(exact[i] - floors[i]), i))
    for i in order[:remainder]:
        floors[i] += 1
    return [Decimal(c) * _CENT for c in floors]


def _ceil10(value: Decimal) -> int:
    return int((value / PRICE_STEP).to_integral_value(rounding=ROUND_CEILING)) * PRICE_STEP


def is_complete(item: AdminQuoteItem) -> bool:
    return bool(item.unit_price_krw) and bool(item.unit_weight_g)


def item_target_margin(quote: AdminQuote, item: AdminQuoteItem) -> Decimal:
    if quote.margin_override is not None:
        return Decimal(quote.margin_override)
    if item.high_risk or item.weight_type == WeightType.ESTIMATED:
        return Decimal(quote.high_risk_margin)
    return Decimal(quote.default_margin)


def recalculate(quote: AdminQuote) -> None:
    """用報價上存的輸入重算所有金額（只在 draft／estimated 時呼叫）。"""
    divisor = Decimal(quote.divisor_value)
    items = list(quote.items)
    domestic_twd = Decimal(quote.domestic_shipping_krw or 0) / divisor
    krw_subtotals = [Decimal((i.unit_price_krw or 0) * i.qty) for i in items]
    qtys = [Decimal(i.qty) for i in items]
    domestic = allocate(domestic_twd, krw_subtotals)
    packaging = allocate(Decimal(quote.packaging_twd or 0), qtys)
    other = allocate(Decimal(quote.other_cost_twd or 0), qtys)

    total_cost = Decimal(0)
    price = 0
    for item, dom, pack, oth in zip(items, domestic, packaging, other, strict=True):
        item.domestic_share_twd = dom
        item.packaging_share_twd = pack
        item.other_share_twd = oth
        item.target_margin = item_target_margin(quote, item)
        if not is_complete(item):
            item.purchase_cost_twd = Decimal(0)
            item.intl_freight_twd = Decimal(0)
            item.total_cost_twd = dom + pack + oth
            item.suggested_unit_price_twd = 0
            item.final_unit_price_twd = 0
            item.line_price_twd = 0
            item.gross_profit_twd = Decimal(0)
            item.actual_margin = None
            continue
        weight_kg = Decimal(item.unit_weight_g or 0) / 1000 * item.qty
        purchase = Decimal(item.unit_price_krw or 0) * item.qty / divisor
        rate = Decimal(item.freight_rate)
        freight = (
            weight_kg * rate / divisor
            if item.freight_currency == FreightCurrency.KRW
            else weight_kg * rate
        )
        cost = purchase + freight + dom + pack + oth
        suggested = _ceil10(cost / item.qty / (_ONE - item.target_margin))
        final_unit = item.final_price_override_twd or suggested
        line_price = final_unit * item.qty
        gross = Decimal(line_price) - cost

        item.purchase_cost_twd = purchase.quantize(_CENT)
        item.intl_freight_twd = freight.quantize(_CENT)
        item.total_cost_twd = cost.quantize(_CENT)
        item.suggested_unit_price_twd = suggested
        item.final_unit_price_twd = final_unit
        item.line_price_twd = line_price
        item.gross_profit_twd = gross.quantize(_CENT)
        item.actual_margin = (gross / line_price).quantize(_MARGIN_PLACES)
        total_cost += cost
        price += line_price

    complete = bool(items) and all(is_complete(i) for i in items)
    quote.status = AdminQuoteStatus.ESTIMATED if complete else AdminQuoteStatus.DRAFT
    if not complete:
        price = 0
        total_cost = sum((Decimal(i.total_cost_twd) for i in items), Decimal(0))
    quote.total_cost_twd = total_cost.quantize(_CENT)
    quote.price_twd = price
    if price > 0:
        gross_total = Decimal(price) - total_cost
        quote.gross_profit_twd = gross_total.quantize(_CENT)
        quote.actual_margin = (gross_total / price).quantize(_MARGIN_PLACES)
        payment = pricing_service.calculate_payment(
            price, deposit_rate=Decimal(quote.deposit_rate), tw_shipping_twd=quote.tw_shipping_twd
        )
        quote.deposit_twd = payment.deposit_twd
        quote.balance_twd = payment.balance_twd
        quote.cod_twd = payment.cod_twd
    else:
        quote.gross_profit_twd = Decimal(0)
        quote.actual_margin = None
        quote.deposit_twd = quote.balance_twd = quote.cod_twd = 0
    quote.updated_at = datetime.now(UTC)


# ─────────────────────────── 提醒與確認條件 ───────────────────────────


def _label(item: AdminQuoteItem) -> str:
    return f"{item.product_name}（{item.spec}）"


def warnings(quote: AdminQuote) -> list[str]:
    """給管理者看的提醒（不擋操作）。"""
    out: list[str] = []
    for item in quote.items:
        if not is_complete(item):
            continue
        if Decimal(item.gross_profit_twd) < 0:
            out.append(f"{_label(item)} 的售價低於成本")
        elif item.actual_margin is not None and Decimal(item.actual_margin) < Decimal(
            item.target_margin
        ):
            out.append(
                f"{_label(item)} 的實際毛利率 {Decimal(item.actual_margin):.1%} "
                f"低於目標 {Decimal(item.target_margin):.0%}"
            )
        if item.weight_type == WeightType.ESTIMATED:
            out.append(f"{_label(item)} 的重量是估算值")
    if quote.divisor_id is None:
        out.append("目前用的是試算除數，不能確認報價")
    return out


def confirm_blockers(quote: AdminQuote, now: datetime | None = None) -> list[str]:
    """確認報價前必須解決的問題；空的才能確認。"""
    now = now or datetime.now(UTC)
    out: list[str] = []
    if quote.status not in EDITABLE:
        return ["這張報價已經確認、過期或取消"]
    for item in quote.items:
        if not item.unit_price_krw:
            out.append(f"{_label(item)} 還沒有韓幣價格")
        elif not item.price_confirmed:
            out.append(f"{_label(item)} 的韓幣價格尚未確認")
        if not item.unit_weight_g:
            out.append(f"{_label(item)} 還沒有重量")
    if not quote.items:
        out.append("報價沒有任何品項")
    if quote.divisor_id is None:
        out.append("使用試算除數，請改用今天確認的除數")
    elif quote.divisor_confirmed_at is None or fx_service.taipei_date(
        quote.divisor_confirmed_at
    ) != fx_service.taipei_date(now):
        out.append("除數不是今天確認的，請先確認當日除數再套用到這張報價")
    if quote.domestic_shipping_krw is None:
        out.append("韓國境內運費尚未確認（沒有運費請填 0）")
    if quote.packaging_twd is None:
        out.append("包裝成本尚未確認（沒有請填 0）")
    if quote.other_cost_twd is None:
        out.append("其他成本尚未確認（沒有請填 0）")
    return out


# ─────────────────────────── 建立品項 ───────────────────────────


def _default_freight(db: Session, shipping_class: ShippingClass) -> tuple[FreightCurrency, Decimal]:
    settings = pricing_service.get_pricing_settings(db)
    if settings.admin_freight_twd_per_kg is not None:
        return FreightCurrency.TWD, Decimal(settings.admin_freight_twd_per_kg)
    rates = pricing_service.get_shipping_rates(db)
    if shipping_class not in rates:
        raise CannotQuote(f"尚未設定「{shipping_class}」分類的國際運費")
    return FreightCurrency.KRW, Decimal(rates[shipping_class])


def _apply_freight(db: Session, quote: AdminQuote, item: AdminQuoteItem) -> None:
    if quote.freight_currency is not None and quote.freight_rate is not None:
        item.freight_currency = FreightCurrency(quote.freight_currency)
        item.freight_rate = Decimal(quote.freight_rate)
    else:
        item.freight_currency, item.freight_rate = _default_freight(db, item.shipping_class)


def _apply_weight(db: Session, item: AdminQuoteItem, weight: WeightInput) -> None:
    if weight.weight_estimate_id is not None:
        estimate = db.get(WeightEstimate, weight.weight_estimate_id)
        if estimate is None:
            raise NotFound("找不到這個備用重量品項")
        item.unit_weight_g = estimate.weight_g
        item.weight_type = WeightType.ESTIMATED
        item.weight_source = f"備用重量表：{estimate.category}／{estimate.item_type}"
        return
    if weight.weight_g is None:
        return
    if not 0 < weight.weight_g <= MAX_WEIGHT_G:
        raise ValidationFailed("重量不正確")
    source = (weight.weight_source or "").strip()
    if weight.weight_type == WeightType.ESTIMATED and not source:
        raise ValidationFailed("估算的重量要寫明怎麼估的")
    item.unit_weight_g = weight.weight_g
    item.weight_type = weight.weight_type
    item.weight_source = (source or "管理者輸入")[:200]


def _set_admin_price(item: AdminQuoteItem, price_krw: int) -> None:
    item.unit_price_krw = _check_price_krw(price_krw)
    item.price_confirmed = True
    item.price_source = "管理者輸入"


def _new_item(db: Session, quote: AdminQuote, data: ItemInput) -> AdminQuoteItem:
    item = AdminQuoteItem(qty=_check_qty(data.qty), final_price_override_twd=None)
    if data.variant_id is not None:
        variant = db.scalar(
            select(ProductVariant)
            .options(selectinload(ProductVariant.product))
            .where(ProductVariant.id == data.variant_id)
        )
        if variant is None:
            raise NotFound("找不到這個商品規格", variant_id=data.variant_id)
        product = variant.product
        item.variant_id = variant.id
        item.product_name = product.name
        item.brand = product.brand
        item.platform = product.platform
        item.category = product.category
        item.spec = variant.spec
        item.shipping_class = product.shipping_class
        item.high_risk = product.high_risk if data.high_risk is None else data.high_risk
        item.source_url = product.source_url
        item.image_url = product.image_url
        item.checked_at = product.checked_at
        item.unit_price_krw = variant.price_krw
        item.price_confirmed = variant.price_verified
        item.price_source = (
            "商品資料庫（已確認）" if variant.price_verified else "商品資料庫（未確認）"
        )
        item.unit_weight_g = variant.weight_g
        item.weight_type = variant.weight_type
        item.weight_source = variant.weight_source
    else:
        if data.shipping_class is None:
            raise ValidationFailed("暫存商品要選運費分類（服飾鞋包／美妝雜貨／食品保健）")
        item.product_name = _text(data.product_name, "商品名稱", 200)
        item.brand = _text(data.brand, "品牌", 80)
        item.platform = _text(data.platform, "平台", 30)
        item.category = _text(data.category, "分類", 50)
        item.spec = _text(data.spec, "規格", 120, required=False) or "單一規格"
        item.shipping_class = ShippingClass(data.shipping_class)
        item.high_risk = bool(data.high_risk)
        # 憲法第三條第 6 款：商品資料要有來源網址與查詢時間
        item.source_url = product_service.validate_source_url(data.source_url)
        item.image_url = product_service.validate_image_url(data.image_url)
        item.checked_at = data.checked_at or datetime.now(UTC)
        item.unit_price_krw = None
        item.price_confirmed = False
        item.price_source = ""
        item.unit_weight_g = None
        item.weight_type = WeightType.ESTIMATED
        item.weight_source = ""
    if data.price_krw is not None:
        _set_admin_price(item, data.price_krw)
    _apply_weight(db, item, data.weight)
    _apply_freight(db, quote, item)
    item.target_margin = Decimal(quote.default_margin)
    return item


# ─────────────────────────── 寫入 ───────────────────────────


def create_quote(
    db: Session,
    actor: Actor,
    items: Sequence[ItemInput],
    *,
    customer_label: str = "",
    divisor_value: Decimal | float | str | None = None,
    margin: Decimal | float | str | None = None,
) -> AdminQuote:
    """建立報價草稿。除數預設用最近一次確認的；有填 divisor_value 就是試算除數。"""
    require(actor, Action.MANAGE_ADMIN_QUOTES)
    if not items:
        raise ValidationFailed("至少要有一個品項")
    if len(items) > MAX_ITEMS:
        raise ValidationFailed(f"一張報價最多 {MAX_ITEMS} 個品項")
    settings = pricing_service.get_pricing_settings(db)
    quote = AdminQuote(
        created_by=actor.id,
        status=AdminQuoteStatus.DRAFT,
        customer_label=_text(customer_label, "顧客稱呼", 80, required=False),
        internal_note="",
        default_margin=Decimal(settings.target_margin),
        high_risk_margin=Decimal(settings.high_risk_margin),
        margin_override=pricing_service.validate_margin(margin) if margin is not None else None,
        deposit_rate=Decimal(settings.deposit_rate),
        tw_shipping_twd=settings.tw_shipping_twd,
        valid_days=settings.admin_quote_valid_days,
        packaging_twd=settings.packaging_twd,  # 設定頁的值算已確認
        domestic_shipping_krw=None,
        other_cost_twd=None,
        other_cost_note="",
    )
    if divisor_value is None:
        _use_divisor(quote, fx_service.require_latest_divisor(db))
    else:
        _use_trial_divisor(quote, divisor_value)
    quote.items = []
    for position, data in enumerate(items):
        item = _new_item(db, quote, data)
        item.position = position
        quote.items.append(item)
    recalculate(quote)
    db.add(quote)
    db.commit()
    return get_quote(db, actor, quote.id)


def _use_divisor(quote: AdminQuote, divisor: FxDivisor) -> None:
    quote.divisor_id = divisor.id
    quote.divisor_value = Decimal(divisor.value)
    quote.divisor_source = divisor.source[:100]
    quote.divisor_confirmed_at = divisor.confirmed_at


def _use_trial_divisor(quote: AdminQuote, value: Decimal | float | str) -> None:
    quote.divisor_id = None
    quote.divisor_value = _check_divisor(value)
    quote.divisor_source = "管理者試算（未確認）"
    quote.divisor_confirmed_at = None


def update_quote(
    db: Session,
    actor: Actor,
    quote_id: int,
    *,
    customer_label: Any = UNSET,
    internal_note: Any = UNSET,
    divisor_value: Any = UNSET,
    use_latest_divisor: bool = False,
    freight_currency: Any = UNSET,
    freight_rate: Any = UNSET,
    domestic_shipping_krw: Any = UNSET,
    packaging_twd: Any = UNSET,
    other_cost_twd: Any = UNSET,
    other_cost_note: Any = UNSET,
    margin: Any = UNSET,
) -> AdminQuote:
    """修改整張報價的參數並重算。傳 None 代表清空（回到預設或「尚未確認」）。"""
    quote = _editable(db, actor, quote_id)
    if customer_label is not UNSET:
        quote.customer_label = _text(customer_label or "", "顧客稱呼", 80, required=False)
    if internal_note is not UNSET:
        quote.internal_note = _text(internal_note or "", "內部備註", 1000, required=False)
    if use_latest_divisor:
        if divisor_value not in (UNSET, None):
            raise ValidationFailed("不能同時指定試算除數與套用最新除數")
        _use_divisor(quote, fx_service.require_latest_divisor(db))
    elif divisor_value is not UNSET:
        if divisor_value is None:
            _use_divisor(quote, fx_service.require_latest_divisor(db))
        else:
            _use_trial_divisor(quote, divisor_value)
    if freight_currency is not UNSET or freight_rate is not UNSET:
        currency = None if freight_currency is UNSET else freight_currency
        rate = None if freight_rate is UNSET else freight_rate
        if (currency is None) != (rate is None):
            raise ValidationFailed("國際運費的幣別與費率要一起填，或一起清空")
        quote.freight_currency = FreightCurrency(currency) if currency is not None else None
        quote.freight_rate = _check_rate(rate) if rate is not None else None
        for item in quote.items:
            _apply_freight(db, quote, item)
    if domestic_shipping_krw is not UNSET:
        quote.domestic_shipping_krw = (
            None
            if domestic_shipping_krw is None
            else _check_cost(int(domestic_shipping_krw), "韓國境內運費")
        )
    if packaging_twd is not UNSET:
        quote.packaging_twd = (
            None if packaging_twd is None else _check_cost(int(packaging_twd), "包裝成本")
        )
    if other_cost_twd is not UNSET:
        quote.other_cost_twd = (
            None if other_cost_twd is None else _check_cost(int(other_cost_twd), "其他成本")
        )
    if other_cost_note is not UNSET:
        quote.other_cost_note = _text(other_cost_note or "", "其他成本說明", 200, required=False)
    if margin is not UNSET:
        quote.margin_override = None if margin is None else pricing_service.validate_margin(margin)
    recalculate(quote)
    db.commit()
    return get_quote(db, actor, quote.id)


def add_item(db: Session, actor: Actor, quote_id: int, data: ItemInput) -> AdminQuote:
    quote = _editable(db, actor, quote_id)
    if len(quote.items) >= MAX_ITEMS:
        raise ValidationFailed(f"一張報價最多 {MAX_ITEMS} 個品項")
    item = _new_item(db, quote, data)
    item.position = max((i.position for i in quote.items), default=-1) + 1
    quote.items.append(item)
    recalculate(quote)
    db.commit()
    return get_quote(db, actor, quote.id)


def update_item(
    db: Session,
    actor: Actor,
    quote_id: int,
    item_id: int,
    *,
    qty: int | None = None,
    price_krw: int | None = None,
    weight: WeightInput | None = None,
    high_risk: bool | None = None,
    spec: str | None = None,
) -> AdminQuote:
    """修改品項的數量、韓幣價格、重量、高風險標記、規格文字。"""
    quote = _editable(db, actor, quote_id)
    item = _item_of(quote, item_id)
    if qty is not None:
        item.qty = _check_qty(qty)
    if price_krw is not None:
        _set_admin_price(item, price_krw)
    if weight is not None and weight.given:
        _apply_weight(db, item, weight)
    if high_risk is not None:
        item.high_risk = high_risk
    if spec is not None:
        item.spec = _text(spec, "規格", 120)
    recalculate(quote)
    db.commit()
    return get_quote(db, actor, quote.id)


def remove_item(db: Session, actor: Actor, quote_id: int, item_id: int) -> AdminQuote:
    quote = _editable(db, actor, quote_id)
    item = _item_of(quote, item_id)
    if len(quote.items) == 1:
        raise ValidationFailed("報價至少要有一個品項；不需要這張報價請取消")
    quote.items.remove(item)
    recalculate(quote)
    db.commit()
    return get_quote(db, actor, quote.id)


def set_final_price(
    db: Session,
    actor: Actor,
    quote_id: int,
    item_id: int,
    *,
    unit_price_twd: int | None,
    reason: str,
    allow_below_cost: bool = False,
) -> AdminQuote:
    """管理者自訂每件售價（None＝改回系統建議售價）。必須寫原因，每次都留紀錄。

    低於成本時要 allow_below_cost=True 才能存（前端再確認一次）。
    """
    quote = _editable(db, actor, quote_id)
    item = _item_of(quote, item_id)
    if not is_complete(item):
        raise CannotQuote(f"{_label(item)} 還缺價格或重量，算不出建議售價")
    reason = _text(reason, "修改原因", 200)
    if unit_price_twd is not None and not 0 < unit_price_twd <= MAX_PRICE_TWD:
        raise ValidationFailed("售價不正確")
    if unit_price_twd == item.final_price_override_twd:
        raise ValidationFailed("售價沒有改變")
    old_price = item.final_unit_price_twd
    item.final_price_override_twd = unit_price_twd
    recalculate(quote)
    if Decimal(item.gross_profit_twd) < 0 and not allow_below_cost:
        db.rollback()
        raise BelowCost(
            f"{_label(item)} 的售價低於成本，確定要這樣報價嗎？",
            item_id=item.id,
        )
    item.price_changes.append(
        AdminQuotePriceChange(
            old_price_twd=old_price,
            new_price_twd=unit_price_twd,
            suggested_price_twd=item.suggested_unit_price_twd,
            reason=reason,
            changed_by=actor.id,
        )
    )
    db.commit()
    return get_quote(db, actor, quote.id)


def confirm_quote(
    db: Session, actor: Actor, quote_id: int, *, now: datetime | None = None
) -> AdminQuote:
    """管理者確認報價：之後不能再改，有效期限從現在算起。"""
    now = now or datetime.now(UTC)
    quote = _editable(db, actor, quote_id)
    blockers = confirm_blockers(quote, now)
    if blockers:
        raise CannotQuote("還不能確認報價：" + "；".join(blockers), blockers=blockers)
    quote.status = AdminQuoteStatus.CONFIRMED
    quote.confirmed_by = actor.id
    quote.confirmed_at = now
    quote.valid_until = now + timedelta(days=quote.valid_days)
    db.commit()
    return get_quote(db, actor, quote.id, now=now)


def cancel_quote(db: Session, actor: Actor, quote_id: int) -> AdminQuote:
    quote = get_quote(db, actor, quote_id)
    if quote.status not in CANCELLABLE:
        raise InvalidTransition("這張報價不能取消")
    quote.status = AdminQuoteStatus.CANCELLED
    quote.cancelled_at = datetime.now(UTC)
    db.commit()
    return get_quote(db, actor, quote.id)


def save_item_as_product(
    db: Session, actor: Actor, quote_id: int, item_id: int, *, listed: bool = False
) -> AdminQuote:
    """暫存商品存進商品資料庫（product_service.create_product），價格標記為管理者已確認。

    預設不上架（不出現在商品牆），管理者之後在商品管理決定。不改變報價金額，已確認的報價也可以存。
    """
    require(actor, Action.MANAGE_PRODUCTS)
    quote = get_quote(db, actor, quote_id)
    item = _item_of(quote, item_id)
    if item.variant_id is not None:
        raise ValidationFailed("這個品項已經在商品資料庫")
    if not is_complete(item):
        raise CannotQuote(f"{_label(item)} 還缺價格或重量，不能存進商品資料庫")
    product = product_service.create_product(
        db,
        actor,
        name=item.product_name,
        brand=item.brand,
        platform=item.platform,
        category=item.category,
        shipping_class=item.shipping_class,
        source_url=item.source_url,
        checked_at=item.checked_at,
        high_risk=item.high_risk,
        image_url=item.image_url,
        listed=listed,
        note=f"由管理者報價 #{quote.id} 建立",
        variants=[
            VariantInput(
                spec=item.spec,
                price_krw=int(item.unit_price_krw or 0),
                weight_g=item.unit_weight_g,
                weight_type=item.weight_type,
                weight_source=item.weight_source or "管理者輸入",
                price_verified=True,
            )
        ],
    )
    quote = get_quote(db, actor, quote_id)
    item = _item_of(quote, item_id)
    item.variant_id = product.variants[0].id
    item.price_confirmed = True
    db.commit()
    return get_quote(db, actor, quote.id)
