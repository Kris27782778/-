"""System 2 REST API 的請求與回應格式（技術架構文件「REST API」）。

請求格式一律不含 user_id 與角色：身分從登入資訊（JWT）取得（憲法第三條第 1 款）。
"""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.system2.cards import (
    AuditCheck,
    Card,
    CardSurcharge,
    OrderStatusCard,
    PaymentBreakdown,
    SellerQuoteCard,
)
from app.schemas.system2.enums import (
    AdjustmentStatus,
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

PositiveInt = Annotated[int, Field(gt=0)]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Response(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ─────────────────────────── 登入 ───────────────────────────


class LoginRequest(_Request):
    username: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=1, max_length=200)


class RegisterRequest(_Request):
    """顧客註冊（docs/09 第 2.4 節）。不收角色（多的欄位一律 422）、不收電話。"""

    username: str = Field(pattern=r"^[A-Za-z0-9]{4,30}$")  # 英數字 4～30 字
    name: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=8, max_length=200)

    @model_validator(mode="after")
    def _name_not_blank(self) -> "RegisterRequest":
        self.name = self.name.strip()
        if not self.name:
            raise ValueError("名稱不能空白")
        return self


class QuoteLinkLine(_Response):
    """確認連結頁的一個品項。只有顧客要付的金額，沒有成本、毛利、除數（C5）。"""

    product_name: str
    brand: str
    spec: str
    qty: int
    unit_price_twd: int
    line_price_twd: int
    surcharge: CardSurcharge | None = None  # 超重補款條件，按確認訂單就是同意
    weight_type: WeightType


class QuoteLinkQuote(_Response):
    items: list[QuoteLinkLine]
    price_twd: int
    deposit_twd: int
    balance_twd: int
    tw_shipping_twd: int
    cod_twd: int
    valid_until: datetime | None
    weight_is_estimated: bool


class QuoteLinkView(_Response):
    """GET /api/quote-links/{token}：顧客打開確認連結（docs/09 第 2 節）。"""

    state: Literal["open", "expired", "cancelled", "confirmed"]
    message: str
    can_confirm: bool  # 只有顧客能確認；管理者只能預覽
    order_id: int | None  # 已確認時，只有確認的本人拿得到
    quote: QuoteLinkQuote | None  # 只有 open 才附內容


class QuoteLinkConfirmed(_Response):
    order_id: int


class MeOut(_Response):
    id: int
    name: str
    role: Role


class DemoLoginRequest(_Request):
    username: str = Field(min_length=1, max_length=50)


class DemoAccountOut(_Response):
    username: str
    name: str
    role: Role


# ─────────────────────────── 商品 ───────────────────────────


class VariantOut(_Response):
    id: int
    spec: str
    price_krw: int
    price_verified: bool
    weight_g: int | None
    weight_type: WeightType
    weight_source: str
    surcharge: CardSurcharge | None  # 特殊商品的超重補款條件；None 是固定報價、不補款
    stock_status: StockStatus  # 管理者最後一次確認的庫存（不是即時庫存）
    stock_checked_at: datetime | None


class SurchargeTermsIn(_Request):
    """設定超重補款條件（特殊商品）。幣別與費率都不填就用該分類的國際運費費率。"""

    threshold_per_unit_g: PositiveInt = Field(le=30_000)  # 每件門檻（公克）
    currency: FreightCurrency | None = None
    rate: Decimal | None = Field(default=None, gt=0, max_digits=10, decimal_places=2)  # 每公斤
    note: str = Field(default="", max_length=200)  # 給顧客看的說明


class ProductOut(_Response):
    id: int
    name: str
    brand: str
    platform: str
    category: str
    shipping_class: ShippingClass
    high_risk: bool  # 高風險商品報價改用較高的毛利率
    source_url: str  # 官網來源，憲法第三條第 6 款
    checked_at: datetime
    note: str
    image_url: str | None  # 官網圖片網址（只存網址）
    has_uploaded_image: bool  # 管理者上傳的圖片，優先顯示
    image_src: str | None  # 前端顯示用；/ 開頭的是後端網址
    listed: bool  # 是否開放代購（上架）
    listed_changed_at: datetime | None
    variants: list[VariantOut]


