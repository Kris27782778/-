// System 2 REST API 的請求與回應型別。
// 對應後端 backend/app/schemas/system2/domain.py 與 enums.py，兩邊必須一起修改。
// 後端的 Decimal 在 JSON 中是字串（例如 "0.15"），datetime 是 ISO 8601 字串。
// 請求格式一律不含 user_id 與角色：身分由登入的 cookie 決定（憲法第三條第 1 款）。

import type {
  Card,
  OrderStatus,
  OrderStatusCard,
  PaymentBreakdown,
  PaymentStatus,
  SellerQuoteCard,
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
  from_status: OrderStatus | null;
  to_status: OrderStatus;
  changed_at: string;
  note: string;
};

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
  card: OrderStatusCard;
  reject_reason: string | null;
  has_pending_proof: boolean;
  latest_proof: PaymentProof | null;
  can_upload_proof: boolean;
  can_cancel: boolean;
  can_reconfirm: boolean;
  created_at: string;
  updated_at: string;
};

// 管理者後台的訂單（GET /api/orders）：含內部成本與毛利，只回傳給管理者。
// allowed_transitions 是「現在能把訂單改成哪些狀態」，由後端算好：
// accepted／rejected 用 review、cancelled 用 cancel、物流狀態用 PATCH status。
export type SellerOrder = {
  id: number;
  user_id: number;
  customer_name: string;
  status: OrderStatus;
  status_label: string;
  payment_status: PaymentStatus;
  quote: SellerQuoteCard;
  payment: PaymentBreakdown;
  margin_override: string | null;
  reject_reason: string | null;
  has_pending_proof: boolean;
  latest_proof: PaymentProof | null;
  allowed_transitions: OrderStatus[];
  can_record_balance: boolean;
  history: StatusHistory[];
  status_changed_at: string;
  created_at: string;
};

// 接單前的審核試算（GET /api/orders/{id}/review-preview），不寫入資料庫
export type ReviewPreview = {
  price_twd: number;
  confirmed_price_twd: number;
  price_changed: boolean; // 金額和顧客確認時不同：只能退回，不能接單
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
  model: string;
  created_at: string;
};

// ── 聊天紀錄 ──

export type ChatMessage = {
  id: number;
  role: "user" | "assistant";
  content: string;
  cards: Card[];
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
};

export type Cart = {
  session_id: string;
  items: CartLine[];
  estimate_twd: number | null;
  weight_is_estimated: boolean;
  message: string;
};
