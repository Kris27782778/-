"""管理者報價與計價設定的 API 格式（docs/07-admin-quotation-plan.md 第 7 節）。

這裡的回應含除數、成本、毛利等內部資料，只能用在管理者專用的路由（SellerUser），
顧客的回應格式（cards.QuoteCard、domain.CustomerOrderOut）不會引用這個檔案（C5）。
"""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.system2.cards import CardSurcharge
from app.schemas.system2.domain import SurchargeTermsIn
from app.schemas.system2.enums import (
    AdminQuoteStatus,
    FreightCurrency,
    OrderSource,
    ShippingClass,
    StockStatus,
    WeightType,
)

PositiveInt = Annotated[int, Field(gt=0)]
Margin = Annotated[Decimal, Field(ge=Decimal("0.10"), le=Decimal("0.30"))]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Response(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ─────────────────────────── 請求 ───────────────────────────


class WeightIn(_Request):
    """重量三選一：weight_g（附類型與來源），或備用重量表 weight_estimate_id。"""

    weight_g: int | None = Field(default=None, gt=0, le=30_000)
    weight_type: WeightType = WeightType.OFFICIAL
    weight_source: str = Field(default="", max_length=200)
    weight_estimate_id: PositiveInt | None = None

    @model_validator(mode="after")
    def _one_source(self) -> "WeightIn":
        if self.weight_g is not None and self.weight_estimate_id is not None:
            raise ValueError("重量與備用重量表只能選一個")
        return self


class AdminQuoteItemIn(_Request):
    """已建檔的規格填 variant_id；暫存商品填商品資料與來源網址。"""

    qty: int = Field(default=1, ge=1, le=99)
    variant_id: PositiveInt | None = None
    product_name: str = Field(default="", max_length=200)
    brand: str = Field(default="", max_length=80)
    platform: str = Field(default="", max_length=30)
    category: str = Field(default="", max_length=50)
    spec: str = Field(default="", max_length=120)
    shipping_class: ShippingClass | None = None
    source_url: str = Field(default="", max_length=500)
    image_url: str | None = Field(default=None, max_length=500)
    checked_at: datetime | None = None
    high_risk: bool | None = None
    price_krw: int | None = Field(default=None, gt=0, le=10_000_000)
    weight: WeightIn | None = None
    # 不傳＝已建檔規格帶入規格上的超重補款條件；null＝這張報價不設條件；有值＝這張報價自己的條件
    surcharge: SurchargeTermsIn | None = None


class AdminQuoteCreate(_Request):
    items: list[AdminQuoteItemIn] = Field(min_length=1, max_length=20)
    customer_label: str = Field(default="", max_length=80)
    divisor_value: Decimal | None = Field(default=None, gt=0, le=1000)  # 試算除數
    margin: Margin | None = None
    freight_currency: FreightCurrency | None = None
    freight_rate: Decimal | None = Field(default=None, gt=0, le=1_000_000)
    domestic_shipping_krw: int | None = Field(default=None, ge=0, le=1_000_000)
    packaging_twd: int | None = Field(default=None, ge=0, le=1_000_000)
    other_cost_twd: int | None = Field(default=None, ge=0, le=1_000_000)
    other_cost_note: str = Field(default="", max_length=200)


class AdminQuoteUpdate(_Request):
    """只改有傳的欄位；傳 null 代表清空（回到預設，或額外成本回到「尚未確認」）。"""

    customer_label: str | None = Field(default=None, max_length=80)
    internal_note: str | None = Field(default=None, max_length=1000)
    divisor_value: Decimal | None = Field(default=None, gt=0, le=1000)
    use_latest_divisor: bool = False
    freight_currency: FreightCurrency | None = None
    freight_rate: Decimal | None = Field(default=None, gt=0, le=1_000_000)
    domestic_shipping_krw: int | None = Field(default=None, ge=0, le=1_000_000)
    packaging_twd: int | None = Field(default=None, ge=0, le=1_000_000)
    other_cost_twd: int | None = Field(default=None, ge=0, le=1_000_000)
    other_cost_note: str | None = Field(default=None, max_length=200)
    margin: Margin | None = None


class AdminQuoteItemUpdate(_Request):
    qty: int | None = Field(default=None, ge=1, le=99)
    price_krw: int | None = Field(default=None, gt=0, le=10_000_000)
    weight: WeightIn | None = None
    high_risk: bool | None = None
    spec: str | None = Field(default=None, min_length=1, max_length=120)
    surcharge: SurchargeTermsIn | None = None  # 有傳才改：條件＝設定或修改，null＝拿掉


class FinalPriceIn(_Request):
    """自訂每件售價；unit_price_twd 為 null 代表改回系統建議售價。"""

    unit_price_twd: int | None = Field(default=None, gt=0, le=10_000_000)
    reason: str = Field(min_length=1, max_length=200)
    allow_below_cost: bool = False


class SaveProductIn(_Request):
    listed: bool = False  # 預設不上架，之後在商品管理決定


class PricingSettingsUpdate(_Request):
    target_margin: Margin | None = None
    high_risk_margin: Margin | None = None
    packaging_twd: int | None = Field(default=None, ge=0, le=1_000_000)
    admin_quote_valid_days: int | None = Field(default=None, ge=1, le=60)
    # 填數字＝管理者報價預設用台幣運費；clear_admin_freight=true 回到依分類的韓幣費率
    admin_freight_twd_per_kg: Decimal | None = Field(default=None, gt=0, le=1_000_000)
    clear_admin_freight: bool = False


class ShippingRateUpdate(_Request):
    krw_per_kg: int = Field(gt=0, le=1_000_000)


# ─────────────────────────── 回應 ───────────────────────────


class PriceChangeOut(_Response):
    id: int
    old_price_twd: int
    new_price_twd: int | None
    suggested_price_twd: int
    reason: str
    changed_by: int
    changed_at: datetime


class AdminQuoteItemOut(_Response):
    id: int
    position: int
    variant_id: int | None
    product_name: str
    brand: str
    platform: str
    category: str
    spec: str
    shipping_class: ShippingClass
    high_risk: bool
    source_url: str
    image_url: str | None
    checked_at: datetime
    qty: int
    unit_price_krw: int | None
    price_confirmed: bool
    price_source: str
    unit_weight_g: int | None
    weight_type: WeightType
    weight_source: str
    freight_currency: FreightCurrency
    freight_rate: Decimal
    purchase_cost_twd: Decimal
    intl_freight_twd: Decimal
    domestic_share_twd: Decimal
    packaging_share_twd: Decimal
    other_share_twd: Decimal
    total_cost_twd: Decimal
    target_margin: Decimal
    suggested_unit_price_twd: int
    final_price_override_twd: int | None
    final_unit_price_twd: int
    line_price_twd: int
    gross_profit_twd: Decimal
    actual_margin: Decimal | None
    surcharge: CardSurcharge | None  # 這張報價的超重補款條件
    stock_status: StockStatus | None  # 規格目前的庫存；暫存商品為空
    stock_checked_at: datetime | None
    price_changes: list[PriceChangeOut]


class AdminQuoteOut(_Response):
    id: int
    created_by: int
    status: AdminQuoteStatus
    customer_label: str
    internal_note: str
    divisor_id: int | None
    divisor_value: Decimal
    divisor_source: str
    divisor_confirmed_at: datetime | None
    divisor_is_trial: bool
    freight_currency: FreightCurrency | None
    freight_rate: Decimal | None
    domestic_shipping_krw: int | None
    packaging_twd: int | None
    other_cost_twd: int | None
    other_cost_note: str
    default_margin: Decimal
    high_risk_margin: Decimal
    margin_override: Decimal | None
    deposit_rate: Decimal
    tw_shipping_twd: int
    valid_days: int
    total_cost_twd: Decimal
    price_twd: int
    gross_profit_twd: Decimal
    actual_margin: Decimal | None
    deposit_twd: int
    balance_twd: int
    cod_twd: int
    created_at: datetime
    updated_at: datetime
    confirmed_by: int | None
    confirmed_at: datetime | None
    valid_until: datetime | None
    cancelled_at: datetime | None
    items: list[AdminQuoteItemOut]
    warnings: list[str]  # 不擋操作的提醒（低於目標毛利、估算重量、試算除數）
    confirm_blockers: list[str]  # 確認前必須解決的問題；空的才能按「確認報價」
    link: "QuoteLinkInfo"


class QuoteLinkInfo(_Response):
    """顧客確認連結的狀態（docs/09 第 2 節）。完整連結只在產生時回傳一次，這裡沒有。"""

    active: bool  # 有一條等顧客確認的連結
    source: OrderSource | None
    note: str  # 成立後寫進訂單備註，不給顧客
    created_at: datetime | None
    blockers: list[str]  # 不能產生連結的原因；空的才能按「產生顧客確認連結」
    # 顧客確認後：成立的訂單與確認的帳號
    order_id: int | None
    customer_name: str | None
    customer_username: str | None
    customer_confirmed_at: datetime | None


class QuoteLinkCreate(_Request):
    source: Literal[OrderSource.LINE, OrderSource.OTHER]
    note: str = Field(default="", max_length=500)


class QuoteLinkCreated(_Response):
    quote: AdminQuoteOut
    link_path: str  # 只出現這一次，例如 /q/xxxx；前端加上網域後給管理者複製


AdminQuoteOut.model_rebuild()


class AdminQuoteSummaryOut(_Response):
    id: int
    status: AdminQuoteStatus
    customer_label: str
    item_count: int
    first_item_name: str
    price_twd: int
    actual_margin: Decimal | None
    created_at: datetime
    updated_at: datetime
    valid_until: datetime | None


class ShippingRateOut(_Response):
    shipping_class: ShippingClass
    krw_per_kg: int
    updated_at: datetime


class PricingSettingsOut(_Response):
    target_margin: Decimal
    high_risk_margin: Decimal
    deposit_rate: Decimal
    tw_shipping_twd: int
    packaging_twd: int
    admin_quote_valid_days: int
    admin_freight_twd_per_kg: Decimal | None
    updated_at: datetime
    shipping_rates: list[ShippingRateOut]