class ParseUrlIn(_Request):
    url: str = Field(min_length=1, max_length=2000)


class ParseUrlOut(BaseModel):
    """POST /api/products/parse-url：只辨識網址（不連到網站），資料庫已有就附上商品。"""

    platform: str
    product_code: str
    canonical_url: str  # 標準網址：去掉追蹤參數、手機版網域，建檔時當來源網址
    fetched: bool  # 永遠是 false：Olive Young、MUSINSA 不允許程式擷取商品頁
    fetch_reason: str
    product: ProductOut | None  # 資料庫裡來源網址是同一個商品的那筆（含下架的）


class ParseTextIn(_Request):
    """POST /api/products/parse-text：管理者從商品頁複製的文字。只當資料，不存原文。"""

    text: str = Field(min_length=1, max_length=8000)


class ParseTextRejectedOut(BaseModel):
    field: str
    value: str
    reason: str


class ParseTextVariantOut(BaseModel):
    spec: str
    price_krw: int | None  # 這個規格自己的價格；None 就用商品的 price_krw


class ParseTextOut(BaseModel):
    """整理結果。每個欄位都在原文找得到；找不到的列在 rejected。價格一律尚未確認。"""

    brand: str | None
    name: str | None
    price_krw: int | None  # 建議填進規格的價格：有折扣價用折扣價，否則用原價
    original_price_krw: int | None
    sale_price_krw: int | None
    variants: list[ParseTextVariantOut]
    domestic_shipping_krw: int | None  # 韓國境內運費，報價時用；商品資料沒有這個欄位
    weight_g: int | None  # 原文寫了重量才有，類型是「官網標示」
    rejected: list[ParseTextRejectedOut]
    ignored_instructions: list[str]  # 疑似對 AI 下指令、核對時排除的句子
    notes: list[str]


class VariantCreate(_Request):
    """新增規格。重量三選一：填 weight_g、選備用重量表 weight_estimate_id、或先不填（不能報價）。"""

    spec: str = Field(min_length=1, max_length=120)
    price_krw: PositiveInt
    weight_g: PositiveInt | None = None
    weight_type: WeightType = WeightType.OFFICIAL  # 填 weight_g 時重量的來源
    weight_source: str = Field(default="", max_length=200)
    weight_estimate_id: PositiveInt | None = None
    price_verified: bool = False  # 表單上的「確認價格」勾選；沒勾就不能正式報價
    surcharge: SurchargeTermsIn | None = None  # 勾選「特殊商品：超重補款」時填
    stock_status: StockStatus = StockStatus.UNKNOWN  # 缺貨不能下單


class ProductCreate(_Request):
    """新增商品（POST /api/products）。來源網址必填；查詢時間不填就是現在，要帶時區。"""

    name: str = Field(min_length=1, max_length=200)
    brand: str = Field(min_length=1, max_length=80)
    platform: str = Field(min_length=1, max_length=30)
    category: str = Field(min_length=1, max_length=50)
    shipping_class: ShippingClass
    source_url: str = Field(min_length=1, max_length=500)
    checked_at: datetime | None = None
    note: str = Field(default="", max_length=2000)
    high_risk: bool = False
    image_url: str | None = Field(default=None, max_length=500)  # 官網圖片網址，可不填
    listed: bool = True  # 建檔後是否立刻開放代購
    variants: list[VariantCreate] = Field(min_length=1, max_length=50)


class ProductUpdate(_Request):
    """修改商品設定（PATCH /api/products/{id}）。沒給的欄位不變；名稱、品牌等基本資料不在這裡改。"""

    high_risk: bool | None = None
    shipping_class: ShippingClass | None = None
    source_url: str | None = Field(default=None, min_length=1, max_length=500)
    checked_at: datetime | None = None  # 重新查詢官網後更新，要帶時區
    note: str | None = Field(default=None, max_length=2000)
    image_url: str | None = Field(default=None, max_length=500)  # 空字串＝移除官網圖片網址
    listed: bool | None = None  # 上架／下架


