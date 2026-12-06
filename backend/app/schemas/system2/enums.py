"""System 2 的列舉值。資料表、API、SSE 卡片共用這一份定義。"""

from enum import StrEnum


class Role(StrEnum):
    CUSTOMER = "customer"
    SELLER = "seller"  # 管理者


class OrderStatus(StrEnum):
    """訂單狀態。合法的變更由 order_service 檢查（技術架構文件「訂單狀態」）。"""

    DRAFT = "draft"  # 草稿（確認卡）
    PENDING_REVIEW = "pending_review"  # 待管理者確認
    ACCEPTED = "accepted"  # 已確認，待付訂金
    ORDERED = "ordered"  # 已完成訂購
    KR_RECEIVED = "kr_received"  # 韓國端已收貨
    AWAITING_CONSOLIDATION = "awaiting_consolidation"  # 等待集運
    SHIPPED_TW = "shipped_tw"  # 已寄往臺灣
    ARRIVED = "arrived"  # 已到貨
    REJECTED = "rejected"  # 退回，顧客重新確認
    CANCELLED = "cancelled"  # 已取消


class PaymentStatus(StrEnum):
    UNPAID = "unpaid"
    DEPOSIT_PAID = "deposit_paid"  # 已付訂金 50%
    PAID = "paid"  # 已付清（取貨時賣貨便貨到付款）


class QuoteStatus(StrEnum):
    ESTIMATE = "estimate"  # 預估，待管理者確認，不可稱為成交價
    LOCKED = "locked"  # 管理者已確認並鎖定的成交價


class WeightType(StrEnum):
    OFFICIAL = "official"  # 官網標示
    ESTIMATED = "estimated"  # 備用重量表估算，不可說成實測
    MEASURED = "measured"  # 實際秤重


class ShippingClass(StrEnum):
    """國際運費分類，各自有每公斤費率（shipping_rates 表）。"""

    APPAREL = "apparel"  # 服飾／鞋包
    BEAUTY = "beauty"  # 美妝／雜貨
    FOOD = "food"  # 食品／保健


class ProofStatus(StrEnum):
    PENDING = "pending"  # 訂金待核對
    APPROVED = "approved"
    REJECTED = "rejected"


class PaymentKind(StrEnum):
    DEPOSIT = "deposit"  # 訂金（經匯款證明核對）
    BALANCE = "balance"  # 尾款（賣貨便貨到付款）


class ProductRequestStatus(StrEnum):
    OPEN = "open"
    FULFILLED = "fulfilled"  # 已建檔，連到商品
    REJECTED = "rejected"  # 婉拒，必填原因


class BatchStatus(StrEnum):
    OPEN = "open"  # 收集中
    SHIPPED = "shipped"  # 已出貨，待物流帳單
    SETTLED = "settled"  # 已依物流帳單結算


class MessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


class AdminQuoteStatus(StrEnum):
    """管理者報價（admin_quotes）的狀態，與顧客詢價的 QuoteStatus 分開。

    P0 只開放 draft／estimated／confirmed／expired／cancelled；pending_confirmation（等顧客回覆）
    與 locked（轉成訂單鎖價）留給代客建單（docs/07-admin-quotation-plan.md 第 4 節）。
    """

    DRAFT = "draft"  # 還缺價格或重量，算不出完整報價
    ESTIMATED = "estimated"  # 已試算，可編輯
    PENDING_CONFIRMATION = "pending_confirmation"  # 已傳給顧客，等顧客回覆（P1）
    CONFIRMED = "confirmed"  # 管理者確認，不能再改
    LOCKED = "locked"  # 已轉成訂單並鎖價（P1）
    EXPIRED = "expired"  # 確認後超過有效天數
    CANCELLED = "cancelled"


class FreightCurrency(StrEnum):
    """國際運費的計價幣別。"""

    KRW = "KRW"  # ₩/kg，要除以採購除數
    TWD = "TWD"  # NT$/kg
