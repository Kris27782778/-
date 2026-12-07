"""報價計算：韓幣價格 → 台幣售價、訂金、尾款、貨到付款。

公式（docs/03-technical-architecture.md「計價規則」，2026-12-01 與 A 負責人確認）：

    品項成本 = (韓幣價格 + 重量kg × 該分類國際運費₩/kg) × 數量 ÷ 採購除數
    售價     = ceil10( Σ 品項成本 ÷ (1 − 品項毛利率) + 平台手續費 ÷ (1 − 預設毛利率) )
    訂金     = ceil(售價 × 50%)，尾款 = 售價 − 訂金
    貨到付款 = 尾款 + 賣貨便運費 NT$38

- 用毛利率公式（成本 ÷ (1 − 毛利率)），不是成本 × 1.15（C1）。
- 品項毛利率：預設 15%；重量是估算、或商品被標為高風險時用 18%；管理者審核單筆訂單時
  可以拉一個值覆寫全部品項。範圍一律 10%～30%。
- 重量不在單件進位到 1kg，整批進位在集運結算處理。
- 價格未經管理者確認、沒有重量的規格不能報價（憲法第三條第 6 款）。
- 全部用 Decimal 計算，避免浮點誤差。
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.system2 import (
    FxDivisor,
    PricingSettings,
    ProductVariant,
    Quote,
    QuoteItem,
    ShippingRate,
)
from app.schemas.system2.cards import (
    CardLine,
    CardSurcharge,
    PaymentBreakdown,
    QuoteCard,
    SellerQuoteCard,
)
from app.schemas.system2.enums import FreightCurrency, QuoteStatus, ShippingClass, WeightType
from app.services.system2.errors import CannotQuote, NotFound, ValidationFailed
from app.services.system2.fx_service import require_latest_divisor
from app.services.system2.permission_service import Action, Actor, require

MARGIN_MIN = Decimal("0.10")
MARGIN_MAX = Decimal("0.30")
PRICE_STEP = 10  # 售價無條件進位到 NT$10
MAX_QTY = 99

_ONE = Decimal(1)
_MARGIN_PLACES = Decimal("0.0001")


# ─────────────────────────── 資料結構 ───────────────────────────


@dataclass(frozen=True)
class LineInput:
    variant_id: int
    qty: int


@dataclass(frozen=True)
class PricedLine:
    variant: ProductVariant
    qty: int
    unit_price_krw: int
    unit_weight_g: int
    weight_type: WeightType
    shipping_krw_per_kg: int
    target_margin: Decimal
    cost_twd: Decimal  # 內部資料，不可給顧客（C5）

    @property
    def surcharge(self) -> CardSurcharge | None:
        """規格上的超重補款條件，下單時複製到 quote_items（docs/10 第 3.1 節）。"""
        terms = self.variant.surcharge
        return CardSurcharge.model_validate(terms) if terms else None


@dataclass(frozen=True)
class Payment:
    """顧客要付的金額。to_card() 轉成卡片格式，卡片會再檢查一次彼此一致。"""

    price_twd: int
    deposit_twd: int
    balance_twd: int
    tw_shipping_twd: int
    cod_twd: int
    surcharge_twd: int = 0  # 已確認的超重補款，取貨時和尾款一起付

    def to_card(self) -> PaymentBreakdown:
        return PaymentBreakdown(
            price_twd=self.price_twd,
            deposit_twd=self.deposit_twd,
            balance_twd=self.balance_twd,
            tw_shipping_twd=self.tw_shipping_twd,
            cod_twd=self.cod_twd,
            surcharge_twd=self.surcharge_twd,
        )


@dataclass(frozen=True)
class QuoteCalculation:
    lines: list[PricedLine]
    divisor: FxDivisor
    cost_twd: int
    price_twd: int
    target_margin: Decimal  # 各品項加權後的目標毛利率
    actual_margin: Decimal  # 進位後的實際毛利率
    margin_override: Decimal | None
    payment: Payment

    @property
    def weight_is_estimated(self) -> bool:
        return any(line.weight_type == WeightType.ESTIMATED for line in self.lines)


# ─────────────────────────── 設定 ───────────────────────────


def validate_margin(value: Decimal | float | str) -> Decimal:
    """毛利率拉桿的範圍檢查（10%～30%），回傳四位小數。"""
    margin = Decimal(str(value)).quantize(_MARGIN_PLACES)
    if not MARGIN_MIN <= margin <= MARGIN_MAX:
        raise ValidationFailed(
            f"毛利率必須在 {MARGIN_MIN:.0%}～{MARGIN_MAX:.0%} 之間", margin=str(margin)
        )
    return margin


def get_pricing_settings(db: Session) -> PricingSettings:
    settings = db.scalar(select(PricingSettings).order_by(PricingSettings.id.desc()).limit(1))
    if settings is None:
        raise CannotQuote("尚未設定計價參數，暫時無法報價")
    return settings


def list_shipping_rates(db: Session) -> list[ShippingRate]:
    return list(db.scalars(select(ShippingRate).order_by(ShippingRate.id)))


def get_shipping_rates(db: Session) -> dict[ShippingClass, int]:
    return {r.shipping_class: r.krw_per_kg for r in db.scalars(select(ShippingRate))}


def update_pricing_settings(
    db: Session,
    actor: Actor,
    *,
    target_margin: Decimal | None = None,
    high_risk_margin: Decimal | None = None,
    deposit_rate: Decimal | None = None,
    tw_shipping_twd: int | None = None,
    platform_fee_twd: int | None = None,
    packaging_twd: int | None = None,
    admin_quote_valid_days: int | None = None,
    admin_freight_twd_per_kg: Decimal | None = None,
    clear_admin_freight: bool = False,
) -> PricingSettings:
    """後台設定頁的拉桿與欄位。只改有傳的欄位，記錄修改者。

    packaging_twd、admin_quote_valid_days、admin_freight_twd_per_kg 只用在管理者報價；
    admin_freight_twd_per_kg 有值時管理者報價預設用台幣運費，clear_admin_freight 改回分類韓幣費率。
    """
    require(actor, Action.UPDATE_SETTINGS)
    settings = get_pricing_settings(db)
    if target_margin is not None:
        settings.target_margin = validate_margin(target_margin)
    if high_risk_margin is not None:
        settings.high_risk_margin = validate_margin(high_risk_margin)
    if deposit_rate is not None:
        rate = Decimal(str(deposit_rate))
        if not Decimal(0) < rate <= _ONE:
            raise ValidationFailed("訂金比例必須大於 0、不超過 100%")
        settings.deposit_rate = rate
    if tw_shipping_twd is not None:
        if tw_shipping_twd < 0:
            raise ValidationFailed("台灣運費不能是負數")
        settings.tw_shipping_twd = tw_shipping_twd
    if platform_fee_twd is not None:
        if platform_fee_twd < 0:
            raise ValidationFailed("平台手續費不能是負數")
        settings.platform_fee_twd = platform_fee_twd
    if packaging_twd is not None:
        if packaging_twd < 0:
            raise ValidationFailed("包裝成本不能是負數")
        settings.packaging_twd = packaging_twd
    if admin_quote_valid_days is not None:
        if not 1 <= admin_quote_valid_days <= 60:
            raise ValidationFailed("報價有效天數必須在 1～60 天之間")
        settings.admin_quote_valid_days = admin_quote_valid_days
    if clear_admin_freight:
        settings.admin_freight_twd_per_kg = None
    elif admin_freight_twd_per_kg is not None:
        rate = Decimal(str(admin_freight_twd_per_kg))
        if rate <= 0:
            raise ValidationFailed("國際運費必須大於 0")
        settings.admin_freight_twd_per_kg = rate
    settings.updated_by = actor.id
    settings.updated_at = datetime.now(UTC)
    db.commit()
    db.refresh(settings)
    return settings


def update_shipping_rate(
    db: Session, actor: Actor, shipping_class: ShippingClass, krw_per_kg: int
) -> ShippingRate:
    require(actor, Action.UPDATE_SETTINGS)
    if krw_per_kg <= 0:
        raise ValidationFailed("國際運費必須大於 0")
    rate = db.scalar(select(ShippingRate).where(ShippingRate.shipping_class == shipping_class))
    if rate is None:
        rate = ShippingRate(shipping_class=shipping_class, krw_per_kg=krw_per_kg)
        db.add(rate)
    rate.krw_per_kg = krw_per_kg
    rate.updated_by = actor.id
    rate.updated_at = datetime.now(UTC)
    db.commit()
    db.refresh(rate)
    return rate


# ─────────────────────────── 計算 ───────────────────────────


def _ceil_to(value: Decimal, step: int) -> int:
    return int((value / step).to_integral_value(rounding=ROUND_CEILING)) * step


def _merge_lines(items: Iterable[LineInput]) -> list[LineInput]:
    """同一個規格出現兩次時合併數量，並檢查數量範圍。"""
    merged: dict[int, int] = {}
    for item in items:
        if not 1 <= item.qty <= MAX_QTY:
            raise ValidationFailed(f"數量必須在 1～{MAX_QTY} 之間", variant_id=item.variant_id)
        merged[item.variant_id] = merged.get(item.variant_id, 0) + item.qty
    if not merged:
        raise ValidationFailed("至少要有一個品項")
    for variant_id, qty in merged.items():
        if qty > MAX_QTY:
            raise ValidationFailed(f"數量必須在 1～{MAX_QTY} 之間", variant_id=variant_id)
    return [LineInput(v, q) for v, q in merged.items()]


def item_margin(
    variant: ProductVariant, settings: PricingSettings, margin_override: Decimal | None
) -> Decimal:
    if margin_override is not None:
        return margin_override
    if variant.product.high_risk or variant.weight_type == WeightType.ESTIMATED:
        return Decimal(settings.high_risk_margin)
    return Decimal(settings.target_margin)


def load_quotable_variants(db: Session, variant_ids: Sequence[int]) -> dict[int, ProductVariant]:
    """取出規格並檢查能不能報價：存在、價格已確認、有重量。"""
    variants = {
        v.id: v
        for v in db.scalars(
            select(ProductVariant)
            .options(selectinload(ProductVariant.product))
            .where(ProductVariant.id.in_(variant_ids))
        )
    }
    missing = [v for v in variant_ids if v not in variants]
    if missing:
        raise NotFound("找不到這個商品規格", variant_ids=missing)
    for variant in variants.values():
        label = f"{variant.product.name}（{variant.spec}）"
        if not variant.price_verified:
            raise CannotQuote(f"{label} 的價格尚待管理者確認，暫時無法報價", variant_id=variant.id)
        if not variant.weight_g:
            raise CannotQuote(f"{label} 還沒有重量資料，暫時無法報價", variant_id=variant.id)
    return variants


def calculate_payment(
    price_twd: int,
    *,
    deposit_rate: Decimal,
    tw_shipping_twd: int,
    deposit_received: int | None = None,
    surcharge_twd: int = 0,
) -> Payment:
    """付款明細。deposit_received 有值時（已核准的訂金，可能多付）以實收為準，多付從尾款扣。

    surcharge_twd 是已確認的超重補款：不改售價、訂金、尾款，只加進取貨付款金額。
    """
    if deposit_received is None:
        deposit = int((price_twd * Decimal(deposit_rate)).to_integral_value(rounding=ROUND_CEILING))
    else:
        deposit = min(deposit_received, price_twd)
    balance = price_twd - deposit
    return Payment(
        price_twd=price_twd,
        deposit_twd=deposit,
        balance_twd=balance,
        tw_shipping_twd=tw_shipping_twd,
        cod_twd=balance + tw_shipping_twd + surcharge_twd,
        surcharge_twd=surcharge_twd,
    )


def calculate_quote(
    db: Session,
    items: Iterable[LineInput],
    *,
    divisor: FxDivisor,
    margin_override: Decimal | float | str | None = None,
) -> QuoteCalculation:
    """依目前的商品資料、設定與指定的除數計算報價。不寫入資料庫。"""
    lines_in = _merge_lines(items)
    override = validate_margin(margin_override) if margin_override is not None else None
    settings = get_pricing_settings(db)
    rates = get_shipping_rates(db)
    variants = load_quotable_variants(db, [line.variant_id for line in lines_in])
    divisor_value = Decimal(divisor.value)

    priced: list[PricedLine] = []
    raw_price = Decimal(0)
    for line in lines_in:
        variant = variants[line.variant_id]
        shipping_class = variant.product.shipping_class
        if shipping_class not in rates:
            raise CannotQuote(f"尚未設定「{shipping_class}」分類的國際運費")
        rate = rates[shipping_class]
        weight_g = int(variant.weight_g or 0)
        krw = (Decimal(variant.price_krw) + Decimal(weight_g) / 1000 * rate) * line.qty
        cost = krw / divisor_value
        margin = item_margin(variant, settings, override)
        raw_price += cost / (_ONE - margin)
        priced.append(
            PricedLine(
                variant=variant,
                qty=line.qty,
                unit_price_krw=variant.price_krw,
                unit_weight_g=weight_g,
                weight_type=variant.weight_type,
                shipping_krw_per_kg=rate,
                target_margin=margin,
                cost_twd=cost,
            )
        )

    fee = Decimal(settings.platform_fee_twd)
    default_margin = override if override is not None else Decimal(settings.target_margin)
    raw_price += fee / (_ONE - default_margin)
    cost_exact = sum((line.cost_twd for line in priced), Decimal(0)) + fee

    price = _ceil_to(raw_price, PRICE_STEP)
    payment = calculate_payment(
        price, deposit_rate=settings.deposit_rate, tw_shipping_twd=settings.tw_shipping_twd
    )
    return QuoteCalculation(
        lines=priced,
        divisor=divisor,
        cost_twd=int(cost_exact.to_integral_value(rounding=ROUND_HALF_UP)),
        price_twd=price,
        target_margin=(_ONE - cost_exact / raw_price).quantize(_MARGIN_PLACES),
        actual_margin=(_ONE - cost_exact / price).quantize(_MARGIN_PLACES),
        margin_override=override,
        payment=payment,
    )


# ─────────────────────────── 寫入與卡片 ───────────────────────────


def save_quote(
    db: Session,
    user_id: int,
    calc: QuoteCalculation,
    *,
    locked_by: int | None = None,
) -> Quote:
    """把計算結果存成一筆報價（含品項快照）。

    locked_by 有值時存成已鎖定的成交價。只 flush 不 commit。
    """
    quote = Quote(
        user_id=user_id,
        divisor_id=calc.divisor.id,
        target_margin=calc.target_margin,
        margin_override=calc.margin_override,
        cost_twd=calc.cost_twd,
        price_twd=calc.price_twd,
        actual_margin=calc.actual_margin,
        deposit_twd=calc.payment.deposit_twd,
        tw_shipping_twd=calc.payment.tw_shipping_twd,
        status=QuoteStatus.LOCKED if locked_by else QuoteStatus.ESTIMATE,
        locked_by=locked_by,
        locked_at=datetime.now(UTC) if locked_by else None,
    )
    quote.items = [
        QuoteItem(
            variant_id=line.variant.id,
            qty=line.qty,
            unit_price_krw=line.unit_price_krw,
            unit_weight_g=line.unit_weight_g,
            weight_type=line.weight_type,
            shipping_krw_per_kg=line.shipping_krw_per_kg,
            target_margin=line.target_margin,
        )
        for line in calc.lines
    ]
    for item, line in zip(quote.items, calc.lines, strict=True):
        terms = line.surcharge
        item.set_surcharge(terms.model_dump() if terms else None)
    db.add(quote)
    db.flush()
    return quote


def create_quote(
    db: Session, actor: Actor, items: Iterable[LineInput]
) -> tuple[Quote, QuoteCalculation]:
    """詢價：用最近一次確認的除數算預估價並存檔（POST /api/quotes、pricing-mcp）。"""
    calc = calculate_quote(db, items, divisor=require_latest_divisor(db))
    quote = save_quote(db, actor.id, calc)
    db.commit()
    return quote, calc


def _card_lines(quote: Quote) -> list[CardLine]:
    return [
        CardLine(
            variant_id=item.variant_id,
            product_name=item.variant.product.name,
            brand=item.variant.product.brand,
            spec=item.variant.spec,
            qty=item.qty,
            unit_price_krw=item.unit_price_krw,
            weight_g=item.unit_weight_g,
            weight_type=item.weight_type,
            surcharge=item.surcharge,
            stock_status=item.variant.stock_status,
            stock_checked_at=item.variant.stock_checked_at,
        )
        for item in quote.items
    ]


def quote_payment(db: Session, quote: Quote) -> Payment:
    settings = get_pricing_settings(db)
    return calculate_payment(
        quote.price_twd,
        deposit_rate=settings.deposit_rate,
        tw_shipping_twd=quote.tw_shipping_twd,
    )


def build_quote_card(db: Session, quote: Quote) -> QuoteCard:
    """給顧客的報價卡：不含除數、成本、毛利（C5）。"""
    return QuoteCard(
        quote_id=quote.id,
        status=quote.status,
        items=_card_lines(quote),
        payment=quote_payment(db, quote).to_card(),
        divisor_confirmed_at=quote.divisor.confirmed_at,
        weight_is_estimated=any(i.weight_type == WeightType.ESTIMATED for i in quote.items),
    )


def build_seller_quote_card(db: Session, actor: Actor, quote: Quote) -> SellerQuoteCard:
    """管理者用的報價卡，含除數、成本、毛利。只能給管理者。"""
    require(actor, Action.VIEW_INTERNAL_COST)
    return SellerQuoteCard(
        quote_id=quote.id,
        status=quote.status,
        items=_card_lines(quote),
        payment=quote_payment(db, quote).to_card(),
        divisor=quote.divisor.value,
        divisor_confirmed_at=quote.divisor.confirmed_at,
        cost_twd=quote.cost_twd,
        target_margin=quote.target_margin,
        actual_margin=quote.actual_margin,
    )


# ─────────────────────────── 超重補款（docs/10 第 3.2 節） ───────────────────────────


# 補款條件的上限：每件門檻和商品重量一樣最多 30 kg；費率防止打錯（例如多打一個 0）
MAX_SURCHARGE_THRESHOLD_G = 30_000
MAX_SURCHARGE_RATE: dict[FreightCurrency, Decimal] = {
    FreightCurrency.KRW: Decimal(100_000),
    FreightCurrency.TWD: Decimal(3_000),
}
SURCHARGE_NOTE_MAX = 200


def default_surcharge_rate(
    db: Session, shipping_class: ShippingClass
) -> tuple[FreightCurrency, Decimal]:
    """補款費率沒填時用這個分類的國際運費費率（韓幣，docs/10 第 8 節第 2 項）。"""
    rates = get_shipping_rates(db)
    if shipping_class not in rates:
        raise CannotQuote(f"尚未設定「{shipping_class}」分類的國際運費")
    return FreightCurrency.KRW, Decimal(rates[shipping_class])


def check_surcharge_terms(
    *,
    threshold_per_unit_g: int,
    currency: FreightCurrency | str | None,
    rate: Decimal | int | str | None,
    note: str = "",
    unit_weight_g: int | None,
    default: tuple[FreightCurrency, Decimal],
) -> CardSurcharge:
    """檢查並整理超重補款條件。商品規格與管理者報價共用這一份規則。

    - 門檻不能低於這件的重量：否則一定會補款，等於變相加價（docs/10 第 3.1 節）。
    - 幣別與費率要一起填；都沒填就用 default（分類或這張報價的國際運費費率）。
    """
    if not 0 < threshold_per_unit_g <= MAX_SURCHARGE_THRESHOLD_G:
        raise ValidationFailed(f"補款門檻要在 1～{MAX_SURCHARGE_THRESHOLD_G:,} 公克之間")
    if unit_weight_g and threshold_per_unit_g < unit_weight_g:
        raise ValidationFailed(
            f"補款門檻 {threshold_per_unit_g:,} g 低於這件的重量 {unit_weight_g:,} g，"
            "一定會補款，等於變相加價；請提高門檻或改售價"
        )
    if (currency is None) != (rate is None):
        raise ValidationFailed("補款費率的幣別與金額要一起填，或都不填（用國際運費費率）")
    if currency is None or rate is None:
        currency, rate_value = default
    else:
        currency, rate_value = FreightCurrency(currency), Decimal(str(rate))
    if not 0 < rate_value <= MAX_SURCHARGE_RATE[currency]:
        raise ValidationFailed(
            f"補款費率要大於 0、不超過每公斤 {MAX_SURCHARGE_RATE[currency]:,} {currency}"
        )
    note = (note or "").strip()
    if len(note) > SURCHARGE_NOTE_MAX:
        raise ValidationFailed(f"補款說明最多 {SURCHARGE_NOTE_MAX} 字")
    return CardSurcharge(
        threshold_per_unit_g=threshold_per_unit_g,
        currency=currency,
        rate=rate_value.quantize(Decimal("0.01")),
        note=note,
    )


def surcharge_terms_changed(before: Iterable[QuoteItem], lines: Iterable[PricedLine]) -> list[str]:
    """顧客確認時的條件和現在商品上的不同的品項名稱（接單時比對，和售價不同一樣只能退回）。"""
    confirmed = {item.variant_id: _terms_key(item.surcharge) for item in before}
    return [
        f"{line.variant.product.name}（{line.variant.spec}）"
        for line in lines
        if confirmed.get(line.variant.id)
        != _terms_key(line.surcharge.model_dump() if line.surcharge else None)
    ]


def _terms_key(terms: dict | None) -> tuple | None:  # type: ignore[type-arg]
    if not terms:
        return None
    return (
        int(terms["threshold_per_unit_g"]),
        str(terms["currency"]),
        Decimal(str(terms["rate"])).normalize(),
        terms.get("note") or "",
    )


@dataclass(frozen=True)
class OverweightSurcharge:
    threshold_g: int  # 整個品項的門檻（每件門檻 × 數量）
    actual_weight_g: int
    excess_g: int
    amount_twd: int  # 0 代表沒有超過門檻，不產生補款


def calculate_overweight_surcharge(
    *,
    threshold_per_unit_g: int,
    qty: int,
    actual_weight_g: int,
    currency: FreightCurrency,
    rate: Decimal | int | str,
    divisor: Decimal | int | str | None,
) -> OverweightSurcharge:
    """依顧客同意的條件算超重補款。

    超出公克照比例計算，金額無條件進位到 NT$10（和售價一致）。
    費率是韓幣時除以鎖價報價的除數（顧客同意時的條件），不用當日除數。
    """
    if threshold_per_unit_g <= 0 or qty <= 0 or actual_weight_g <= 0:
        raise ValidationFailed("門檻、數量與實際重量都要大於 0")
    rate_value = Decimal(str(rate))
    if rate_value <= 0:
        raise ValidationFailed("補款費率要大於 0")
    threshold = threshold_per_unit_g * qty
    excess = max(0, actual_weight_g - threshold)
    raw = Decimal(excess) / 1000 * rate_value
    if currency == FreightCurrency.KRW:
        if divisor is None or Decimal(str(divisor)) <= 0:
            raise ValidationFailed("韓幣費率要有採購除數才能換算")
        raw = raw / Decimal(str(divisor))
    amount = int((raw / 10).to_integral_value(rounding=ROUND_CEILING)) * 10 if excess else 0
    return OverweightSurcharge(
        threshold_g=threshold, actual_weight_g=actual_weight_g, excess_g=excess, amount_twd=amount
    )