class VariantUpdate(_Request):
    """管理者人工確認或修改規格（PATCH /api/products/variants/{id}）。

    改了價格但沒有同時勾確認，價格會變回未確認（product_service.update_variant）。
    """

    price_krw: PositiveInt | None = None
    price_verified: bool | None = None
    weight_g: PositiveInt | None = None
    weight_type: WeightType | None = None
    weight_source: str | None = Field(default=None, max_length=200)
    weight_estimate_id: PositiveInt | None = None
    # 有傳才改：傳條件＝設定或修改，傳 null＝取消特殊商品。只影響之後的新報價、新訂單
    surcharge: SurchargeTermsIn | None = None
    # 有傳就記錄確認時間；已成立的訂單不受影響（缺貨要走缺貨取消或部分缺貨）
    stock_status: StockStatus | None = None


class WeightEstimateOut(_Response):
    id: int
    category: str
    item_type: str
    weight_g: int


# ─────────────────────────── 新商品詢價 ───────────────────────────


class ProductRequestCreate(_Request):
    """顧客按詢價卡的「送出詢價」。文字與網址只當資料保存，不當成指令（憲法第三條第 3 款）。"""

    query_text: str = Field(min_length=1, max_length=500)
    url: str | None = Field(default=None, max_length=500)
    session_id: str | None = Field(default=None, max_length=36)


class ProductRequestOut(_Response):
    id: int
    query_text: str
    url: str | None
    status: ProductRequestStatus
    product_id: int | None
    product_name: str | None  # 建檔完成後連到的商品
    reject_reason: str | None
    created_at: datetime
    handled_at: datetime | None


class SellerProductRequestOut(ProductRequestOut):
    customer_name: str


class ProductRequestFulfill(_Request):
    """完成詢價：連到已有的商品（product_id），或當場新建（product），兩者擇一。"""

    product_id: PositiveInt | None = None
    product: ProductCreate | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> "ProductRequestFulfill":
        if (self.product_id is None) == (self.product is None):
            raise ValueError("product_id 與 product 要擇一填寫")
        return self


class ProductRequestReject(_Request):
    reason: str = Field(max_length=500)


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


class SurchargeTermsOut(BaseModel):
    """超重補款條件（顧客下單時同意的，取自鎖價報價）。門檻是每件的重量。"""

    threshold_per_unit_g: int
    threshold_g: int  # 門檻 × 數量
    currency: FreightCurrency
    rate: Decimal  # 每公斤
    note: str


class CustomerOrderLineOut(BaseModel):
    """顧客訂單的品項：補款條件與實際重量。"""

    id: int
    name: str
    qty: int
    actual_weight_g: int | None
    surcharge_terms: SurchargeTermsOut | None


class SellerOrderLineOut(CustomerOrderLineOut):
    """管理者後台的品項：多了能不能記錄重量（由 charge_service.check_record_weight 判斷）。"""

    variant_id: int
    estimated_weight_g: int | None  # 報價時用的重量（整個品項）
    weighed_at: datetime | None
    can_record_weight: bool
    record_weight_reason: str  # 不能記錄時的原因
    quoted_unit_price_krw: int  # 報價時的韓幣單價（填實際採購價的預設值）
    actual_unit_price_krw: int | None  # 改成已採購時填的實際韓幣單價；沒填是 None


class CustomerChargeOut(BaseModel):
    """顧客看到的補款：只有已確認、不收兩種；不含除數與不收的內部原因（C5）。"""

    id: int
    order_item_id: int
    item_name: str
    status: ChargeStatus
    status_label: str
    amount_twd: int
    threshold_g: int
    actual_weight_g: int
    excess_g: int


