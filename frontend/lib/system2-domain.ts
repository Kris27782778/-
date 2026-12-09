// System 2 REST API 的請求與回應型別。
// 對應後端 backend/app/schemas/system2/domain.py 與 enums.py，兩邊必須一起修改。
// 後端的 Decimal 在 JSON 中是字串（例如 "0.15"），datetime 是 ISO 8601 字串。
// 請求格式一律不含 user_id 與角色：身分由登入的 cookie 決定（憲法第三條第 1 款）。

import type {
  AdminQuoteStatus,
  AuditCheck,
  Card,
  CardSurcharge,
  HistoryKind,
  LogisticsStatus,
  OrderStatus,
  OrderStatusCard,
  PaymentBreakdown,
  PaymentStatus,
  SellerQuoteCard,
  StockStatus,
  WeightType,
} from "@/lib/system2-types";

export type ShippingClass = "apparel" | "beauty" | "food";
export type ProofStatus = "pending" | "approved" | "rejected";
export type ProductRequestStatus = "open" | "fulfilled" | "rejected";


// ── 商品 ──

export type Variant = {
  id: number;
  spec: string;
  price_krw: number;
  price_verified: boolean;
  weight_g: number | null;
  weight_type: WeightType;
  weight_source: string;
  surcharge: CardSurcharge | null; // 特殊商品的超重補款條件；null 是固定報價
  stock_status: StockStatus;
  stock_checked_at: string | null;
};

// 設定超重補款條件：幣別與費率都不填就用該分類的國際運費費率
export type SurchargeTermsInput = {
  threshold_per_unit_g: number;
  currency?: FreightCurrency | null;
  rate?: string | null;
  note?: string;
};

export type Product = {
  id: number;
  name: string;
  brand: string;
  platform: string;
  category: string;
  shipping_class: ShippingClass;
  high_risk: boolean;
  source_url: string;
  checked_at: string;
  note: string;
  image_url: string | null; // 官網圖片網址（只存網址）
  has_uploaded_image: boolean; // 管理者上傳的圖片，優先顯示
  image_src: string | null; // 顯示用；「/」開頭的是後端網址，用 imageUrl() 轉換
  listed: boolean; // 是否開放代購（上架）
  listed_changed_at: string | null;
  variants: Variant[];
};

// 重量三選一：填 weight_g、選備用重量表 weight_estimate_id、或都不填（不能報價）
export type VariantCreate = {
  spec: string;
  price_krw: number;
  weight_g?: number | null;
  weight_type?: WeightType;
  weight_source?: string;
  weight_estimate_id?: number | null;
  price_verified?: boolean;
  surcharge?: SurchargeTermsInput | null;
  stock_status?: StockStatus;
};

export type ProductCreate = {
  name: string;
  brand: string;
  platform: string;
  category: string;
  shipping_class: ShippingClass;
  source_url: string;
  checked_at?: string | null;
  note?: string;
  high_risk?: boolean;
  image_url?: string | null;
  listed?: boolean;
  variants: VariantCreate[];
};

// 修改商品（PATCH /api/products/{id}）：只送要改的欄位。image_url 空字串＝移除
export type ProductUpdate = {
  high_risk?: boolean;
  source_url?: string;
  checked_at?: string;
  note?: string;
  image_url?: string;
  listed?: boolean;
};

export type VariantUpdate = {
  price_krw?: number;
  price_verified?: boolean;
  weight_g?: number;
  weight_type?: WeightType;
  weight_source?: string;
  weight_estimate_id?: number;
  surcharge?: SurchargeTermsInput | null; // 有傳才改：null＝取消特殊商品
  stock_status?: StockStatus; // 有傳就記錄確認時間
};

export type WeightEstimate = {
  id: number;
  category: string;
  item_type: string;
  weight_g: number;
};

// ── 新商品詢價 ──

export type ProductRequestCreate = {
  query_text: string;
  url: string | null;
  session_id: string | null;
};

export type ProductRequest = {
  id: number;
  query_text: string;
  url: string | null;
  status: ProductRequestStatus;
  product_id: number | null;
  product_name: string | null;
  reject_reason: string | null;
  created_at: string;
  handled_at: string | null;
};

export type SellerProductRequest = ProductRequest & { customer_name: string };

// 完成詢價：連到已有的商品，或當場新建，兩者擇一
export type ProductRequestFulfill = { product_id: number } | { product: ProductCreate };

