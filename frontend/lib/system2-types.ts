// System 2 SSE 串流事件與卡片的型別。
// 對應後端 backend/app/schemas/system2/cards.py，兩邊必須一起修改。
// 金額一律取自卡片欄位，不從 AI 文字解析（專案憲法第四條第 3 款）。
// 後端的 Decimal 在 JSON 中是字串，datetime 是 ISO 8601 字串。

export type QuoteStatus = "estimate" | "locked";

// provided：管理者在報價聊天裡說的重量，沒說是官網或實測（2026-12-09）
export type WeightType = "official" | "provided" | "estimated" | "measured";

// 管理者最後一次確認的庫存（docs/11 第 2 節）：不是即時庫存，畫面一律附確認時間
export type StockStatus = "unknown" | "in_stock" | "out_of_stock";

// 訂單、付款、物流三種狀態分開（2026-12-06），對應後端 enums.py
export type OrderStatus =
  | "draft"
  | "pending_review"
  | "rejected"
  | "confirmed"
  | "processing"
  | "completed"
  | "cancelled";

export type PaymentStatus =
  | "unpaid"
  | "deposit_pending"
  | "deposit_paid"
  | "balance_pending"
  | "paid"
  | "refund_pending"
  | "refunded";

// 只能往後（後端 order_service.update_logistics）
export const LOGISTICS_FLOW = [
  "not_purchased",
  "purchased",
  "kr_received",
  "awaiting_consolidation",
  "shipped_tw",
  "arrived_tw",
  "packing",
  "shipped_711",
  "at_store",
  "picked_up",
] as const;
// returned_unclaimed（未取貨退回）不在流程裡：只能由「未取貨退回」按鈕改（docs/11 第 3.4 節）
export type LogisticsStatus = (typeof LOGISTICS_FLOW)[number] | "returned_unclaimed";
// 物流走到第幾步；未取貨退回算和「已取貨」同一層（後端 order_service.logistics_index）
export const logisticsIndex = (s: LogisticsStatus) =>
  LOGISTICS_FLOW.indexOf(s === "returned_unclaimed" ? "picked_up" : s);

// weight：記錄實際重量；charge：超重補款（docs/10）
// adjustment：部分缺貨的修改（docs/11）
export type HistoryKind = "order" | "payment" | "logistics" | "weight" | "charge" | "adjustment";

// 特殊商品的超重補款條件：實際重量超過門檻時，超出部分依費率補收運費。
// 顧客按「確認下單」（或確認連結的「確認訂單」）就是同意，所以卡片一定要顯示。
export type CardSurcharge = {
  threshold_per_unit_g: number; // 每件的重量門檻
  currency: "KRW" | "TWD";
  rate: string; // 超出部分每公斤
  note: string;
};

export type CardLine = {
  variant_id: number;
  product_name: string;
  brand: string;
  spec: string;
  qty: number;
  unit_price_krw: number;
  weight_g: number;
  weight_type: WeightType;
  surcharge?: CardSurcharge | null; // 2026-12-07 前的卡片沒有這個欄位
  stock_status?: StockStatus; // 產生卡片當下的庫存；舊卡片沒有，當成未確認
  stock_checked_at?: string | null;
};

export type PaymentBreakdown = {
  price_twd: number;
  deposit_twd: number;
  balance_twd: number;
  tw_shipping_twd: number;
  cod_twd: number; // 取貨付款＝尾款＋台灣運費＋已確認的超重補款
  surcharge_twd?: number; // 已確認的超重補款；報價階段是 0
};

// ── 給顧客的卡片（不含採購除數、成本、毛利）──

export type QuoteCard = {
  type: "quote";
  quote_id: number;
  status: QuoteStatus;
  items: CardLine[];
  payment: PaymentBreakdown;
  divisor_confirmed_at: string;
  weight_is_estimated: boolean;
};

export type OrderConfirmCard = {
  type: "order_confirm";
  draft_order_id: number;
  quote_id: number;
  quote_status: "estimate";
  items: CardLine[];
  payment: PaymentBreakdown;
};