class SellerChargeOut(BaseModel):
    """管理者看到的補款（訂單詳情與 GET /api/order-charges），basis 含除數等計算依據。"""

    id: int
    order_id: int
    order_item_id: int
    item_name: str
    kind: ChargeKind
    status: ChargeStatus
    status_label: str
    amount_twd: int
    basis: dict[str, str | int | None]
    reason: str
    created_at: datetime
    decided_at: datetime | None
    can_decide: bool  # 現在能不能確認或改成不收（寄 7-ELEVEN 前、狀態允許）


class ActualWeightUpdate(_Request):
    """記錄實際重量（PUT /api/orders/{id}/items/{item_id}/actual-weight）。整個品項的重量。"""

    actual_weight_g: int = Field(gt=0, le=100_000)
    update_variant: bool = False  # 同時把每件重量回寫商品規格


class SurchargePreviewOut(BaseModel):
    """記錄重量對話框的即時試算（不寫入）。沒有補款條件時 terms 是 None、金額 0。"""

    terms: SurchargeTermsOut | None
    actual_weight_g: int
    excess_g: int
    amount_twd: int


class ChargeWaive(_Request):
    reason: str = Field(min_length=1, max_length=200)


class PaymentRecordOut(BaseModel):
    """付款紀錄（GET /api/payment-records）：訂金、尾款、補款分開記錄。"""

    id: int
    order_id: int
    customer_name: str
    kind: PaymentKind
    amount_twd: int
    proof_id: int | None
    charge_id: int | None
    account_last5: str | None  # 退款的收款帳號末五碼（模擬資料）
    recorded_at: datetime
    note: str


class StatusHistoryOut(_Response):
    """狀態紀錄。kind 區分訂單、付款、物流；狀態值是字串（2026-12-06 前的舊值照樣保留）。"""

    kind: HistoryKind
    from_status: str | None
    to_status: str
    changed_at: datetime
    note: str


class OrderOut(_Response):
    id: int
    user_id: int
    quote_id: int
    status: OrderStatus
    payment_status: PaymentStatus
    logistics_status: LogisticsStatus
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
    """舊的物流更新（PATCH /api/orders/{id}/status），2026-12-06 起改用 PATCH /logistics。

    舊值（ordered、arrived 等）由 API 對應成物流狀態，給還沒合併的分支緩衝，之後移除。
    """

    to_status: str = Field(max_length=30)
    note: str = Field(default="", max_length=500)


class PurchasePriceIn(_Request):
    item_id: PositiveInt
    unit_price_krw: int = Field(ge=1, le=10_000_000)


class LogisticsUpdate(_Request):
    """管理者更新物流狀態（PATCH /api/orders/{id}/logistics）：只能往後，可以跳過幾步。"""

    to_status: LogisticsStatus
    note: str = Field(default="", max_length=500)
    # 改成「已採購」時可以填實際付的韓幣單價；沒填的品項當成和報價一樣（docs/11 第 7 節第 7 項）
    purchase_prices: list[PurchasePriceIn] = Field(default_factory=list, max_length=50)


class LogisticsBatchUpdate(_Request):
    """批次更新物流（POST /api/orders/logistics:batch）：任何一筆不能改就整批不改。"""

    order_ids: list[int] = Field(min_length=1, max_length=100)
    to_status: LogisticsStatus
    note: str = Field(default="", max_length=500)


class OrderComplete(_Request):
    note: str = Field(default="", max_length=500)


class OrderCancel(_Request):
    reason: str = Field(default="", max_length=500)


class BalancePayment(_Request):
    """登記尾款（POST /api/orders/{id}/payments）。金額由系統帶入，管理者只按「已收到」。"""

    note: str = Field(default="", max_length=500)


class PaymentProofOut(_Response):
    """訂金匯款證明。截圖不直接給網址，要透過 GET /api/payment-proofs/{id}/image（會檢查權限）。"""

    id: int
    order_id: int
    amount_twd: int
    account_last5: str
    status: ProofStatus
    reject_reason: str | None
    created_at: datetime
    reviewed_at: datetime | None