// ── 訂單 ──

export type StatusHistory = {
  kind: HistoryKind;
  from_status: string | null; // 字串：2026-12-06 前的舊值照樣保留
  to_status: string;
  changed_at: string;
  note: string;
};

export type OrderSource = "website" | "line" | "other";

export type PaymentProof = {
  id: number;
  order_id: number;
  amount_twd: number;
  account_last5: string;
  status: ProofStatus;
  reject_reason: string | null;
  created_at: string;
  reviewed_at: string | null;
};

export type SellerPaymentProof = PaymentProof & { customer_name: string; deposit_twd: number };

export type PaymentInfo = {
  deposit_instructions: string;
  bank_name: string;
  account_name: string;
  account_number: string;
  balance_instructions: string;
};

// 顧客看到的訂單（GET /api/orders/me）：不含除數、成本、毛利（C5）。
// 能不能取消、重新確認、上傳匯款證明，由後端判斷後給 can_* 欄位，前端照著顯示按鈕。
export type CustomerOrder = {
  id: number;
  status: OrderStatus;
  status_label: string;
  payment_status: PaymentStatus;
  payment_label: string;
  logistics_status: LogisticsStatus;
  logistics_label: string;
  source: OrderSource;
  card: OrderStatusCard;
  items: CustomerOrderLine[];
  charges: CustomerCharge[];
  reject_reason: string | null;
  has_pending_proof: boolean;
  latest_proof: PaymentProof | null;
  can_upload_proof: boolean;
  can_cancel: boolean;
  can_reconfirm: boolean;
  refund_due_twd: number; // 待退給顧客的金額（管理者退完款後歸零）
  adjustments: OrderAdjustment[]; // 部分缺貨的修改；proposed 的等顧客決定
  created_at: string;
  updated_at: string;
};

// ── 例外處理（docs/11 第 3 節）──

export type AdjustmentStatus = "proposed" | "accepted" | "declined" | "withdrawn";

// 部分缺貨的訂單修改：金額都是後端用鎖價快照算的，顧客和管理者看到的一樣
export type OrderAdjustment = {
  id: number; // 試算（:preview）是 0
  status: AdjustmentStatus;
  removals: { variant_id: number; name: string; qty: number }[];
  before: {
    price_twd: number;
    deposit_twd: number;
    balance_twd: number;
    cod_twd: number;
    deposit_received_twd: number;
  };
  after: { price_twd: number; deposit_twd: number; balance_twd: number; cod_twd: number; refund_twd: number };
  reason: string;
  created_at: string;
  decided_at: string | null;
};

export type AdjustmentRequest = {
  removals: { variant_id: number; qty: number }[];
  reason?: string;
  mark_out_of_stock?: boolean;
};

// ── 集運批次（docs/11 第 4 節）：金額都由後端算 ──

export type ActualCost = {
  cost_twd: number;
  gross_profit_twd: number;
  purchase_diff_twd: number; // 實際－報價，正數代表比報價多花
  freight_diff_twd: number;
};

export type BatchStatus = "open" | "shipped" | "settled";

export type BatchAllocation = {
  order_id: number;
  order_item_id: number;
  name: string;
  weight_g: number;
  cost_krw: number;
  divisor: string;
  cost_twd: string;
};

export type ShippingBatch = {
  id: number;
  status: BatchStatus;
  note: string;
  orders: {
    id: number;
    customer_name: string;
    logistics_status: LogisticsStatus;
    logistics_label: string;
    items: { order_item_id: number; name: string; qty: number; actual_weight_g: number | null }[];
  }[];
  total_weight_g: number;
  chargeable_kg: number | null; // 每個品項都有重量才算得出來
  expected_cost_krw: number | null;
  billed_kg: number | null;
  actual_cost_krw: number | null;
  bill_reason: string;
  allocations: BatchAllocation[];
  settlements: { billed_kg: number; actual_cost_krw: number; expected_cost_krw: number; reason: string; at: string }[];
  ship_blockers: string[];
  can_edit: boolean;
  can_ship: boolean;
  can_settle: boolean;
  can_correct: boolean;
  created_at: string;
  shipped_at: string | null;
  settled_at: string | null;
};

