"""System 2 REST API 的請求與回應格式（技術架構文件「REST API」）。

請求格式一律不含 user_id 與角色：身分從登入資訊（JWT）取得（憲法第三條第 1 款）。
"""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.system2.enums import OrderStatus, PaymentStatus, QuoteStatus, Role, WeightType

PositiveInt = Annotated[int, Field(gt=0)]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Response(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ─────────────────────────── 登入 ───────────────────────────


class LoginRequest(_Request):
    username: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=1, max_length=200)


class MeOut(_Response):
    id: int
    name: str
    role: Role


# ─────────────────────────── 聊天 ───────────────────────────


class ChatStreamRequest(_Request):
    session_id: str | None = Field(default=None, max_length=36)  # 不給就開新會話
    message: str = Field(min_length=1, max_length=2000)


# ─────────────────────────── 商品 ───────────────────────────


class VariantOut(_Response):
    id: int
    spec: str
    price_krw: int
    price_verified: bool
    weight_g: int | None
    weight_type: WeightType
    weight_source: str


class ProductOut(_Response):
    id: int
    name: str
    brand: str
    platform: str
    category: str
    source_url: str
    checked_at: datetime
    note: str
    variants: list[VariantOut]


class VariantUpdate(_Request):
    """管理者人工確認或修改規格（PATCH /api/products/variants/{id}）。"""

    price_krw: PositiveInt | None = None
    price_verified: bool | None = None
    weight_g: PositiveInt | None = None
    weight_type: WeightType | None = None
    weight_source: str | None = Field(default=None, max_length=200)


# ─────────────────────────── 報價 ───────────────────────────


class QuoteItemIn(_Request):
    variant_id: PositiveInt
    qty: PositiveInt = Field(le=99)


class QuoteRequest(_Request):
    """直接試算報價（POST /api/quotes，不經 LLM）。"""

    items: list[QuoteItemIn] = Field(min_length=1, max_length=50)


class FxDivisorConfirm(_Request):
    value: Decimal = Field(gt=0, max_digits=8, decimal_places=3)
    source: str = Field(min_length=1, max_length=100)
    source_rate: Decimal | None = Field(default=None, gt=0)


# ─────────────────────────── 訂單 ───────────────────────────


class OrderItemOut(_Response):
    variant_id: int
    qty: int
    unit_price_krw: int


class StatusHistoryOut(_Response):
    from_status: OrderStatus | None
    to_status: OrderStatus
    changed_at: datetime
    note: str


class OrderOut(_Response):
    id: int
    user_id: int
    quote_id: int
    status: OrderStatus
    payment_status: PaymentStatus
    price_twd: int
    deposit_twd: int
    tw_shipping_twd: int
    created_at: datetime
    items: list[OrderItemOut]
    history: list[StatusHistoryOut]


class OrderReview(_Request):
    """管理者接單或退回（POST /api/orders/{id}/review）。

    接單就是鎖價；退回必填原因，可同時修改品項與這筆的毛利率（order_service.reject_order）。
    """

    decision: Literal["accept", "reject"]
    reason: str | None = Field(default=None, max_length=500)
    # 單筆毛利率拉桿，範圍由 pricing_service.validate_margin 檢查（10%～30%）
    margin_override: Decimal | None = Field(default=None, ge=Decimal("0.1"), le=Decimal("0.3"))
    # 退回時修改後的品項；不給就沿用原本的
    items: list[QuoteItemIn] | None = Field(default=None, min_length=1, max_length=50)


class OrderStatusUpdate(_Request):
    """管理者更新物流狀態（PATCH /api/orders/{id}/status），是否合法由 order_service 檢查。"""

    to_status: OrderStatus
    note: str = Field(default="", max_length=500)


class OrderFilter(_Request):
    status: OrderStatus | None = None
    payment_status: PaymentStatus | None = None
    user_id: PositiveInt | None = None  # 只有管理者能用


# ─────────────────────────── 報價結果與驗證日誌 ───────────────────────────


class QuoteOut(_Response):
    """報價的完整內容，含內部成本，只回傳給管理者。"""

    id: int
    status: QuoteStatus
    cost_twd: int
    price_twd: int
    target_margin: Decimal
    actual_margin: Decimal
    deposit_twd: int
    tw_shipping_twd: int
    locked_at: datetime | None
    created_at: datetime


class AuditLogOut(_Response):
    id: int
    session_id: str | None
    agent: str
    check_type: str
    passed: bool
    original_output: str
    corrected_output: str | None
    action_taken: str
    model: str
    created_at: datetime