class SellerPaymentProofOut(PaymentProofOut):
    """管理者核對用：附上顧客名稱與應付訂金，方便比對金額。"""

    customer_name: str
    deposit_twd: int


class PaymentInfoOut(_Response):
    """匯款資訊。唯一來源是 payment_settings，AI 不能自己說（C10）；Demo 只放模擬帳號。"""

    deposit_instructions: str
    bank_name: str
    account_name: str
    account_number: str
    balance_instructions: str


class ProofApprove(_Request):
    note: str = Field(default="", max_length=500)


class ProofReject(_Request):
    reason: str = Field(max_length=500)


class AdjustmentRemovalOut(BaseModel):
    variant_id: int
    name: str  # 商品名稱（規格）
    qty: int


class AdjustmentOut(BaseModel):
    """部分缺貨的訂單修改（docs/11 第 3.2 節）。金額都是程式算的，顧客和管理者看到的一樣。"""

    id: int
    status: AdjustmentStatus
    removals: list[AdjustmentRemovalOut]
    # price_twd、deposit_twd、balance_twd、cod_twd；before 另有 deposit_received_twd，
    # after 另有 refund_twd（已付訂金超過新售價、要退的差額）
    before: dict[str, int]
    after: dict[str, int]
    reason: str
    created_at: datetime
    decided_at: datetime | None


class AdjustmentRemovalIn(_Request):
    variant_id: PositiveInt
    qty: int = Field(ge=1, le=99)


class AdjustmentIn(_Request):
    """POST /api/orders/{id}/adjustments（與 :preview）：缺貨的規格與數量。"""

    removals: list[AdjustmentRemovalIn] = Field(min_length=1, max_length=20)
    reason: str = Field(default="", max_length=300)  # 試算可以不填，送出時必填
    mark_out_of_stock: bool = False  # 順便把這些規格標成缺貨


class SellerCancelIn(_Request):
    """POST /api/orders/{id}/seller-cancel：管理者取消已成立、尚未採購的訂單，已收的錢全額退。"""

    reason: str = Field(min_length=1, max_length=300)
    shortage_variant_ids: list[PositiveInt] = Field(default_factory=list, max_length=20)
    mark_out_of_stock: bool = False


class RefundIn(_Request):
    """POST /api/orders/{id}/refund：退完款按「已退款」。金額由系統帶入，不能改。"""

    account_last5: str = Field(pattern=r"^\d{5}$")
    note: str = Field(default="", max_length=300)


class UnclaimedIn(_Request):
    note: str = Field(min_length=1, max_length=300)


class CustomerOrderOut(BaseModel):
    """顧客看到的訂單（GET /api/orders/me）：不含除數、成本、毛利（C5）。

    能不能取消、能不能重新確認由後端依狀態流程判斷，前端照著顯示按鈕。
    """

    id: int
    status: OrderStatus
    status_label: str
    payment_status: PaymentStatus
    payment_label: str
    logistics_status: LogisticsStatus
    logistics_label: str
    source: OrderSource
    card: OrderStatusCard
    items: list[CustomerOrderLineOut]
    charges: list[CustomerChargeOut]
    reject_reason: str | None
    has_pending_proof: bool  # 訂金匯款證明待核對
    latest_proof: PaymentProofOut | None  # 最近一次上傳的匯款證明，被退回時顯示原因
    can_upload_proof: bool
    can_cancel: bool
    can_reconfirm: bool
    refund_due_twd: int  # 待退給顧客的金額（管理者退完款後歸零）
    adjustments: list[AdjustmentOut]  # 部分缺貨的修改；status 是 proposed 的等顧客決定
    created_at: datetime
    updated_at: datetime


class ActualCostOut(BaseModel):
    """集運批次結算後的實際成本（docs/11 第 4.2 節）。差額是實際－報價，正數代表比報價多花。"""

    cost_twd: int
    gross_profit_twd: int
    purchase_diff_twd: int
    freight_diff_twd: int