// status 是字串：2026-12-06 前的舊值照樣保留；label 由後端給
export type StatusHistoryEntry = { kind: HistoryKind; status: string; label: string; changed_at: string };

export type OrderStatusCard = {
  type: "order_status";
  order_id: number;
  status: OrderStatus;
  payment_status: PaymentStatus;
  logistics_status: LogisticsStatus;
  status_label: string;
  payment_label: string;
  logistics_label: string;
  items: CardLine[];
  payment: PaymentBreakdown;
  history: StatusHistoryEntry[];
};

export type RuleCitation = {
  document_title: string;
  document_version: string;
  section: string;
  excerpt: string;
  // 購物規則頁（/rules）上同一段的錨點；舊的聊天紀錄沒有
  anchor?: string | null;
};

export type RuleAnswerCard = {
  type: "rule_answer";
  answered: boolean;
  citations: RuleCitation[];
  escalated_to_seller: boolean;
};

// 查不到商品時的詢價卡：只有顧客原本的說法與網址，沒有 AI 猜的商品資訊。
// 按「送出詢價」時呼叫 POST /api/product-requests（body: query_text、url、session_id）。
export type ProductRequestCard = {
  type: "product_request";
  query_text: string;
  url: string | null;
};

// ── 只給管理者的卡片 ──

export type SellerQuoteCard = {
  type: "seller_quote";
  quote_id: number;
  status: QuoteStatus;
  items: CardLine[];
  payment: PaymentBreakdown;
  divisor: string;
  divisor_confirmed_at: string;
  cost_twd: number;
  target_margin: string;
  actual_margin: string;
};

export type AdminQuoteStatus =
  | "draft"
  | "estimated"
  | "pending_confirmation"
  | "confirmed"
  | "locked"
  | "expired"
  | "cancelled";

export type AdminQuoteCardLine = {
  item_id: number;
  variant_id: number | null; // 暫存商品為 null
  product_name: string;
  brand: string;
  spec: string;
  qty: number;
  unit_price_krw: number | null;
  unit_weight_g: number | null;
  weight_type: WeightType;
  total_cost_twd: string;
  suggested_unit_price_twd: number;
  final_unit_price_twd: number;
  price_overridden: boolean;
  line_price_twd: number;
  actual_margin: string | null;
  surcharge?: CardSurcharge | null; // 這張報價的超重補款條件
  stock_status?: StockStatus | null;
  stock_checked_at?: string | null;
};

// 管理者報價（AI 報價助手）。完整可編輯明細用 GET /api/admin-quotes/{quote_id} 取得
export type AdminQuoteCard = {
  type: "admin_quote";
  quote_id: number;
  status: AdminQuoteStatus;
  customer_label: string;
  items: AdminQuoteCardLine[];
  divisor: string;
  divisor_is_trial: boolean;
  divisor_confirmed_at: string | null;
  price_twd: number;
  deposit_twd: number;
  balance_twd: number;
  tw_shipping_twd: number;
  cod_twd: number;
  total_cost_twd: string;
  gross_profit_twd: string;
  actual_margin: string | null;
  warnings: string[];
  confirm_blockers: string[];
};

export type Card =
  | QuoteCard
  | OrderConfirmCard
  | OrderStatusCard
  | RuleAnswerCard
  | ProductRequestCard
  | SellerQuoteCard
  | AdminQuoteCard;

// ── SSE 事件（event 名稱 → data 內容）──

export type AuditCheck = { name: string; passed: boolean; detail: string };

export type StreamEventData = {
  text: { delta: string };
  card: { card: Card };
  audit: { passed: boolean; checks: AuditCheck[] };
  error: { message: string };
  done: { session_id: string; message_id: number | null };
};

export type StreamEvent = {
  [K in keyof StreamEventData]: { event: K; data: StreamEventData[K] };
}[keyof StreamEventData];
