"""SSE 串流事件與卡片格式（`POST /api/chat/stream`）。

前端依 `card.type` 顯示元件，金額一律取自卡片，不從 AI 文字解析（憲法第四條第 3 款）。
前端對應的 TypeScript 型別在 `frontend/lib/system2-types.ts`，兩邊要一起修改。

卡片分兩類：
- 給顧客看的卡片（quote、order_confirm、order_status、rule_answer、product_request）
  **不含**採購除數、成本、毛利（C5）。
- 給管理者看的卡片（seller_quote、admin_quote）只會送給管理者角色。

顧客與管理者都在本系統登入操作，報價直接以卡片顯示給顧客，
不另外產生給 LINE 貼上的報價訊息（2026-11-30 決定）。
"""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from app.schemas.system2.enums import (
    AdminQuoteStatus,
    FreightCurrency,
    HistoryKind,
    LogisticsStatus,
    OrderStatus,
    PaymentStatus,
    QuoteStatus,
    StockStatus,
    WeightType,
)

PositiveInt = Annotated[int, Field(gt=0)]
NonNegativeInt = Annotated[int, Field(ge=0)]


class _Strict(BaseModel):
    # 多餘欄位一律拒絕，避免 LLM 或程式偷塞內部資料進卡片
    model_config = ConfigDict(extra="forbid")


# ─────────────────────────── 共用片段 ───────────────────────────


class CardSurcharge(_Strict):
    """特殊商品的超重補款條件（docs/10 第 3.1 節）：實際重量超過門檻時，超出部分依費率補收運費。

    顧客按確認下單（或確認連結的確認訂單）就是同意這個條件，所以卡片一定要顯示。
    """

    threshold_per_unit_g: PositiveInt  # 每件的重量門檻
    currency: FreightCurrency
    rate: Decimal = Field(gt=0)  # 超出部分每公斤
    note: str = ""


class CardLine(_Strict):
    """卡片上的一個品項。"""

    variant_id: PositiveInt
    product_name: str
    brand: str
    spec: str
    qty: PositiveInt
    unit_price_krw: PositiveInt  # 官網參考價（韓幣），顧客可見
    weight_g: PositiveInt
    weight_type: WeightType  # 估算重量要照實標示，不可說成實測（C3）
    # 特殊商品才有；2026-12-07 前的快照沒有這個欄位，當成沒有條件
    surcharge: CardSurcharge | None = None
    # 產生卡片當下，管理者最後一次確認的庫存（docs/11 第 2 節）；舊快照沒有，當成未確認
    stock_status: StockStatus = StockStatus.UNKNOWN
    stock_checked_at: datetime | None = None


class PaymentBreakdown(_Strict):
    """顧客要付的金額。由 pricing_service 計算，卡片只負責檢查彼此一致。"""

    price_twd: PositiveInt  # 商品售價（不含台灣運費）
    deposit_twd: NonNegativeInt  # 訂金（50%）
    balance_twd: NonNegativeInt  # 尾款
    tw_shipping_twd: NonNegativeInt  # 賣貨便運費，與商品收入分開記錄
    cod_twd: NonNegativeInt  # 取貨時貨到付款金額 = 尾款 + 台灣運費 + 已確認的超重補款
    # 已確認的超重補款（docs/10 第 3.3 節）。報價階段一定是 0；舊的快照沒有這個欄位，也當成 0
    surcharge_twd: NonNegativeInt = 0

    @model_validator(mode="after")
    def _amounts_consistent(self) -> "PaymentBreakdown":
        if self.deposit_twd + self.balance_twd != self.price_twd:
            raise ValueError("訂金加尾款必須等於售價")
        if self.balance_twd + self.tw_shipping_twd + self.surcharge_twd != self.cod_twd:
            raise ValueError("貨到付款金額必須等於尾款加台灣運費加超重補款")
        return self


# ─────────────────────────── 給顧客的卡片 ───────────────────────────