class SellerOrderOut(BaseModel):
    """管理者後台的訂單（GET /api/orders）：含內部成本與毛利，只回傳給管理者。

    allowed_transitions 是「這位管理者現在能把訂單改成哪些狀態」，由 order_service.check_transition
    與 permission_service 算出，前端只顯示對應的按鈕：confirmed／rejected 用 review、
    cancelled 用 cancel、completed 用 complete；物流另外看 allowed_logistics（PATCH logistics）。
    """

    id: int
    user_id: int
    customer_name: str
    status: OrderStatus
    status_label: str
    payment_status: PaymentStatus
    payment_label: str
    logistics_status: LogisticsStatus
    logistics_label: str
    source: OrderSource
    note: str  # 內部備註，不給顧客
    customer_confirmed_at: datetime | None  # 代客建單：顧客用確認連結確認的時間
    quote: SellerQuoteCard
    payment: PaymentBreakdown  # 目前的付款明細，訂金多付時已從尾款扣除；取貨付款含已確認的補款
    items: list[SellerOrderLineOut]
    charges: list[SellerChargeOut]
    surcharge_blockers: list[str]  # 寄 7-ELEVEN 前還沒決定的補款
    margin_override: Decimal | None
    reject_reason: str | None
    has_pending_proof: bool
    latest_proof: PaymentProofOut | None
    allowed_transitions: list[OrderStatus]
    allowed_logistics: list[LogisticsStatus]  # 物流下拉選單：只能往後
    can_complete: bool
    can_record_balance: bool
    # 例外處理（docs/11 第 3 節）：按鈕要不要顯示由後端判斷
    refund_due_twd: int
    adjustments: list[AdjustmentOut]
    can_seller_cancel: bool  # 缺貨或其他原因取消已成立、尚未採購的訂單
    can_adjust: bool  # 部分缺貨
    can_mark_unclaimed: bool
    can_record_refund: bool
    # 集運批次（docs/11 第 4 節）
    batch_id: int | None
    can_join_batch: bool  # 韓國倉已收貨／等待集運、還沒在批次裡
    # 已結算批次的訂單才有：實際成本與毛利（內部資料，只給管理者）
    actual: ActualCostOut | None
    history: list[StatusHistoryOut]
    status_changed_at: datetime  # 進入目前狀態的時間，前端用來顯示「已等待 N 天」
    created_at: datetime


class ReviewPreviewOut(BaseModel):
    """審核試算（GET /api/orders/{id}/review-preview），不寫入資料庫。"""

    price_twd: int
    confirmed_price_twd: int  # 顧客確認時的售價
    price_changed: bool  # 金額不同時只能退回，不能接單
    terms_changed: list[str]  # 超重補款條件和顧客確認時不同的品項；有就只能退回
    divisor_is_today: bool
    can_accept: bool
    cost_twd: int
    target_margin: Decimal
    actual_margin: Decimal
    margin_override: Decimal | None
    divisor: Decimal
    payment: PaymentBreakdown


class OrderFilter(_Request):
    status: OrderStatus | None = None
    payment_status: PaymentStatus | None = None
    logistics_status: LogisticsStatus | None = None
    user_id: PositiveInt | None = None  # 只有管理者能用


# ─────────────────────────── 除數與通知 ───────────────────────────


class FxDivisorOut(_Response):
    id: int
    value: Decimal
    source: str
    source_rate: Decimal | None
    confirmed_at: datetime


class FxDivisorStatus(BaseModel):
    """GET /api/fx/divisor：最近一次確認的除數，以及是不是今天確認的（不是就不能接單）。"""

    latest: FxDivisorOut | None
    confirmed_today: bool


class NotificationOut(_Response):
    id: int
    kind: str
    order_id: int | None
    product_request_id: int | None
    message: str
    read_at: datetime | None
    created_at: datetime


class NotificationList(BaseModel):
    unread_count: int
    items: list[NotificationOut]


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
    """驗證日誌一筆：Audit Agent 對一則 AI 回覆做的一項檢查（GET /api/audit-logs）。"""

    id: int
    session_id: str | None
    agent: str
    check_type: str
    passed: bool
    original_output: str
    corrected_output: str | None
    action_taken: str
    reason: str | None = None  # 沒通過時的原因（detail.detail）
    model: str
    created_at: datetime