export type BatchSettlementPreview = {
  total_weight_g: number;
  chargeable_kg: number;
  expected_cost_krw: number;
  billed_kg: number;
  actual_cost_krw: number;
  difference_krw: number; // 帳單－預期
  allocations: BatchAllocation[];
};

export type SellerCancelRequest = {
  reason: string;
  shortage_variant_ids?: number[];
  mark_out_of_stock?: boolean;
};

// ── 實際重量與超重補款（docs/10）──

export type SurchargeTerms = CardSurcharge & { threshold_g: number }; // threshold_g＝門檻×數量

export type CustomerOrderLine = {
  id: number;
  name: string;
  qty: number;
  actual_weight_g: number | null;
  surcharge_terms: SurchargeTerms | null;
};

export type SellerOrderLine = CustomerOrderLine & {
  variant_id: number;
  estimated_weight_g: number | null;
  weighed_at: string | null;
  can_record_weight: boolean;
  record_weight_reason: string;
  quoted_unit_price_krw: number; // 報價時的韓幣單價（填實際採購價的預設值）
  actual_unit_price_krw: number | null; // 改成已採購時填的實際韓幣單價
};

export type ChargeStatus = "proposed" | "confirmed" | "waived" | "cancelled";

// 顧客只看得到已確認、不收兩種；沒有除數與不收的原因
export type CustomerCharge = {
  id: number;
  order_item_id: number;
  item_name: string;
  status: ChargeStatus;
  status_label: string;
  amount_twd: number;
  threshold_g: number;
  actual_weight_g: number;
  excess_g: number;
};

export type SellerCharge = {
  id: number;
  order_id: number;
  order_item_id: number;
  item_name: string;
  kind: "overweight";
  status: ChargeStatus;
  status_label: string;
  amount_twd: number;
  basis: Record<string, string | number | null>;
  reason: string;
  created_at: string;
  decided_at: string | null;
  can_decide: boolean;
};

// 記錄重量對話框的即時試算（GET .../surcharge-preview）；沒有補款條件時 terms 是 null、金額 0
export type SurchargePreview = {
  terms: SurchargeTerms | null;
  actual_weight_g: number;
  excess_g: number;
  amount_twd: number;
};

export type PaymentKind = "deposit" | "balance" | "surcharge" | "refund";

// 付款紀錄（GET /api/payment-records）：訂金、尾款、補款分開記錄
export type PaymentRecord = {
  id: number;
  order_id: number;
  customer_name: string;
  kind: PaymentKind;
  amount_twd: number;
  proof_id: number | null;
  charge_id: number | null;
  account_last5: string | null; // 退款帳號末五碼（只有退款有）
  recorded_at: string;
  note: string;
};

// 管理者後台的訂單（GET /api/orders）：含內部成本與毛利，只回傳給管理者。
// allowed_transitions 是「現在能把訂單改成哪些狀態」，由後端算好：
// confirmed／rejected 用 review、cancelled 用 cancel、completed 用 complete。
// 物流另外看 allowed_logistics（PATCH logistics，只能往後）。
export type SellerOrder = {
  id: number;
  user_id: number;
  customer_name: string;
  status: OrderStatus;
  status_label: string;
  payment_status: PaymentStatus;
  payment_label: string;
  logistics_status: LogisticsStatus;
  logistics_label: string;
  source: OrderSource;
  note: string; // 內部備註
  customer_confirmed_at: string | null;
  quote: SellerQuoteCard;
  payment: PaymentBreakdown;
  items: SellerOrderLine[];
  charges: SellerCharge[];
  surcharge_blockers: string[]; // 寄 7-ELEVEN 前還沒決定的補款
  margin_override: string | null;
  reject_reason: string | null;
  has_pending_proof: boolean;
  latest_proof: PaymentProof | null;
  allowed_transitions: OrderStatus[];
  allowed_logistics: LogisticsStatus[];
  can_complete: boolean;
  can_record_balance: boolean;
  refund_due_twd: number;
  adjustments: OrderAdjustment[];
  can_seller_cancel: boolean; // 已成立、尚未採購：可以缺貨取消、全額退
  can_adjust: boolean; // 可以提出部分缺貨
  can_mark_unclaimed: boolean; // 已到取貨門市、尾款未入帳
  can_record_refund: boolean; // 有待退款
  batch_id: number | null; // 集運批次（docs/11 第 4 節）
  can_join_batch: boolean;
  actual: ActualCost | null; // 已結算批次的訂單才有
  history: StatusHistory[];
  status_changed_at: string;
  created_at: string;
};