class QuoteCard(_Strict):
    type: Literal["quote"] = "quote"
    quote_id: PositiveInt
    status: QuoteStatus  # estimate 時前端必須標示「預估，待管理者確認」（C9）
    items: list[CardLine] = Field(min_length=1)
    payment: PaymentBreakdown
    divisor_confirmed_at: datetime  # 只給確認時間，不給除數本身（C5、C7）
    weight_is_estimated: bool  # 任一品項重量為估算時為 True


class OrderConfirmCard(_Strict):
    """草稿訂單確認卡。顧客按「確認下單」時前端呼叫 POST /api/orders/{id}/confirm，不經過 LLM。"""

    type: Literal["order_confirm"] = "order_confirm"
    draft_order_id: PositiveInt
    quote_id: PositiveInt
    quote_status: Literal[QuoteStatus.ESTIMATE] = QuoteStatus.ESTIMATE
    items: list[CardLine] = Field(min_length=1)  # 內容來自 session_state，不靠 LLM 記住（C14）
    payment: PaymentBreakdown


class StatusHistoryEntry(_Strict):
    """狀態紀錄的一筆。kind 區分訂單、付款、物流；status 是字串，2026-12-06 前的舊值照樣保留。"""

    kind: HistoryKind
    status: str
    label: str
    changed_at: datetime


class OrderStatusCard(_Strict):
    type: Literal["order_status"] = "order_status"
    order_id: PositiveInt
    status: OrderStatus
    payment_status: PaymentStatus
    logistics_status: LogisticsStatus
    status_label: str
    payment_label: str
    logistics_label: str
    items: list[CardLine] = Field(min_length=1)
    payment: PaymentBreakdown
    history: list[StatusHistoryEntry]


class RuleCitation(_Strict):
    document_title: str
    document_version: str
    section: str  # 段落編號
    excerpt: str
    # 購物規則頁（/rules）上同一段的錨點，例如 rules-3；舊的聊天紀錄沒有這個欄位
    anchor: str | None = None


class RuleAnswerCard(_Strict):
    """規則問答的出處。文件找不到依據時 answered=False 並轉給管理者（C8、C10）。"""

    type: Literal["rule_answer"] = "rule_answer"
    answered: bool
    citations: list[RuleCitation]
    escalated_to_seller: bool = False

    @model_validator(mode="after")
    def _citations_required(self) -> "RuleAnswerCard":
        if self.answered and not self.citations:
            raise ValueError("有回答就必須附上規則文件出處")
        return self


class ProductRequestCard(_Strict):
    """查不到商品時的詢價卡（架構文件流程 D）。

    只放顧客原本的說法與網址，不放 AI 猜的商品名稱、規格或價格（C2）。
    顧客按「送出詢價」時前端呼叫 POST /api/product-requests，不經過 LLM。
    文字與網址只當資料顯示與保存，不當成指令（憲法第三條第 3 款）。
    """

    type: Literal["product_request"] = "product_request"
    query_text: str = Field(min_length=1, max_length=500)  # 顧客原本的說法
    url: str | None = Field(default=None, max_length=500)  # 顧客貼的商品網址


# ─────────────────────────── 只給管理者的卡片 ───────────────────────────


class SellerQuoteCard(_Strict):
    """管理者審核報價用，含內部成本與毛利，只能送給管理者角色。"""

    type: Literal["seller_quote"] = "seller_quote"
    quote_id: PositiveInt
    status: QuoteStatus
    items: list[CardLine] = Field(min_length=1)
    payment: PaymentBreakdown
    divisor: Decimal = Field(gt=0)
    divisor_confirmed_at: datetime
    cost_twd: PositiveInt
    target_margin: Decimal = Field(gt=0, lt=1)
    actual_margin: Decimal = Field(lt=1)