# ─────────────────────────── 聊天 ───────────────────────────

# session_id 由後端產生（uuid4 字串）；前端只能沿用 done 事件回傳的值
SessionId = Annotated[
    str, Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
]


class ChatStreamRequest(_Request):
    """POST /api/chat/stream。開新對話時不帶 session_id，之後沿用 done 事件回傳的值。"""

    message: str = Field(min_length=1, max_length=2000)
    session_id: SessionId | None = None
    # 管理者在 AI 報價頁右邊開著的報價，讓 AI 知道「這張」指哪一張；顧客送了也不採用
    focus_quote_id: int | None = Field(default=None, ge=1)


class ChatAuditOut(BaseModel):
    """回覆的稽核結果（和 SSE 的 audit 事件內容相同）。"""

    passed: bool
    checks: list[AuditCheck]


class ChatMessageOut(_Response):
    id: int
    role: MessageRole
    content: str
    cards: list[Card]
    audit: ChatAuditOut | None = None  # 使用者訊息與加入這個欄位前的舊回覆沒有
    created_at: datetime


class ChatSessionOut(_Response):
    session_id: str
    messages: list[ChatMessageOut]


# ─────────────────────────── 商品牆與購物車 ───────────────────────────


class StorefrontVariantOut(BaseModel):
    variant_id: int
    spec: str
    price_krw: int  # 官網參考價（韓幣）
    orderable: bool  # 可以加入購物車
    reason: str  # 不能下單的原因
    estimate_twd: int | None  # 單件預估售價，以管理者接單鎖價為準
    weight_is_estimated: bool
    surcharge: CardSurcharge | None  # 特殊商品：實際重量超過門檻要補收運費
    stock_status: StockStatus
    stock_checked_at: datetime | None


class StorefrontProductOut(BaseModel):
    product_id: int
    name: str
    brand: str
    platform: str
    category: str
    image_src: str | None
    source_url: str  # 憲法第三條第 6 款：標明來源
    checked_at: datetime
    variants: list[StorefrontVariantOut]


class StorefrontOut(BaseModel):
    estimate_note: str
    products: list[StorefrontProductOut]


class CartItemIn(_Request):
    variant_id: PositiveInt
    qty: int = Field(ge=1, le=99)


class CartReplace(_Request):
    items: list[CartItemIn] = Field(max_length=20)


class CartLineOut(BaseModel):
    variant_id: int
    product_id: int
    name: str
    brand: str
    spec: str
    image_src: str | None
    qty: int
    orderable: bool
    reason: str
    surcharge: CardSurcharge | None  # 特殊商品的超重補款條件


class CartOut(BaseModel):
    session_id: str  # 和 AI 對話共用的購物車所在的對話
    items: list[CartLineOut]
    estimate_twd: int | None  # 整台購物車的預估售價
    weight_is_estimated: bool
    message: str


# ─────────────────────────── 後台總覽 ───────────────────────────


class DashboardTodoOut(_Response):
    """GET /api/dashboard/todo：待辦數量（只給管理者）。"""

    unsettled_batches: int  # 已寄出、還沒結算的集運批次（docs/11 第 4.3 節）
    open_requests: int
    pending_review: int
    pending_proofs: int
    to_purchase: int
    in_transit: int
    arrived_unpaid: int
    balance_due_twd: int  # 已到貨訂單取貨時要收的金額（尾款＋台灣運費）
    draft_admin_quotes: int


class DashboardMonthOut(_Response):
    month: str
    order_count: int
    revenue_twd: int
    cost_twd: int
    gross_profit_twd: int
    margin: Decimal | None
    # 已結算集運批次的訂單：實際毛利與同一批訂單的預估毛利（docs/11 第 4.3 節）
    settled_count: int
    settled_estimated_profit_twd: int
    settled_actual_profit_twd: int


