"""System 2 資料表定義（技術架構文件「資料庫設計」）。

與 System 1 的資料表（app/models/__init__.py）使用不同的 metadata 與資料庫，互不影響。
只用 SQLAlchemy 的通用型別（JSON、Numeric、Enum 存成字串），SQLite 與 PostgreSQL 都能用。
"""

from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    true,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db_system2 import System2Base as Base
from app.schemas.system2.enums import (
    AdjustmentStatus,
    AdminQuoteStatus,
    BatchStatus,
    ChargeKind,
    ChargeStatus,
    FreightCurrency,
    HistoryKind,
    LogisticsStatus,
    MessageRole,
    OrderSource,
    OrderStatus,
    PaymentKind,
    PaymentStatus,
    ProductRequestStatus,
    ProofStatus,
    QuoteStatus,
    Role,
    ShippingClass,
    StockStatus,
    WeightType,
)


def utcnow() -> datetime:
    return datetime.now(UTC)


def str_enum(enum_cls: type, length: int = 30) -> SAEnum:
    """列舉存成字串（不用資料庫原生 enum），SQLite 與 PostgreSQL 行為一致。"""
    return SAEnum(
        enum_cls,
        native_enum=False,
        length=length,
        values_callable=lambda e: [m.value for m in e],
        validate_strings=True,
    )