class AdminQuoteCardLine(_Strict):
    item_id: PositiveInt
    variant_id: PositiveInt | None  # 暫存商品為空
    product_name: str
    brand: str
    spec: str
    qty: PositiveInt
    unit_price_krw: PositiveInt | None  # 還沒有價格時為空（報價停在草稿）
    unit_weight_g: PositiveInt | None
    weight_type: WeightType
    total_cost_twd: Decimal = Field(ge=0)
    suggested_unit_price_twd: NonNegativeInt
    final_unit_price_twd: NonNegativeInt
    price_overridden: bool  # 管理者自訂售價
    line_price_twd: NonNegativeInt
    actual_margin: Decimal | None
    surcharge: CardSurcharge | None = None  # 這張報價的超重補款條件（可和商品規格的不同）
    stock_status: StockStatus | None = None  # 資料庫裡的規格才有；暫存商品為空
    stock_checked_at: datetime | None = None


class AdminQuoteCard(_Strict):
    """管理者報價（AI 報價助手）。內容由 admin_quote_service 產生，含成本與毛利，只給管理者。

    卡片只顯示摘要；前端用 quote_id 呼叫 GET /api/admin-quotes/{id} 取得可編輯的完整明細。
    """

    type: Literal["admin_quote"] = "admin_quote"
    quote_id: PositiveInt
    status: AdminQuoteStatus
    customer_label: str
    items: list[AdminQuoteCardLine] = Field(min_length=1)
    divisor: Decimal = Field(gt=0)
    divisor_is_trial: bool
    divisor_confirmed_at: datetime | None
    price_twd: NonNegativeInt  # 草稿（缺價格或重量）時為 0
    deposit_twd: NonNegativeInt
    balance_twd: NonNegativeInt
    tw_shipping_twd: NonNegativeInt
    cod_twd: NonNegativeInt
    total_cost_twd: Decimal = Field(ge=0)
    gross_profit_twd: Decimal
    actual_margin: Decimal | None
    warnings: list[str]
    confirm_blockers: list[str]


Card = Annotated[
    QuoteCard
    | OrderConfirmCard
    | OrderStatusCard
    | RuleAnswerCard
    | ProductRequestCard
    | SellerQuoteCard
    | AdminQuoteCard,
    Field(discriminator="type"),
]
CUSTOMER_CARD_TYPES = frozenset(
    {"quote", "order_confirm", "order_status", "rule_answer", "product_request"}
)
SELLER_ONLY_CARD_TYPES = frozenset({"seller_quote", "admin_quote"})

card_adapter: TypeAdapter[Card] = TypeAdapter(Card)


# ─────────────────────────── SSE 事件 ───────────────────────────


class TextEvent(_Strict):
    event: Literal["text"] = "text"
    delta: str


class CardEvent(_Strict):
    event: Literal["card"] = "card"
    card: Card


class AuditCheck(_Strict):
    name: str  # 例如 price_recomputed、divisor_confirmed、no_internal_cost
    passed: bool
    detail: str = ""


class AuditEvent(_Strict):
    """Audit Agent 的驗證結果，前端可顯示「已驗算」等標記。"""

    event: Literal["audit"] = "audit"
    passed: bool
    checks: list[AuditCheck]


class ErrorEvent(_Strict):
    event: Literal["error"] = "error"
    message: str  # 給使用者看的說明，不含內部錯誤細節


class DoneEvent(_Strict):
    event: Literal["done"] = "done"
    session_id: str
    message_id: PositiveInt | None = None


StreamEvent = Annotated[
    TextEvent | CardEvent | AuditEvent | ErrorEvent | DoneEvent,
    Field(discriminator="event"),
]


def to_sse(event: TextEvent | CardEvent | AuditEvent | ErrorEvent | DoneEvent) -> str:
    """轉成 SSE 格式：`event:` 行加上 `data:` JSON。"""
    payload = event.model_dump_json(exclude={"event"})
    return f"event: {event.event}\ndata: {payload}\n\n"