// 接單前的審核試算（GET /api/orders/{id}/review-preview），不寫入資料庫
export type ReviewPreview = {
  price_twd: number;
  confirmed_price_twd: number;
  price_changed: boolean; // 金額和顧客確認時不同：只能退回，不能接單
  terms_changed: string[]; // 超重補款條件和顧客確認時不同的品項：只能退回
  divisor_is_today: boolean;
  can_accept: boolean;
  cost_twd: number;
  target_margin: string;
  actual_margin: string;
  margin_override: string | null;
  divisor: string;
  payment: PaymentBreakdown;
};

export type OrderReview = {
  decision: "accept" | "reject";
  reason?: string | null;
  margin_override?: string | null; // "0.1"～"0.3"
};

// ── 除數與通知 ──

export type FxDivisor = {
  id: number;
  value: string;
  source: string;
  source_rate: string | null;
  confirmed_at: string;
};

export type FxDivisorStatus = { latest: FxDivisor | null; confirmed_today: boolean };

export type FxDivisorConfirm = { value: string; source: string; source_rate?: string | null };

export type Notification = {
  id: number;
  kind: string;
  order_id: number | null;
  product_request_id: number | null;
  message: string;
  read_at: string | null;
  created_at: string;
};

export type NotificationList = { unread_count: number; items: Notification[] };

// ── 購物規則（GET /api/rules，來自 rules-rag-mcp 的 Resource rules://documents/{name}）──
// 顧客只拿得到 public 段落；anchor 和規則出處卡的 anchor 相同。

export type RulesSection = {
  anchor: string;
  section: string;
  text: string;
  audience: "public" | "internal";
};

export type RulesDocument = { name: string; title: string; version: string; sections: RulesSection[] };

export type Rules = { documents: RulesDocument[] };

// ── 驗證日誌（後端還沒有查詢 API，格式取自 AuditLogOut）──

export type AuditLog = {
  id: number;
  session_id: string | null;
  agent: string;
  check_type: string;
  passed: boolean;
  original_output: string;
  corrected_output: string | null;
  action_taken: string;
  reason?: string | null; // 沒通過時的原因
  model: string;
  created_at: string;
};

// ── 聊天紀錄 ──

export type ChatMessage = {
  id: number;
  role: "user" | "assistant";
  content: string;
  cards: Card[];
  audit: { passed: boolean; checks: AuditCheck[] } | null; // 使用者訊息與舊回覆沒有
  created_at: string;
};

export type ChatSession = { session_id: string; messages: ChatMessage[] };

// ─────────────────────────── 商品牆與購物車 ───────────────────────────

// 金額都是後端算好的預估價（以管理者接單鎖價為準）；前端只顯示
export type StorefrontVariant = {
  variant_id: number;
  spec: string;
  price_krw: number;
  orderable: boolean;
  reason: string;
  estimate_twd: number | null;
  weight_is_estimated: boolean;
  surcharge: CardSurcharge | null;
  stock_status: StockStatus;
  stock_checked_at: string | null;
};

export type StorefrontProduct = {
  product_id: number;
  name: string;
  brand: string;
  platform: string;
  category: string;
  image_src: string | null;
  source_url: string;
  checked_at: string;
  variants: StorefrontVariant[];
};

export type Storefront = { estimate_note: string; products: StorefrontProduct[] };

export type CartLine = {
  variant_id: number;
  product_id: number;
  name: string;
  brand: string;
  spec: string;
  image_src: string | null;
  qty: number;
  orderable: boolean;
  reason: string;
  surcharge: CardSurcharge | null;
};

export type Cart = {
  session_id: string;
  items: CartLine[];
  estimate_twd: number | null;
  weight_is_estimated: boolean;
  message: string;
};

// ── 管理者報價（AI 報價助手）與計價設定 ──
// 對應 backend/app/schemas/system2/admin_quotes.py。含除數、成本、毛利，只給管理者頁面使用。

export type FreightCurrency = "KRW" | "TWD";

export type AdminQuotePriceChange = {
  id: number;
  old_price_twd: number;
  new_price_twd: number | null; // null＝改回系統建議售價
  suggested_price_twd: number;
  reason: string;
  changed_by: number;
  changed_at: string;
};