class DashboardRevenueOut(_Response):
    """GET /api/dashboard/revenue：營收毛利（只給管理者，C5），是接單鎖價當下的預估。"""

    month: str
    months: list[DashboardMonthOut]
    previous_month: str
    next_month: str | None  # 已經是這個月就沒有下個月
    generated_at: datetime


# ─────────────────────────── 集運批次（docs/11 第 4 節） ───────────────────────────


class BatchOrderLineOut(BaseModel):
    order_item_id: int
    name: str  # 商品名稱（規格）
    qty: int
    actual_weight_g: int | None


class BatchOrderOut(BaseModel):
    id: int
    customer_name: str
    logistics_status: LogisticsStatus
    logistics_label: str
    items: list[BatchOrderLineOut]


class BatchAllocationOut(BaseModel):
    """分攤到每個品項的實際運費。cost_twd 用這筆訂單鎖價時的除數換算。"""

    order_id: int
    order_item_id: int
    name: str
    weight_g: int
    cost_krw: int
    divisor: Decimal
    cost_twd: Decimal


class BatchSettlementLogOut(BaseModel):
    billed_kg: int
    actual_cost_krw: int
    expected_cost_krw: int
    reason: str
    at: datetime


class BatchOut(BaseModel):
    """集運批次（GET /api/batches）。能不能寄出、結算由後端判斷，前端照著顯示按鈕。"""

    id: int
    status: BatchStatus
    note: str
    orders: list[BatchOrderOut]
    total_weight_g: int  # 目前記錄到的實際總重量
    # 每個品項都有實際重量才算得出來；否則是 None
    chargeable_kg: int | None
    expected_cost_krw: int | None
    billed_kg: int | None
    actual_cost_krw: int | None
    bill_reason: str
    allocations: list[BatchAllocationOut]
    settlements: list[BatchSettlementLogOut]
    ship_blockers: list[str]  # 寄出前要處理的事；空的才能寄出
    can_edit: bool  # 還沒寄出：可以加減訂單
    can_ship: bool
    can_settle: bool
    can_correct: bool
    created_at: datetime
    shipped_at: datetime | None
    settled_at: datetime | None


class BatchCreateIn(_Request):
    order_ids: list[PositiveInt] = Field(min_length=1, max_length=100)
    note: str = Field(default="", max_length=300)


class BatchAddIn(_Request):
    order_ids: list[PositiveInt] = Field(min_length=1, max_length=100)


class BatchShipIn(_Request):
    note: str = Field(default="", max_length=300)


class BatchSettleIn(_Request):
    """結算：帳單上的計費公斤數與金額（韓幣）。和預期不同要勾選以帳單為準並寫原因。"""

    billed_kg: int = Field(ge=1, le=10_000)
    actual_cost_krw: int = Field(ge=0, le=100_000_000)
    accept_difference: bool = False
    reason: str = Field(default="", max_length=300)


class BatchCorrectIn(_Request):
    billed_kg: int = Field(ge=1, le=10_000)
    actual_cost_krw: int = Field(ge=0, le=100_000_000)
    reason: str = Field(min_length=1, max_length=300)


class BatchSettlementPreviewOut(BaseModel):
    """結算試算（不寫入）。difference_krw＝帳單－預期。"""

    total_weight_g: int
    chargeable_kg: int
    expected_cost_krw: int
    billed_kg: int
    actual_cost_krw: int
    difference_krw: int
    allocations: list[BatchAllocationOut]


class RulesSectionOut(_Response):
    """購物規則頁的一段。anchor 和規則出處卡的 anchor 相同，可以從聊天連過來。"""

    anchor: str
    section: str
    text: str
    audience: Literal["public", "internal"]  # internal 只有管理者拿得到


class RulesDocumentOut(_Response):
    """一份規則文件，由 rules-rag-mcp 的 Resource `rules://documents/{name}` 提供。"""

    name: str
    title: str
    version: str
    sections: list[RulesSectionOut]


class RulesOut(_Response):
    documents: list[RulesDocumentOut]
