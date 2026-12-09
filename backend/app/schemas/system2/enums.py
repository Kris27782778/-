"""System 2 的列舉值。資料表、API、SSE 卡片共用這一份定義。"""

from enum import StrEnum


class Role(StrEnum):
    CUSTOMER = "customer"
    SELLER = "seller"  # 管理者


class OrderStatus(StrEnum):
    """訂單狀態。合法的變更由 order_service 檢查（技術架構文件「訂單狀態」）。

    2026-12-06 起訂單、付款、物流三種狀態分開（docs/09-assisted-order-status-plan.md 第 3 節）：
    這裡只表示訂單本身成立到哪裡，物流進度看 LogisticsStatus，付款看 PaymentStatus。
    """

    DRAFT = "draft"  # 草稿（確認卡）
    PENDING_REVIEW = "pending_review"  # 顧客確認下單，待管理者確認報價
    REJECTED = "rejected"  # 退回，顧客重新確認
    CONFIRMED = "confirmed"  # 已鎖價成立，待付訂金或待採購
    PROCESSING = "processing"  # 已開始採購，物流進行中
    COMPLETED = "completed"  # 已取貨且已付清
    CANCELLED = "cancelled"  # 已取消


class PaymentStatus(StrEnum):
    UNPAID = "unpaid"
    DEPOSIT_PENDING = "deposit_pending"  # 已上傳匯款證明，待管理者核對
    DEPOSIT_PAID = "deposit_paid"  # 已付訂金 50%
    BALANCE_PENDING = "balance_pending"  # 7-ELEVEN 已寄出，等取貨付款（賣貨便代收）
    PAID = "paid"  # 已付清：管理者登記尾款入帳（取貨不等於已付清）
    REFUND_PENDING = "refund_pending"  # 退款中：缺貨取消或部分缺貨多收（docs/11 第 3 節）
    REFUNDED = "refunded"  # 已退款：管理者在付款頁登記


class LogisticsStatus(StrEnum):
    """物流狀態，只能往後、不能倒退（order_service.update_logistics）。"""

    NOT_PURCHASED = "not_purchased"  # 尚未採購
    PURCHASED = "purchased"  # 已在韓國完成訂購
    KR_RECEIVED = "kr_received"  # 韓國集運倉已收貨
    AWAITING_CONSOLIDATION = "awaiting_consolidation"  # 等待集運
    SHIPPED_TW = "shipped_tw"  # 已寄往台灣
    ARRIVED_TW = "arrived_tw"  # 已抵達台灣
    PACKING = "packing"  # 打包中
    SHIPPED_711 = "shipped_711"  # 7-ELEVEN 賣貨便已寄出
    AT_STORE = "at_store"  # 已到取貨門市
    PICKED_UP = "picked_up"  # 顧客已取貨
    # 未取貨退回（docs/11 第 3.4 節）：只能從「已到取貨門市」改過去，不在一般物流順序裡
    RETURNED_UNCLAIMED = "returned_unclaimed"


class OrderSource(StrEnum):
    """訂單來源：網站是顧客自己下單；LINE／其他是管理者報價後由顧客用確認連結成立。"""

    WEBSITE = "website"
    LINE = "line"
    OTHER = "other"


class HistoryKind(StrEnum):
    """order_status_history 每一筆記的是哪一種狀態。"""

    ORDER = "order"
    PAYMENT = "payment"
    LOGISTICS = "logistics"
    WEIGHT = "weight"  # 記錄或修改實際重量（docs/10 第 2 節）
    CHARGE = "charge"  # 超重補款的確認、不收、作廢（docs/10 第 3.3 節）
    ADJUSTMENT = "adjustment"  # 部分缺貨的訂單修改：提出、接受、整筆取消、撤回（docs/11 第 3.2 節）


class QuoteStatus(StrEnum):
    ESTIMATE = "estimate"  # 預估，待管理者確認，不可稱為成交價
    LOCKED = "locked"  # 管理者已確認並鎖定的成交價


class WeightType(StrEnum):
    OFFICIAL = "official"  # 官網標示
    # 管理者提供：管理者在報價聊天裡說的重量，沒說是官網或實測（2026-12-09）。
    # 和官網標示一樣用一般毛利率；不能說成官網標示或實測
    PROVIDED = "provided"
    ESTIMATED = "estimated"  # 備用重量表估算，不可說成實測
    MEASURED = "measured"  # 實際秤重


class StockStatus(StrEnum):
    """管理者最後一次確認的庫存狀態（docs/11 第 2 節）。不是即時庫存，畫面一律附確認時間。"""

    UNKNOWN = "unknown"  # 未確認（預設）：照常報價、下單，採購時確認
    IN_STOCK = "in_stock"  # 有貨
    OUT_OF_STOCK = "out_of_stock"  # 缺貨：不能加入購物車、不能下單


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
    SURCHARGE = "surcharge"  # 超重補款（和尾款一起由賣貨便代收，docs/10 第 3.3 節）
    REFUND = "refund"  # 退款給顧客（docs/11 第 3 節）；金額是正數，方向看種類


class ProductRequestStatus(StrEnum):
    OPEN = "open"
    FULFILLED = "fulfilled"  # 已建檔，連到商品
    REJECTED = "rejected"  # 婉拒，必填原因


class AdjustmentStatus(StrEnum):
    """部分缺貨的訂單修改（docs/11 第 3.2 節）。顧客自己決定接受或整筆取消。"""

    PROPOSED = "proposed"  # 管理者提出，等顧客決定
    ACCEPTED = "accepted"  # 顧客接受，訂單照新內容繼續
    DECLINED = "declined"  # 顧客選擇整筆取消（全額退款）
    WITHDRAWN = "withdrawn"  # 管理者撤回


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


class ChargeKind(StrEnum):
    """訂單的額外費用種類（order_charges）。原成交價不改，額外費用另外記錄。"""

    OVERWEIGHT = "overweight"  # 超重補款，依顧客同意的條件計算


class ChargeStatus(StrEnum):
    PROPOSED = "proposed"  # 程式依實際重量算出，等管理者決定
    CONFIRMED = "confirmed"  # 管理者確認，取貨時和尾款一起收
    WAIVED = "waived"  # 管理者決定不收（必填原因）
    CANCELLED = "cancelled"  # 重量修改後舊的建議作廢