export type AdminQuoteItem = {
  id: number;
  position: number;
  variant_id: number | null; // 暫存商品為 null
  product_name: string;
  brand: string;
  platform: string;
  category: string;
  spec: string;
  shipping_class: ShippingClass;
  high_risk: boolean;
  source_url: string;
  image_url: string | null;
  checked_at: string;
  qty: number;
  unit_price_krw: number | null;
  price_confirmed: boolean;
  price_source: string;
  unit_weight_g: number | null;
  weight_type: WeightType;
  weight_source: string;
  freight_currency: FreightCurrency;
  freight_rate: string;
  purchase_cost_twd: string;
  intl_freight_twd: string;
  domestic_share_twd: string;
  packaging_share_twd: string;
  other_share_twd: string;
  total_cost_twd: string;
  target_margin: string;
  suggested_unit_price_twd: number;
  final_price_override_twd: number | null;
  final_unit_price_twd: number;
  line_price_twd: number;
  gross_profit_twd: string;
  actual_margin: string | null;
  surcharge: CardSurcharge | null; // 這張報價的超重補款條件（選規格時帶入規格上的）
  stock_status: StockStatus | null; // 規格目前的庫存；暫存商品為 null
  stock_checked_at: string | null;
  price_changes: AdminQuotePriceChange[];
};

export type AdminQuote = {
  id: number;
  created_by: number;
  status: AdminQuoteStatus;
  customer_label: string;
  internal_note: string;
  divisor_id: number | null;
  divisor_value: string;
  divisor_source: string;
  divisor_confirmed_at: string | null;
  divisor_is_trial: boolean;
  freight_currency: FreightCurrency | null; // null＝依分類的預設費率
  freight_rate: string | null;
  domestic_shipping_krw: number | null; // null＝尚未確認（不是 0）
  packaging_twd: number | null;
  other_cost_twd: number | null;
  other_cost_note: string;
  default_margin: string;
  high_risk_margin: string;
  margin_override: string | null;
  deposit_rate: string;
  tw_shipping_twd: number;
  valid_days: number;
  total_cost_twd: string;
  price_twd: number;
  gross_profit_twd: string;
  actual_margin: string | null;
  deposit_twd: number;
  balance_twd: number;
  cod_twd: number;
  created_at: string;
  updated_at: string;
  confirmed_by: number | null;
  confirmed_at: string | null;
  valid_until: string | null;
  cancelled_at: string | null;
  items: AdminQuoteItem[];
  warnings: string[];
  confirm_blockers: string[];
  link: QuoteLinkInfo;
};

// 顧客確認連結（代客建單，docs/09 第 2 節）。完整連結只在產生時回傳一次，這裡沒有
export type QuoteLinkInfo = {
  active: boolean; // 有一條等顧客確認的連結
  source: OrderSource | null;
  note: string; // 成立後寫進訂單備註，不給顧客
  created_at: string | null;
  blockers: string[]; // 不能產生連結的原因；空的才能產生
  order_id: number | null; // 顧客確認後成立的訂單
  customer_name: string | null;
  customer_username: string | null;
  customer_confirmed_at: string | null;
};

export type QuoteLinkCreate = { source: "line" | "other"; note: string };
export type QuoteLinkCreated = { quote: AdminQuote; link_path: string };

// 顧客打開確認連結看到的內容：只有要付的金額，沒有成本、毛利、除數
export type QuoteLinkLine = {
  product_name: string;
  brand: string;
  spec: string;
  qty: number;
  unit_price_twd: number;
  line_price_twd: number;
  weight_type: "official" | "estimated" | "measured";
  surcharge?: CardSurcharge | null; // 超重補款條件，按確認訂單就是同意
};

export type QuoteLinkView = {
  state: "open" | "expired" | "cancelled" | "confirmed";
  message: string;
  can_confirm: boolean; // 只有顧客能確認；管理者只能預覽
  order_id: number | null; // 已確認時只有本人拿得到
  quote: {
    items: QuoteLinkLine[];
    price_twd: number;
    deposit_twd: number;
    balance_twd: number;
    tw_shipping_twd: number;
    cod_twd: number;
    valid_until: string | null;
    weight_is_estimated: boolean;
  } | null;
};

export type AdminQuoteSummary = {
  id: number;
  status: AdminQuoteStatus;
  customer_label: string;
  item_count: number;
  first_item_name: string;
  price_twd: number;
  actual_margin: string | null;
  created_at: string;
  updated_at: string;
  valid_until: string | null;
};