class UtcDateTime(TypeDecorator[datetime]):
    """時間一律以 UTC 存、讀回來一定帶時區。

    PostgreSQL 會保留時區，但 SQLite 不會：寫入時直接丟掉時區（台灣時間 12:00 會被當成 UTC 12:00），
    讀回來也沒有時區（前端會誤當成當地時間，差 8 小時）。這裡在寫入前轉成 UTC、讀出後補上 UTC。
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is not None and value.tzinfo is not None:
            value = value.astimezone(UTC)
        return value

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is not None and value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value


Timestamp = UtcDateTime()


# ─────────────────────────── 使用者 ───────────────────────────


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50))
    # 登入帳號（模擬資料）。user_id 與角色一律由登入資訊決定，不讓 LLM 填寫（憲法第三條第 1 款）
    username: Mapped[str] = mapped_column(String(50), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(str_enum(Role, 10), default=Role.CUSTOMER)
    # 電話只存雜湊值（憲法第三條第 5 款）
    phone_hash: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow)


# ─────────────────────────── 商品 ───────────────────────────


class Product(Base):
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    brand: Mapped[str] = mapped_column(String(80))
    platform: Mapped[str] = mapped_column(String(30))  # Olive Young、MUSINSA
    category: Mapped[str] = mapped_column(String(50))
    # 決定國際運費費率（shipping_rates）
    shipping_class: Mapped[ShippingClass] = mapped_column(str_enum(ShippingClass, 10))
    # 管理者標記採購複雜或成本風險高，報價改用高風險毛利率
    high_risk: Mapped[bool] = mapped_column(Boolean, default=False)
    # 憲法第三條第 6 款：記錄來源網址與查詢時間
    source_url: Mapped[str] = mapped_column(String(500))
    checked_at: Mapped[datetime] = mapped_column(Timestamp)
    note: Mapped[str] = mapped_column(Text, default="")
    # 商品圖片：官網圖片網址（只存網址，不下載進 repo）或管理者上傳的檔案（上傳的優先顯示）
    image_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    image_path: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # 是否開放代購：下架的商品不出現在商品牆、AI 查不到、不能建新草稿或確認下單
    listed: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    listed_changed_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)

    variants: Mapped[list["ProductVariant"]] = relationship(
        back_populates="product", cascade="all, delete-orphan"
    )

    @property
    def has_uploaded_image(self) -> bool:
        return bool(self.image_path)

    @property
    def image_src(self) -> str | None:
        """前端要顯示的圖片：上傳的檔案（後端網址，帶版本避免快取舊圖）優先，否則是官網圖片網址。"""
        if self.image_path:
            version = self.image_path.rsplit("/", 1)[-1].split(".", 1)[0][:8]
            return f"/api/products/{self.id}/image?v={version}"
        return self.image_url


class SurchargeTerms:
    """超重補款條件（docs/10 第 3.1 節）。門檻空白代表不是特殊商品、不補款。

    商品規格上是預設條件；quote_items、admin_quote_items 各存一份快照，訂單以鎖價報價的為準。
    """

    surcharge_threshold_g: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 每件門檻
    surcharge_currency: Mapped[FreightCurrency | None] = mapped_column(
        str_enum(FreightCurrency, 3), nullable=True
    )
    surcharge_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)  # 每公斤
    surcharge_note: Mapped[str] = mapped_column(String(200), default="")  # 給顧客看的說明

    @property
    def has_surcharge_terms(self) -> bool:
        return self.surcharge_threshold_g is not None

    @property
    def surcharge(self) -> dict[str, Any] | None:
        """條件整理成一份（cards.CardSurcharge 的格式）；不是特殊商品回傳 None。"""
        if self.surcharge_threshold_g is None:
            return None
        return {
            "threshold_per_unit_g": self.surcharge_threshold_g,
            "currency": self.surcharge_currency,
            "rate": self.surcharge_rate,
            "note": self.surcharge_note or "",
        }

    def set_surcharge(self, terms: Mapping[str, Any] | None) -> None:
        """寫入（或清空）條件。檢查由 pricing_service.check_surcharge_terms 負責。"""
        self.surcharge_threshold_g = terms["threshold_per_unit_g"] if terms else None
        self.surcharge_currency = terms["currency"] if terms else None
        self.surcharge_rate = terms["rate"] if terms else None
        self.surcharge_note = (terms.get("note") or "") if terms else ""


class ProductVariant(SurchargeTerms, Base):
    __tablename__ = "product_variants"
    __table_args__ = (
        UniqueConstraint("product_id", "spec"),
        CheckConstraint("price_krw > 0", name="ck_variant_price_positive"),
        CheckConstraint("weight_g IS NULL OR weight_g > 0", name="ck_variant_weight_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"))
    spec: Mapped[str] = mapped_column(String(120))  # 顏色／尺寸／色號／容量
    price_krw: Mapped[int] = mapped_column(Integer)
    # 未經管理者確認的價格不可當正式報價（憲法第三條第 6 款）
    price_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    verified_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)
    weight_g: Mapped[int | None] = mapped_column(Integer, nullable=True)
    weight_type: Mapped[WeightType] = mapped_column(
        str_enum(WeightType, 15), default=WeightType.ESTIMATED
    )
    weight_source: Mapped[str] = mapped_column(String(200), default="")
    # 管理者把實際秤重回寫成規格重量時記錄（docs/10 第 2.1 節）
    weight_confirmed_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)
    weight_confirmed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    # 管理者最後一次確認的庫存（docs/11 第 2 節）；缺貨不能下單，AI 只能照這裡說
    stock_status: Mapped[StockStatus] = mapped_column(
        str_enum(StockStatus, 15), default=StockStatus.UNKNOWN, server_default="unknown"
    )
    stock_checked_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)
    stock_checked_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)

    product: Mapped[Product] = relationship(back_populates="variants")


class WeightEstimate(Base):
    """備用重量表：官網沒有重量時用來估算，可由管理者修改。"""

    __tablename__ = "weight_estimates"
    __table_args__ = (UniqueConstraint("category", "item_type"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    category: Mapped[str] = mapped_column(String(50))
    item_type: Mapped[str] = mapped_column(String(50))
    weight_g: Mapped[int] = mapped_column(Integer)


# ─────────────────────────── 計價與付款設定 ───────────────────────────


class PricingSettings(Base):
    """計價參數。只保留一筆有效設定，修改時更新並記錄修改者（憲法第五條第 5 款：不寫死）。

    兩個毛利率是後台的拉桿，範圍 10%～30%（2026-12-01 決定）。
    """

    __tablename__ = "pricing_settings"
    __table_args__ = (
        CheckConstraint("target_margin >= 0.1 AND target_margin <= 0.3", name="ck_margin_range"),
        CheckConstraint(
            "high_risk_margin >= 0.1 AND high_risk_margin <= 0.3", name="ck_high_risk_margin_range"
        ),
        CheckConstraint("deposit_rate > 0 AND deposit_rate <= 1", name="ck_deposit_range"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    target_margin: Mapped[Decimal] = mapped_column(Numeric(5, 4))  # 預設 0.15
    # 重量是估算的規格、或管理者標記高風險的商品用這個（預設 0.18）
    high_risk_margin: Mapped[Decimal] = mapped_column(Numeric(5, 4))
    deposit_rate: Mapped[Decimal] = mapped_column(Numeric(5, 4))  # 0.5
    tw_shipping_twd: Mapped[int] = mapped_column(Integer)  # 賣貨便 NT$38
    platform_fee_twd: Mapped[int] = mapped_column(Integer, default=0)
    # 以下三個只用在管理者報價（docs/07-admin-quotation-plan.md）
    packaging_twd: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    admin_quote_valid_days: Mapped[int] = mapped_column(Integer, default=3, server_default="3")
    # 空白＝依分類用韓幣費率（shipping_rates）；填 230 就是預設 NT$230/kg
    admin_freight_twd_per_kg: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow, onupdate=utcnow)


class ShippingRate(Base):
    """韓國到台灣的國際運費，依商品分類（服飾鞋包 ₩6,880/kg、美妝雜貨 ₩7,180/kg）。"""

    __tablename__ = "shipping_rates"
    __table_args__ = (CheckConstraint("krw_per_kg > 0", name="ck_shipping_rate_positive"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    shipping_class: Mapped[ShippingClass] = mapped_column(str_enum(ShippingClass, 10), unique=True)
    krw_per_kg: Mapped[int] = mapped_column(Integer)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow, onupdate=utcnow)


class PaymentSettings(Base):
    """付款方式與帳號。回覆顧客的付款資訊一律來自這裡，LLM 不可自己說（C10）。

    本專題不處理真實金流，這裡只放模擬資料（憲法第三條第 5 款）。
    """

    __tablename__ = "payment_settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    deposit_instructions: Mapped[str] = mapped_column(Text)  # 訂金付款方式說明
    bank_name: Mapped[str] = mapped_column(String(50))
    account_name: Mapped[str] = mapped_column(String(80))
    account_number: Mapped[str] = mapped_column(String(40))
    balance_instructions: Mapped[str] = mapped_column(Text)  # 尾款：賣貨便貨到付款
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow, onupdate=utcnow)


class FxDivisor(Base):
    """採購除數：參考 Creatrip 匯率，由管理者確認並鎖定當日的值。"""

    __tablename__ = "fx_divisors"
    __table_args__ = (CheckConstraint("value > 0", name="ck_divisor_positive"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    value: Mapped[Decimal] = mapped_column(Numeric(8, 3))
    source: Mapped[str] = mapped_column(String(100))
    source_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    confirmed_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    confirmed_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow)


# ─────────────────────────── 報價 ───────────────────────────


class Quote(Base):
    """一次報價（可含多個品項）。status 決定能不能稱為成交價（C9）。"""

    __tablename__ = "quotes"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    divisor_id: Mapped[int] = mapped_column(ForeignKey("fx_divisors.id"))
    # 各品項目標毛利率加權後的結果（品項可能分別用 15% 與 18%）
    target_margin: Mapped[Decimal] = mapped_column(Numeric(5, 4))
    # 管理者審核時拉的單筆毛利率；有值時所有品項都用這個
    margin_override: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    cost_twd: Mapped[int] = mapped_column(Integer)  # 內部資料，不可出現在顧客訊息（C5）
    price_twd: Mapped[int] = mapped_column(Integer)
    actual_margin: Mapped[Decimal] = mapped_column(Numeric(5, 4))
    deposit_twd: Mapped[int] = mapped_column(Integer)
    tw_shipping_twd: Mapped[int] = mapped_column(Integer)
    status: Mapped[QuoteStatus] = mapped_column(
        str_enum(QuoteStatus, 10), default=QuoteStatus.ESTIMATE
    )
    locked_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)
    # 由管理者報價複製出來的成交報價（顧客用確認連結確認時建立）；
    # 金額照管理者報價，不用顧客詢價的公式
    admin_quote_id: Mapped[int | None] = mapped_column(ForeignKey("admin_quotes.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow)

    items: Mapped[list["QuoteItem"]] = relationship(
        back_populates="quote", cascade="all, delete-orphan"
    )
    divisor: Mapped[FxDivisor] = relationship()


class QuoteItem(SurchargeTerms, Base):
    __tablename__ = "quote_items"
    __table_args__ = (CheckConstraint("qty > 0", name="ck_quote_item_qty_positive"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    quote_id: Mapped[int] = mapped_column(ForeignKey("quotes.id", ondelete="CASCADE"))
    variant_id: Mapped[int] = mapped_column(ForeignKey("product_variants.id"))
    qty: Mapped[int] = mapped_column(Integer)
    # 報價當下的快照，商品價格之後變動也不影響這筆報價
    unit_price_krw: Mapped[int] = mapped_column(Integer)
    unit_weight_g: Mapped[int] = mapped_column(Integer)
    weight_type: Mapped[WeightType] = mapped_column(str_enum(WeightType, 15))
    # 顧客詢價一律是韓幣費率；由管理者報價複製的品項照管理者報價的幣別與費率，這一欄為空
    shipping_krw_per_kg: Mapped[int | None] = mapped_column(Integer, nullable=True)
    freight_currency: Mapped[FreightCurrency | None] = mapped_column(
        str_enum(FreightCurrency, 3), nullable=True
    )
    freight_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    target_margin: Mapped[Decimal] = mapped_column(Numeric(5, 4))

    quote: Mapped[Quote] = relationship(back_populates="items")
    variant: Mapped[ProductVariant] = relationship()


# ─────────────────────────── 管理者報價 ───────────────────────────
# 管理者用 AI 報價助手或後台做的報價，與顧客詢價（quotes）分開，不影響顧客下單流程。
# 所有輸入與計算結果都存成快照：確認後即使改了設定或除數，這張報價也不變。


class AdminQuote(Base):
    __tablename__ = "admin_quotes"
    __table_args__ = (CheckConstraint("divisor_value > 0", name="ck_admin_quote_divisor_positive"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    status: Mapped[AdminQuoteStatus] = mapped_column(
        str_enum(AdminQuoteStatus, 25), default=AdminQuoteStatus.DRAFT, index=True
    )
    customer_label: Mapped[str] = mapped_column(String(80), default="")  # 顧客稱呼（備註用）
    internal_note: Mapped[str] = mapped_column(Text, default="")  # 內部備註，不給顧客

    # 採購除數快照。divisor_id 為空代表管理者輸入的試算除數，不能確認報價
    divisor_id: Mapped[int | None] = mapped_column(ForeignKey("fx_divisors.id"), nullable=True)
    divisor_value: Mapped[Decimal] = mapped_column(Numeric(8, 3))
    divisor_source: Mapped[str] = mapped_column(String(100))
    divisor_confirmed_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)

    # 整張報價的國際運費改寫；兩個都空白時依各品項分類的設定
    freight_currency: Mapped[FreightCurrency | None] = mapped_column(
        str_enum(FreightCurrency, 3), nullable=True
    )
    freight_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)

    # 額外成本。None＝尚未確認（不能確認報價），0＝確認為零
    domestic_shipping_krw: Mapped[int | None] = mapped_column(Integer, nullable=True)
    packaging_twd: Mapped[int | None] = mapped_column(Integer, nullable=True)
    other_cost_twd: Mapped[int | None] = mapped_column(Integer, nullable=True)
    other_cost_note: Mapped[str] = mapped_column(String(200), default="")

    # 設定快照（建立時取自 pricing_settings）
    default_margin: Mapped[Decimal] = mapped_column(Numeric(5, 4))
    high_risk_margin: Mapped[Decimal] = mapped_column(Numeric(5, 4))
    margin_override: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    deposit_rate: Mapped[Decimal] = mapped_column(Numeric(5, 4))
    tw_shipping_twd: Mapped[int] = mapped_column(Integer)
    valid_days: Mapped[int] = mapped_column(Integer)

    # 計算結果（內部資料，不可給顧客，C5）
    total_cost_twd: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal(0))
    price_twd: Mapped[int] = mapped_column(Integer, default=0)
    gross_profit_twd: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal(0))
    actual_margin: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    deposit_twd: Mapped[int] = mapped_column(Integer, default=0)
    balance_twd: Mapped[int] = mapped_column(Integer, default=0)
    cod_twd: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow, onupdate=utcnow)
    confirmed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)
    valid_until: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)

    # 顧客確認連結（docs/09 第 2 節）：只存 SHA-256 雜湊，完整連結只在產生時回傳一次
    link_token_hash: Mapped[str | None] = mapped_column(
        String(64), unique=True, index=True, nullable=True
    )
    link_source: Mapped[OrderSource | None] = mapped_column(
        str_enum(OrderSource, 10), nullable=True
    )
    link_note: Mapped[str] = mapped_column(Text, default="")  # 成立後寫進訂單備註，不給顧客
    link_created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    link_created_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)

    items: Mapped[list["AdminQuoteItem"]] = relationship(
        back_populates="quote",
        cascade="all, delete-orphan",
        order_by="AdminQuoteItem.position",
    )


class AdminQuoteItem(SurchargeTerms, Base):
    __tablename__ = "admin_quote_items"
    __table_args__ = (
        CheckConstraint("qty > 0", name="ck_admin_quote_item_qty_positive"),
        CheckConstraint(
            "final_price_override_twd IS NULL OR final_price_override_twd > 0",
            name="ck_admin_quote_item_override_positive",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    quote_id: Mapped[int] = mapped_column(
        ForeignKey("admin_quotes.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer, default=0)
    # 已建檔的規格；暫存商品為空，存進商品資料庫後補上
    variant_id: Mapped[int | None] = mapped_column(ForeignKey("product_variants.id"), nullable=True)

    # 商品資料快照（憲法第三條第 6 款：標明來源）
    product_name: Mapped[str] = mapped_column(String(200))
    brand: Mapped[str] = mapped_column(String(80))
    platform: Mapped[str] = mapped_column(String(30))
    category: Mapped[str] = mapped_column(String(50))
    spec: Mapped[str] = mapped_column(String(120))
    shipping_class: Mapped[ShippingClass] = mapped_column(str_enum(ShippingClass, 10))
    high_risk: Mapped[bool] = mapped_column(Boolean, default=False)
    source_url: Mapped[str] = mapped_column(String(500))
    image_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    checked_at: Mapped[datetime] = mapped_column(Timestamp)
    qty: Mapped[int] = mapped_column(Integer)

    # 價格與重量。None＝還沒有，報價停在 draft
    unit_price_krw: Mapped[int | None] = mapped_column(Integer, nullable=True)
    price_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    price_source: Mapped[str] = mapped_column(String(100), default="")
    unit_weight_g: Mapped[int | None] = mapped_column(Integer, nullable=True)
    weight_type: Mapped[WeightType] = mapped_column(
        str_enum(WeightType, 15), default=WeightType.ESTIMATED
    )
    weight_source: Mapped[str] = mapped_column(String(200), default="")

    # 這一項實際用的運費（快照）
    freight_currency: Mapped[FreightCurrency] = mapped_column(str_enum(FreightCurrency, 3))
    freight_rate: Mapped[Decimal] = mapped_column(Numeric(10, 2))

    # 計算結果（整列、含數量；內部資料）
    purchase_cost_twd: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal(0))
    intl_freight_twd: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal(0))
    domestic_share_twd: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal(0))
    packaging_share_twd: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal(0))
    other_share_twd: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal(0))
    total_cost_twd: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal(0))
    target_margin: Mapped[Decimal] = mapped_column(Numeric(5, 4))
    suggested_unit_price_twd: Mapped[int] = mapped_column(Integer, default=0)
    final_price_override_twd: Mapped[int | None] = mapped_column(Integer, nullable=True)
    final_unit_price_twd: Mapped[int] = mapped_column(Integer, default=0)
    line_price_twd: Mapped[int] = mapped_column(Integer, default=0)
    gross_profit_twd: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal(0))
    actual_margin: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)

    quote: Mapped[AdminQuote] = relationship(back_populates="items")
    # 資料庫裡的規格（暫存商品為空）：只用來看目前的庫存，報價內容一律用上面的快照
    variant: Mapped[ProductVariant | None] = relationship()

    @property
    def stock_status(self) -> StockStatus | None:
        """規格目前的庫存（暫存商品沒有）。確認報價時缺貨要擋（docs/11 第 7 節第 1 項）。"""
        return self.variant.stock_status if self.variant else None

    @property
    def stock_checked_at(self) -> datetime | None:
        return self.variant.stock_checked_at if self.variant else None

    price_changes: Mapped[list["AdminQuotePriceChange"]] = relationship(
        back_populates="item",
        cascade="all, delete-orphan",
        order_by="AdminQuotePriceChange.id",
    )


class AdminQuotePriceChange(Base):
    """管理者自訂售價的修改紀錄（每件單價）。new_price 為空代表改回系統建議售價。"""

    __tablename__ = "admin_quote_price_changes"

    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(
        ForeignKey("admin_quote_items.id", ondelete="CASCADE"), index=True
    )
    old_price_twd: Mapped[int] = mapped_column(Integer)
    new_price_twd: Mapped[int | None] = mapped_column(Integer, nullable=True)
    suggested_price_twd: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(200))
    changed_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    changed_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow)

    item: Mapped[AdminQuoteItem] = relationship(back_populates="price_changes")


# ─────────────────────────── 集運與訂單 ───────────────────────────


class ShippingBatch(Base):
    """集運批次（docs/11 第 4 節）：同一批從韓國寄往台灣的訂單，收到集運帳單後結算、分攤運費。"""

    __tablename__ = "shipping_batches"

    id: Mapped[int] = mapped_column(primary_key=True)
    status: Mapped[BatchStatus] = mapped_column(str_enum(BatchStatus, 10), default=BatchStatus.OPEN)
    note: Mapped[str] = mapped_column(Text, default="", server_default="")
    total_weight_g: Mapped[int] = mapped_column(Integer, default=0)  # 寄出時的實際總重量
    billed_kg: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 帳單上的計費公斤數
    actual_cost_krw: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 帳單金額
    # 程式依實際重量算的預期帳單（無條件進位到整公斤、最低 1 公斤 × 各品項鎖價時的運費費率）
    expected_cost_krw: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 帳單和預期不同時的原因，或修正結算的原因
    bill_reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    # 每次結算與修正的紀錄：[{billed_kg, actual_cost_krw, expected_cost_krw, reason, by, at}]
    settlements: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow)
    shipped_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)
    settled_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)
    settled_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)

    orders: Mapped[list["Order"]] = relationship(back_populates="batch", order_by="Order.id")
    allocations: Mapped[list["BatchAllocation"]] = relationship(
        back_populates="batch", cascade="all, delete-orphan", order_by="BatchAllocation.id"
    )


class BatchAllocation(Base):
    """結算時分攤到每個品項的實際國際運費（docs/11 第 4.2 節）。結算後鎖住，修正結算時整批重寫。

    cost_krw 照實際重量比例分，四捨五入的零頭給最重的品項，加總一定等於帳單；
    cost_twd 用這筆訂單鎖價時的除數換算（除數也存下來）。
    """

    __tablename__ = "batch_allocations"

    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(
        ForeignKey("shipping_batches.id", ondelete="CASCADE"), index=True
    )
    order_item_id: Mapped[int] = mapped_column(ForeignKey("order_items.id", ondelete="CASCADE"))
    weight_g: Mapped[int] = mapped_column(Integer)
    cost_krw: Mapped[int] = mapped_column(Integer)
    divisor: Mapped[Decimal] = mapped_column(Numeric(8, 3))
    cost_twd: Mapped[Decimal] = mapped_column(Numeric(12, 2))

    batch: Mapped[ShippingBatch] = relationship(back_populates="allocations")
    order_item: Mapped["OrderItem"] = relationship()


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    # user_id 由後端從登入資訊帶入，不讓 LLM 填寫
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    quote_id: Mapped[int] = mapped_column(ForeignKey("quotes.id"))
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("shipping_batches.id"), nullable=True)
    status: Mapped[OrderStatus] = mapped_column(
        str_enum(OrderStatus, 30), default=OrderStatus.DRAFT
    )
    payment_status: Mapped[PaymentStatus] = mapped_column(
        str_enum(PaymentStatus, 15), default=PaymentStatus.UNPAID
    )
    logistics_status: Mapped[LogisticsStatus] = mapped_column(
        str_enum(LogisticsStatus, 25), default=LogisticsStatus.NOT_PURCHASED
    )
    source: Mapped[OrderSource] = mapped_column(
        str_enum(OrderSource, 10), default=OrderSource.WEBSITE
    )
    # 代客建單：來自哪一張管理者報價、顧客何時用確認連結確認
    admin_quote_id: Mapped[int | None] = mapped_column(ForeignKey("admin_quotes.id"), nullable=True)
    customer_confirmed_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)
    note: Mapped[str] = mapped_column(Text, default="")  # 內部備註，不給顧客
    completed_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)
    # 金額由 pricing_service 計算後寫入，台灣運費與商品收入分開記錄
    price_twd: Mapped[int] = mapped_column(Integer)
    deposit_twd: Mapped[int] = mapped_column(Integer)
    tw_shipping_twd: Mapped[int] = mapped_column(Integer)
    # 管理者退回時拉的單筆毛利率，接單重算時沿用
    margin_override: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    # 顧客按「確認下單」當下看到的確認卡內容，之後比對用
    quote_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON)
    reject_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 待退給顧客的金額（docs/11 第 3 節），由程式算；管理者按「已退款」後歸零
    refund_due_twd: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow, onupdate=utcnow)

    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order", cascade="all, delete-orphan"
    )
    history: Mapped[list["OrderStatusHistory"]] = relationship(
        back_populates="order", cascade="all, delete-orphan", order_by="OrderStatusHistory.id"
    )
    quote: Mapped[Quote] = relationship()
    proofs: Mapped[list["PaymentProof"]] = relationship(
        back_populates="order", cascade="all, delete-orphan", order_by="PaymentProof.id"
    )
    payments: Mapped[list["PaymentRecord"]] = relationship(
        back_populates="order", cascade="all, delete-orphan", order_by="PaymentRecord.id"
    )
    charges: Mapped[list["OrderCharge"]] = relationship(
        back_populates="order", cascade="all, delete-orphan", order_by="OrderCharge.id"
    )
    batch: Mapped[ShippingBatch | None] = relationship(back_populates="orders")
    adjustments: Mapped[list["OrderAdjustment"]] = relationship(
        back_populates="order", cascade="all, delete-orphan", order_by="OrderAdjustment.id"
    )


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (CheckConstraint("qty > 0", name="ck_order_item_qty_positive"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))
    # System 2 一定要對應到實際存在的規格（System 1 對不到時 variant_id 為空）
    variant_id: Mapped[int] = mapped_column(ForeignKey("product_variants.id"))
    qty: Mapped[int] = mapped_column(Integer)
    unit_price_krw: Mapped[int] = mapped_column(Integer)
    # 韓國倉收貨後管理者秤的實際重量（整個品項、含數量；docs/10 第 2 節）
    actual_weight_g: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 管理者改成「已採購」時填的實際韓幣單價；沒填就當成和報價一樣（docs/11 第 7 節第 7 項）
    actual_unit_price_krw: Mapped[int | None] = mapped_column(Integer, nullable=True)
    weighed_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)
    weighed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)

    order: Mapped[Order] = relationship(back_populates="items")
    variant: Mapped[ProductVariant] = relationship()


class OrderStatusHistory(Base):
    __tablename__ = "order_status_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))
    # 訂單、付款、物流三種狀態共用這張表；狀態值存成字串，2026-12-06 前的舊值照樣保留
    kind: Mapped[HistoryKind] = mapped_column(str_enum(HistoryKind, 10), default=HistoryKind.ORDER)
    from_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    to_status: Mapped[str] = mapped_column(String(30))
    changed_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    changed_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow)
    note: Mapped[str] = mapped_column(Text, default="")

    order: Mapped[Order] = relationship(back_populates="history")


# ─────────────────────────── 付款與通知 ───────────────────────────


class PaymentProof(Base):
    """顧客上傳的訂金匯款證明，管理者核對後才算已付訂金。截圖只用假的（憲法第三條第 5 款）。"""

    __tablename__ = "payment_proofs"
    __table_args__ = (
        CheckConstraint("amount_twd > 0", name="ck_proof_amount_positive"),
        CheckConstraint("length(account_last5) = 5", name="ck_proof_last5_length"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    file_path: Mapped[str] = mapped_column(String(300))  # 後端上傳資料夾內的相對路徑
    amount_twd: Mapped[int] = mapped_column(Integer)
    account_last5: Mapped[str] = mapped_column(String(5))
    status: Mapped[ProofStatus] = mapped_column(
        str_enum(ProofStatus, 10), default=ProofStatus.PENDING
    )
    reject_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)
    created_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow)

    order: Mapped[Order] = relationship(back_populates="proofs")


class PaymentRecord(Base):
    """付款登記（模擬，不接真實金流）。查得到是誰、何時登記的。"""

    __tablename__ = "payment_records"
    __table_args__ = (CheckConstraint("amount_twd > 0", name="ck_payment_amount_positive"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    kind: Mapped[PaymentKind] = mapped_column(str_enum(PaymentKind, 10))
    amount_twd: Mapped[int] = mapped_column(Integer)
    # 訂金一律對應一筆核准的匯款證明；尾款沒有
    proof_id: Mapped[int | None] = mapped_column(ForeignKey("payment_proofs.id"), nullable=True)
    # 補款入帳對應的那筆 order_charges
    charge_id: Mapped[int | None] = mapped_column(ForeignKey("order_charges.id"), nullable=True)
    # 退款：管理者填的收款帳號末五碼（模擬資料）
    account_last5: Mapped[str | None] = mapped_column(String(5), nullable=True)
    recorded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    recorded_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow)
    note: Mapped[str] = mapped_column(Text, default="")

    order: Mapped[Order] = relationship(back_populates="payments")


class OrderCharge(Base):
    """訂單的額外費用（docs/10 第 3 節）。原成交價、訂金、尾款都不改，額外費用另外記錄。

    金額只由程式依顧客同意的條件計算（basis 存計算依據），管理者只能確認或不收。
    """

    __tablename__ = "order_charges"
    __table_args__ = (CheckConstraint("amount_twd >= 0", name="ck_order_charge_amount"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    order_item_id: Mapped[int] = mapped_column(ForeignKey("order_items.id", ondelete="CASCADE"))
    kind: Mapped[ChargeKind] = mapped_column(str_enum(ChargeKind, 15))
    status: Mapped[ChargeStatus] = mapped_column(
        str_enum(ChargeStatus, 10), default=ChargeStatus.PROPOSED
    )
    amount_twd: Mapped[int] = mapped_column(Integer)
    # 門檻、實際重量、費率、幣別、除數（內部資料，顧客端不給除數）
    basis: Mapped[dict[str, Any]] = mapped_column(JSON)
    reason: Mapped[str] = mapped_column(Text, default="")  # 不收的原因
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow)
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)

    order: Mapped[Order] = relationship(back_populates="charges")
    item: Mapped[OrderItem] = relationship()


class OrderAdjustment(Base):
    """部分缺貨的訂單修改（docs/11 第 3.2 節）。金額由程式依鎖價快照算，顧客自己決定接受或整筆取消。

    removals：[{variant_id, qty}] 缺貨的規格與數量；before／after：修改前後的售價、訂金、尾款等。
    """

    __tablename__ = "order_adjustments"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    status: Mapped[AdjustmentStatus] = mapped_column(
        str_enum(AdjustmentStatus, 10), default=AdjustmentStatus.PROPOSED
    )
    removals: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    before: Mapped[dict[str, Any]] = mapped_column(JSON)
    after: Mapped[dict[str, Any]] = mapped_column(JSON)
    reason: Mapped[str] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow)
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)

    order: Mapped[Order] = relationship(back_populates="adjustments")


class Notification(Base):
    """給顧客的站內通知。內容由程式範本產生，不經過 LLM。"""

    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(40))  # 範本名稱，例如 order_accepted
    order_id: Mapped[int | None] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), nullable=True
    )
    product_request_id: Mapped[int | None] = mapped_column(
        ForeignKey("product_requests.id", ondelete="CASCADE"), nullable=True
    )
    message: Mapped[str] = mapped_column(Text)
    read_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)
    created_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow)


# ─────────────────────────── 新商品詢價 ───────────────────────────


class ProductRequest(Base):
    """顧客問到資料庫還沒有的商品時送出的詢價。顧客的文字與網址只當資料（憲法第三條第 3 款）。"""

    __tablename__ = "product_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    session_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    query_text: Mapped[str] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[ProductRequestStatus] = mapped_column(
        str_enum(ProductRequestStatus, 10), default=ProductRequestStatus.OPEN
    )
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"), nullable=True)
    handled_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    handled_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)
    reject_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow)

    product: Mapped[Product | None] = relationship()


# ─────────────────────────── 對話與上下文 ───────────────────────────


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[str] = mapped_column(String(36), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    role: Mapped[MessageRole] = mapped_column(str_enum(MessageRole, 10))
    content: Mapped[str] = mapped_column(Text)
    # 這則回覆附帶的卡片（前端顯示用；金額以卡片為準，不從文字解析）
    cards: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    # 這則回覆的稽核結果 {"passed", "checks"}，重新讀取對話時顯示；舊資料與使用者訊息為 None
    audit: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow)


class SessionState(Base):
    """結構化會話狀態：購物車與草稿訂單存在這裡，不靠 LLM 記住（C14）。"""

    __tablename__ = "session_state"

    session_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    # [{"variant_id": 1, "qty": 2}, ...]
    cart: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    draft_order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), nullable=True)
    summary: Mapped[str] = mapped_column(Text, default="")  # 較早對話的摘要
    updated_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow, onupdate=utcnow)


# ─────────────────────────── 規則文件與驗證日誌 ───────────────────────────


class RuleDocument(Base):
    __tablename__ = "rule_documents"
    __table_args__ = (UniqueConstraint("title", "version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(100))
    version: Mapped[str] = mapped_column(String(20))
    file_path: Mapped[str] = mapped_column(String(300))
    uploaded_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    uploaded_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow)


class AuditLog(Base):
    """Audit Agent 與各項驗證的紀錄，是 Verification Log 的資料來源。"""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    agent: Mapped[str] = mapped_column(String(40))  # 被檢查的 Agent
    check_type: Mapped[str] = mapped_column(String(50))  # 例如 price_recomputed、no_internal_cost
    passed: Mapped[bool] = mapped_column(Boolean)
    original_output: Mapped[str] = mapped_column(Text, default="")
    corrected_output: Mapped[str | None] = mapped_column(Text, nullable=True)
    # passed／retried／blocked／escalated
    action_taken: Mapped[str] = mapped_column(String(20))
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    model: Mapped[str] = mapped_column(String(80), default="")  # 紀錄可重現（憲法第六條第 3 款）
    created_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow, index=True)