// 只放要改的欄位；值為 null 代表清空（回到預設，或額外成本回到「尚未確認」）
export type AdminQuoteUpdate = {
  customer_label?: string | null;
  internal_note?: string | null;
  divisor_value?: string | null;
  use_latest_divisor?: boolean;
  freight_currency?: FreightCurrency | null;
  freight_rate?: string | null;
  domestic_shipping_krw?: number | null;
  packaging_twd?: number | null;
  other_cost_twd?: number | null;
  other_cost_note?: string | null;
  margin?: string | null;
};

export type AdminQuoteItemUpdate = {
  qty?: number;
  price_krw?: number;
  weight?: { weight_g: number; weight_type: WeightType; weight_source?: string };
  high_risk?: boolean;
  spec?: string;
  surcharge?: SurchargeTermsInput | null; // 有傳才改：null＝拿掉這張報價的條件
};

export type AdminFinalPrice = {
  unit_price_twd: number | null; // null＝改回系統建議售價
  reason: string;
  allow_below_cost?: boolean;
};

export type ShippingRate = { shipping_class: ShippingClass; krw_per_kg: number; updated_at: string };

export type PricingSettings = {
  target_margin: string;
  high_risk_margin: string;
  deposit_rate: string;
  tw_shipping_twd: number;
  packaging_twd: number;
  admin_quote_valid_days: number;
  admin_freight_twd_per_kg: string | null; // null＝管理者報價用依分類的韓幣費率
  updated_at: string;
  shipping_rates: ShippingRate[];
};

export type PricingSettingsUpdate = {
  target_margin?: string;
  high_risk_margin?: string;
  packaging_twd?: number;
  admin_quote_valid_days?: number;
  admin_freight_twd_per_kg?: string;
  clear_admin_freight?: boolean;
};

// ─── 後台總覽（GET /api/dashboard/todo、/api/dashboard/revenue，只給管理者） ───
// 數字全部由後端 dashboard_service 計算；營收、毛利是接單鎖價當下的預估。

export type DashboardTodo = {
  unsettled_batches: number; // 已寄出、還沒結算的集運批次（docs/11 第 4.3 節）
  open_requests: number;
  pending_review: number;
  pending_proofs: number;
  to_purchase: number;
  in_transit: number;
  arrived_unpaid: number; // 尾款待收的訂單（7-ELEVEN 寄出後、管理者登記入帳前）
  balance_due_twd: number; // 這些訂單取貨時要收的金額（尾款＋台灣運費）
  draft_admin_quotes: number;
};

export type DashboardMonth = {
  month: string; // YYYY-MM（臺灣時間）
  order_count: number;
  revenue_twd: number;
  cost_twd: number;
  gross_profit_twd: number;
  margin: string | null; // 沒有訂單時為 null
  // 已結算集運批次的訂單：同一批訂單的預估毛利與實際毛利
  settled_count: number;
  settled_estimated_profit_twd: number;
  settled_actual_profit_twd: number;
};

// POST /api/products/parse-url：只辨識網址，不連到網站
export type ParsedProductUrl = {
  platform: string;
  product_code: string;
  canonical_url: string; // 去掉追蹤參數的標準網址
  fetched: boolean; // 永遠 false：Olive Young、MUSINSA 不允許程式擷取
  fetch_reason: string;
  product: Product | null; // 資料庫已有就附上（含下架的）
};

// POST /api/products/parse-text：每個值都在貼上的原文找得到；找不到的列在 rejected
export type ParsedPageText = {
  brand: string | null;
  name: string | null;
  price_krw: number | null; // 建議的價格：有折扣價用折扣價
  original_price_krw: number | null;
  sale_price_krw: number | null;
  variants: { spec: string; price_krw: number | null }[]; // price_krw 為 null 就用商品的 price_krw
  domestic_shipping_krw: number | null;
  weight_g: number | null;
  rejected: { field: string; value: string; reason: string }[];
  ignored_instructions: string[]; // 疑似對 AI 下指令、核對時排除的句子
  notes: string[];
};

export type DashboardRevenue = {
  month: string;
  months: DashboardMonth[]; // 所選月份在最前面，接著往前兩個月
  previous_month: string;
  next_month: string | null; // 已經是這個月就沒有下個月
  generated_at: string;
};
