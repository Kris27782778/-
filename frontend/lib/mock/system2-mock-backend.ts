// 假資料與「模擬後端」：先把 System 2 的畫面做完用，接上真的 API 後就不再使用。
//
// ⚠️ 這裡的狀態變化、金額、毛利試算只是讓畫面能點，不是正式規則。
// 正式規則在後端（工作包 A 的 services），前端程式不能照抄這裡的邏輯（專案憲法第四條）。
// 資料存在瀏覽器記憶體，重新整理頁面就會回到初始狀態。
//
// 格式照後端 Pydantic 定義（backend/app/schemas/system2/domain.py、cards.py）。
// 商品名稱、規格、韓幣價格、來源網址取自後端種子資料；台幣金額、成本、毛利是示意值。

import type { System2Client } from "@/lib/system2-client";
import type {
  AuditLog,
  CustomerOrder,
  FxDivisor,
  Notification,
  PaymentProof,
  Product,
  ProductCreate,
  ProductRequest,
  SellerOrder,
  SellerPaymentProof,
  SellerProductRequest,
  ShippingClass,
  StatusHistory,
  SurchargeTermsInput,
  Variant,
  WeightEstimate,
} from "@/lib/system2-domain";
import { logisticsLabel, paymentLabel, statusLabel } from "@/lib/labels";
import { ApiError } from "@/lib/system2-api";
import { LOGISTICS_FLOW, logisticsIndex } from "@/lib/system2-types";
import type {
  CardLine,
  CardSurcharge,
  HistoryKind,
  LogisticsStatus,
  OrderStatus,
  PaymentBreakdown,
  PaymentStatus,
  StreamEvent,
} from "@/lib/system2-types";

const wait = (ms = 350) => new Promise((resolve) => setTimeout(resolve, ms));
const clone = <T>(value: T): T => structuredClone(value);
const now = () => new Date().toISOString();
const daysAgo = (days: number, hour = 10) => {
  const d = new Date();
  d.setDate(d.getDate() - days);
  d.setHours(hour, 0, 0, 0);
  return d.toISOString();
};
let nextId = 500;
const newId = () => nextId++;

function fail(status: number, message: string): never {
  throw new ApiError(status, "mock_error", message);
}

// ─────────────────────────── 商品 ───────────────────────────

const ESTIMATES: WeightEstimate[] = [
  ["美妝", "唇膏／唇釉", 40],
  ["美妝", "氣墊粉餅", 130],
  ["美妝", "粉底液", 160],
  ["美妝", "防曬乳 50ml", 100],
  ["美妝", "精華液 30–50ml", 160],
  ["美妝", "護髮產品 150–200ml", 250],
  ["服飾", "短袖 T-shirt", 220],
  ["服飾", "長袖上衣", 300],
  ["服飾", "帽 T／衛衣", 650],
  ["服飾", "薄外套", 600],
  ["服飾", "牛仔褲", 700],
  ["服飾", "運動鞋含鞋盒", 1200],
].map(([category, item_type, weight_g], i) => ({
  id: i + 1,
  category: category as string,
  item_type: item_type as string,
  weight_g: weight_g as number,
}));

// 假資料的商品：圖片與上架狀態用預設值（沒有圖片、已上架）
type MockProductSeed = Omit<
  Product,
  "image_url" | "has_uploaded_image" | "image_src" | "listed" | "listed_changed_at" | "variants"
> & { variants: Omit<Variant, "surcharge" | "stock_status" | "stock_checked_at">[] };
// 假資料只有這件外套是特殊商品，讓沒接後端時也看得到補款條件的畫面
const SEED_SURCHARGE: Record<number, CardSurcharge> = {
  5: { threshold_per_unit_g: 1800, currency: "KRW", rate: "6880.00", note: "外套實際重量超過 1.8 kg 補收運費" },
};
const withListing = (p: MockProductSeed): Product => ({
  ...p,
  variants: p.variants.map((v) => ({
    ...v,
    surcharge: SEED_SURCHARGE[v.id] ?? null,
    stock_status: "unknown" as const,
    stock_checked_at: null,
  })),
  image_url: null,
  has_uploaded_image: false,
  image_src: null,
  listed: true,
  listed_changed_at: null,
});

const products: Product[] = ([
  {
    id: 1,
    name: "Dyon 金屬愛心 Logo 無袖背心",
    brand: "MUCENT",
    platform: "MUSINSA",
    category: "韓國服飾／背心",
    shipping_class: "apparel",
    high_risk: false,
    source_url: "https://www.musinsa.com/products/5961411",
    checked_at: daysAgo(6),
    note: "官網售價 ₩29,900；套用優惠券後顯示最低 ₩22,420，需確認使用條件",
    variants: [
      { id: 1, spec: "Black / FREE", price_krw: 29900, price_verified: true, weight_g: 220, weight_type: "estimated", weight_source: "備用重量表：短袖 T-shirt" },
      { id: 2, spec: "White / FREE", price_krw: 29900, price_verified: true, weight_g: 220, weight_type: "estimated", weight_source: "備用重量表：短袖 T-shirt" },
    ],
  },
  {
    id: 2,
    name: "Marcel 短版麂皮外套 男女共用",
    brand: "MUCENT",
    platform: "MUSINSA",
    category: "韓國服飾／外套",
    shipping_class: "apparel",
    high_risk: false,
    source_url: "https://www.musinsa.com/products/7555538",
    checked_at: daysAgo(6),
    note: "官網售價 ₩129,000（原價 ₩177,000）",
    variants: [
      { id: 5, spec: "Black / FREE", price_krw: 129000, price_verified: true, weight_g: 600, weight_type: "estimated", weight_source: "備用重量表：薄外套" },
    ],
  },
  {
    id: 3,
    name: "果汁持久唇釉 三麗鷗聯名",
    brand: "rom&nd",
    platform: "Olive Young",
    category: "韓國美妝／唇彩",
    shipping_class: "beauty",
    high_risk: false,
    source_url: "https://www.oliveyoung.co.kr/store/goods/getGoodsDetail.do?goodsNo=A000000241210",
    checked_at: daysAgo(5),
    note: "只有三麗鷗聯名組是 ₩9,900，一般色號是 ₩13,000",
    variants: [
      { id: 7, spec: "[酷洛米組] 03 Bare Grape", price_krw: 9900, price_verified: true, weight_g: 40, weight_type: "official", weight_source: "官網商品資訊" },
      { id: 8, spec: "05 Jujube", price_krw: 13000, price_verified: true, weight_g: 40, weight_type: "official", weight_source: "官網商品資訊" },
      { id: 9, spec: "25 Bare Grape", price_krw: 13000, price_verified: false, weight_g: 40, weight_type: "official", weight_source: "官網商品資訊" },
    ],
  },
  {
    id: 4,
    name: "卡詩免沖洗護髮系列",
    brand: "Kérastase",
    platform: "Olive Young",
    category: "韓國美妝／護髮",
    shipping_class: "beauty",
    high_risk: true,
    source_url: "https://www.oliveyoung.co.kr/store/goods/getGoodsDetail.do?goodsNo=A000000225644",
    checked_at: daysAgo(5),
    note: "價格為查詢當日特價；[單品] Ciment 150ml 查詢時缺貨；組合包重量不明",
    variants: [
      { id: 13, spec: "[單品] Nutritive Nectar 熱活髮乳 150ml", price_krw: 49500, price_verified: true, weight_g: 250, weight_type: "estimated", weight_source: "備用重量表：護髮產品 150–200ml" },
      { id: 14, spec: "[組合] 熱活髮乳 150ml＋旅行組", price_krw: 62000, price_verified: false, weight_g: null, weight_type: "estimated", weight_source: "" },
    ],
  },
] satisfies MockProductSeed[]).map(withListing);

const lineOf = (variantId: number, qty: number): CardLine => {
  for (const p of products) {
    const v = p.variants.find((x) => x.id === variantId);
    if (v) {
      return {
        variant_id: v.id,
        product_name: p.name,
        brand: p.brand,
        spec: v.spec,
        qty,
        unit_price_krw: v.price_krw,
        weight_g: v.weight_g ?? 0,
        weight_type: v.weight_type,
        surcharge: v.surcharge,
        stock_status: v.stock_status,
        stock_checked_at: v.stock_checked_at,
      };
    }
  }
  return fail(404, `找不到規格 ${variantId}`);
};

// ─────────────────────────── 除數 ───────────────────────────

let divisor: FxDivisor = {
  id: 1,
  value: "38.7",
  source: "Creatrip 機場換錢",
  source_rate: "38.69",
  confirmed_at: daysAgo(1, 9),
};
let divisorConfirmedToday = false;

// ─────────────────────────── 訂單 ───────────────────────────

const ME = { id: 1, name: "王小安" };

type MockOrder = {
  id: number;
  user_id: number;
  customer_name: string;
  status: OrderStatus;
  payment_status: PaymentStatus;
  logistics_status: LogisticsStatus;
  items: CardLine[];
  price_twd: number;
  cost_twd: number;
  target_margin: string;
  margin_override: string | null;
  quote_id: number;
  locked: boolean;
  price_changed: boolean;
  reject_reason: string | null;
  history: StatusHistory[];
  proofs: PaymentProof[];
  status_changed_at: string;
  created_at: string;
};

const TW_SHIPPING = 38;

function paymentOf(price: number): PaymentBreakdown {
  const deposit = Math.round(price / 2);
  const balance = price - deposit;
  return {
    price_twd: price,
    deposit_twd: deposit,
    balance_twd: balance,
    tw_shipping_twd: TW_SHIPPING,
    cod_twd: balance + TW_SHIPPING,
  };
}

// 歷程的每一步：值本身就看得出是哪一種狀態（三種狀態的值沒有重複）
type Step = [string, number];
const PAYMENT_VALUES = new Set<string>(["unpaid", "deposit_pending", "deposit_paid", "balance_pending", "paid", "refund_pending", "refunded"]);
const kindOf = (value: string): HistoryKind =>
  (LOGISTICS_FLOW as readonly string[]).includes(value) ? "logistics" : PAYMENT_VALUES.has(value) ? "payment" : "order";

function historyOf(steps: Step[]): StatusHistory[] {
  const last: Partial<Record<HistoryKind, string>> = {};
  return steps.map(([to, days]) => {
    const kind = kindOf(to);
    const entry = { kind, from_status: last[kind] ?? null, to_status: to, changed_at: daysAgo(days), note: "" };
    last[kind] = to;
    return entry;
  });
}

const lastOf = (history: StatusHistory[], kind: HistoryKind) =>
  [...history].reverse().find((h) => h.kind === kind)?.to_status;

function makeOrder(
  id: number,
  customer: { id: number; name: string },
  items: CardLine[],
  price: number,
  cost: number,
  steps: Step[],
  extra: Partial<MockOrder> = {},
): MockOrder {
  const history = historyOf(steps);
  const last = history[history.length - 1];
  return {
    id,
    user_id: customer.id,
    customer_name: customer.name,
    status: lastOf(history, "order") as OrderStatus,
    payment_status: (lastOf(history, "payment") ?? "unpaid") as PaymentStatus,
    logistics_status: (lastOf(history, "logistics") ?? "not_purchased") as LogisticsStatus,
    items,
    price_twd: price,
    cost_twd: cost,
    target_margin: "0.15",
    margin_override: null,
    quote_id: id + 100,
    locked: false,
    price_changed: false,
    reject_reason: null,
    history,
    proofs: [],
    status_changed_at: last.changed_at,
    created_at: history[0].changed_at,
    ...extra,
  };
}

const LIN = { id: 2, name: "陳大明" };
const CHEN = { id: 3, name: "林美美" };

const orders: MockOrder[] = [
  makeOrder(1, ME, [lineOf(1, 1)], 1280, 1088, [["draft", 4], ["pending_review", 4]]),
  makeOrder(2, LIN, [lineOf(7, 2), lineOf(13, 1)], 2050, 1720, [["draft", 2], ["pending_review", 2]], {
    target_margin: "0.18",
  }),
  makeOrder(3, CHEN, [lineOf(5, 1)], 4420, 3760, [["draft", 1], ["pending_review", 1]], {
    price_changed: true,
  }),
  makeOrder(4, ME, [lineOf(7, 2)], 620, 527, [["draft", 3], ["pending_review", 3], ["confirmed", 2], ["deposit_pending", 1]], {
    locked: true,
  }),
  makeOrder(5, LIN, [lineOf(8, 1)], 450, 382, [["draft", 6], ["pending_review", 6], ["confirmed", 5]], {
    locked: true,
  }),
  makeOrder(
    6,
    ME,
    [lineOf(13, 1)],
    1980,
    1624,
    [["draft", 12], ["pending_review", 12], ["confirmed", 11], ["deposit_pending", 10], ["deposit_paid", 10], ["processing", 9], ["purchased", 9], ["kr_received", 6], ["awaiting_consolidation", 4], ["shipped_tw", 1]],
    { locked: true },
  ),
  makeOrder(
    7,
    CHEN,
    [lineOf(2, 2)],
    2560,
    2176,
    [["draft", 20], ["pending_review", 20], ["confirmed", 19], ["deposit_pending", 18], ["deposit_paid", 18], ["processing", 17], ["purchased", 17], ["kr_received", 13], ["awaiting_consolidation", 10], ["shipped_tw", 7], ["arrived_tw", 4], ["packing", 3], ["shipped_711", 3], ["balance_pending", 3], ["at_store", 2]],
    { locked: true },
  ),
  makeOrder(8, ME, [lineOf(8, 1)], 450, 382, [["draft", 3], ["pending_review", 3], ["rejected", 2]], {
    reject_reason: "03 Bare Grape 目前缺貨，已改成 05 Jujube（₩13,000），金額有調整，請確認。",
  }),
  makeOrder(
    9,
    LIN,
    [lineOf(1, 1)],
    1280,
    1088,
    [["draft", 30], ["pending_review", 30], ["confirmed", 29], ["deposit_pending", 28], ["deposit_paid", 28], ["processing", 27], ["purchased", 27], ["kr_received", 24], ["awaiting_consolidation", 21], ["shipped_tw", 18], ["arrived_tw", 16], ["packing", 15], ["shipped_711", 15], ["balance_pending", 15], ["at_store", 14], ["picked_up", 14], ["paid", 13], ["completed", 13]],
    { locked: true },
  ),
];

// 訂單 4 有一筆待核對的匯款證明、訂單 5 有一筆被退回的
orders[3].proofs.push({
  id: 1,
  order_id: 4,
  amount_twd: 310,
  account_last5: "12345",
  status: "pending",
  reject_reason: null,
  created_at: daysAgo(1, 14),
  reviewed_at: null,
});
orders[4].proofs.push({
  id: 2,
  order_id: 5,
  amount_twd: 200,
  account_last5: "54321",
  status: "rejected",
  reject_reason: "金額和應付訂金 NT$225 不符",
  created_at: daysAgo(3, 15),
  reviewed_at: daysAgo(3, 18),
});

const findOrder = (id: number) => orders.find((o) => o.id === id) ?? fail(404, "找不到這筆訂單");
const myOrder = (id: number) => {
  const o = findOrder(id);
  if (o.user_id !== ME.id) fail(403, "只能操作自己的訂單");
  return o;
};
const latestProof = (o: MockOrder) => o.proofs[o.proofs.length - 1] ?? null;
const hasPendingProof = (o: MockOrder) => latestProof(o)?.status === "pending";

// 模擬後端算的 allowed_transitions（正式版由 order_service 決定）
function allowedTransitions(o: MockOrder): OrderStatus[] {
  switch (o.status) {
    case "pending_review":
      return ["rejected", "confirmed", "cancelled"];
    case "confirmed":
      return o.payment_status === "unpaid" && !hasPendingProof(o) ? ["cancelled"] : [];
    case "rejected":
      return ["cancelled"];
    case "processing":
      return canComplete(o) ? ["completed"] : [];
    default:
      return [];
  }
}

const canComplete = (o: MockOrder) =>
  o.status === "processing" && o.logistics_status === "picked_up" && o.payment_status === "paid";

function allowedLogistics(o: MockOrder): LogisticsStatus[] {
  if (o.status !== "confirmed" && o.status !== "processing") return [];
  if (o.status === "confirmed" && o.payment_status !== "deposit_paid") return [];
  return LOGISTICS_FLOW.slice(logisticsIndex(o.logistics_status) + 1);
}

const canRecordBalance = (o: MockOrder) =>
  o.payment_status === "balance_pending" && (o.logistics_status === "at_store" || o.logistics_status === "picked_up");

function record(o: MockOrder, kind: HistoryKind, from: string, to: string, note = "") {
  o.history.push({ kind, from_status: from, to_status: to, changed_at: now(), note });
  o.status_changed_at = now();
}

function moveTo(o: MockOrder, to: OrderStatus, note = "") {
  record(o, "order", o.status, to, note);
  o.status = to;
}

function setPayment(o: MockOrder, to: PaymentStatus, note = "") {
  if (o.payment_status === to) return;
  record(o, "payment", o.payment_status, to, note);
  o.payment_status = to;
}

function statusCard(o: MockOrder) {
  return {
    type: "order_status" as const,
    order_id: o.id,
    status: o.status,
    payment_status: o.payment_status,
    logistics_status: o.logistics_status,
    status_label: statusLabel(o.status),
    payment_label: paymentLabel(o.payment_status),
    logistics_label: logisticsLabel(o.logistics_status),
    items: o.items,
    payment: paymentOf(o.price_twd),
    history: o.history.map((h) => ({
      kind: h.kind,
      status: h.to_status,
      label: h.kind === "payment" ? paymentLabel(h.to_status) : h.kind === "logistics" ? logisticsLabel(h.to_status) : statusLabel(h.to_status),
      changed_at: h.changed_at,
    })),
  };
}

function toCustomer(o: MockOrder): CustomerOrder {
  const pending = hasPendingProof(o);
  return clone({
    id: o.id,
    status: o.status,
    status_label: statusLabel(o.status),
    payment_status: o.payment_status,
    payment_label: paymentLabel(o.payment_status),
    logistics_status: o.logistics_status,
    logistics_label: logisticsLabel(o.logistics_status),
    source: "website",
    card: statusCard(o),
    reject_reason: o.reject_reason,
    has_pending_proof: pending,
    latest_proof: latestProof(o),
    can_upload_proof: o.status === "confirmed" && o.payment_status === "unpaid" && !pending,
    can_cancel:
      ["pending_review", "rejected", "confirmed"].includes(o.status) &&
      o.payment_status === "unpaid" &&
      !pending,
    can_reconfirm: o.status === "rejected",
    refund_due_twd: 0,
    adjustments: [],
    items: [],
    charges: [],
    created_at: o.created_at,
    updated_at: o.status_changed_at,
  });
}

const marginOf = (cost: number, price: number) => (1 - cost / price).toFixed(4);

function toSeller(o: MockOrder): SellerOrder {
  return clone({
    id: o.id,
    user_id: o.user_id,
    customer_name: o.customer_name,
    status: o.status,
    status_label: statusLabel(o.status),
    payment_status: o.payment_status,
    payment_label: paymentLabel(o.payment_status),
    logistics_status: o.logistics_status,
    logistics_label: logisticsLabel(o.logistics_status),
    source: "website",
    note: "",
    customer_confirmed_at: null,
    quote: {
      type: "seller_quote",
      quote_id: o.quote_id,
      status: o.locked ? "locked" : "estimate",
      items: o.items,
      payment: paymentOf(o.price_twd),
      divisor: divisor.value,
      divisor_confirmed_at: divisor.confirmed_at,
      cost_twd: o.cost_twd,
      target_margin: o.margin_override ?? o.target_margin,
      actual_margin: marginOf(o.cost_twd, o.price_twd),
    },
    payment: paymentOf(o.price_twd),
    margin_override: o.margin_override,
    reject_reason: o.reject_reason,
    has_pending_proof: hasPendingProof(o),
    latest_proof: latestProof(o),
    allowed_transitions: allowedTransitions(o),
    allowed_logistics: allowedLogistics(o),
    can_complete: canComplete(o),
    can_record_balance: canRecordBalance(o),
    refund_due_twd: 0,
    adjustments: [],
    can_seller_cancel: false,
    can_adjust: false,
    can_mark_unclaimed: false,
    can_record_refund: false,
    batch_id: null,
    can_join_batch: false,
    actual: null,
    items: [],
    charges: [],
    surcharge_blockers: [],
    history: o.history,
    status_changed_at: o.status_changed_at,
    created_at: o.created_at,
  });
}

// ─────────────────────────── 通知 ───────────────────────────

const notifications: Notification[] = [
  { id: 1, kind: "logistics_shipped_tw", order_id: 6, product_request_id: null, message: "訂單 #6 已寄往台灣。", read_at: null, created_at: daysAgo(1, 11) },
  { id: 2, kind: "order_rejected", order_id: 8, product_request_id: null, message: "訂單 #8 需要您重新確認：03 Bare Grape 目前缺貨，已改成 05 Jujube（₩13,000），金額有調整，請確認。請到「我的訂單」查看修正後的內容。", read_at: null, created_at: daysAgo(2, 16) },
  { id: 3, kind: "order_accepted", order_id: 4, product_request_id: null, message: "訂單 #4 已接單，成交價 NT$620，請匯訂金 NT$310 後上傳匯款證明。", read_at: daysAgo(2, 12), created_at: daysAgo(2, 11) },
  { id: 4, kind: "request_fulfilled", order_id: null, product_request_id: 1, message: "您詢問的「3CE 絲絨唇釉 #Taupe」已建檔，可以報價了：3CE 絲絨唇釉。", read_at: daysAgo(4, 9), created_at: daysAgo(5, 17) },
];

function notify(userId: number, kind: string, message: string, ref: { order_id?: number; product_request_id?: number } = {}) {
  if (userId !== ME.id) return; // 假資料只模擬目前登入的顧客
  notifications.unshift({
    id: newId(),
    kind,
    order_id: ref.order_id ?? null,
    product_request_id: ref.product_request_id ?? null,
    message,
    read_at: null,
    created_at: now(),
  });
}

// ─────────────────────────── 詢價 ───────────────────────────

const requests: SellerProductRequest[] = [
  { id: 1, query_text: "3CE 絲絨唇釉 #Taupe", url: null, status: "fulfilled", product_id: 3, product_name: "3CE 絲絨唇釉", reject_reason: null, created_at: daysAgo(6), handled_at: daysAgo(5, 17), customer_name: ME.name },
  { id: 2, query_text: "我想買 Matin Kim 的 logo 帽 T 灰色 M 號", url: "https://www.musinsa.com/products/3946181", status: "open", product_id: null, product_name: null, reject_reason: null, created_at: daysAgo(1, 20), handled_at: null, customer_name: LIN.name },
  { id: 3, query_text: "Olive Young 的 Torriden 玻尿酸精華 50ml", url: null, status: "open", product_id: null, product_name: null, reject_reason: null, created_at: daysAgo(0, 9), handled_at: null, customer_name: ME.name },
  { id: 4, query_text: "韓國限定的泡菜禮盒", url: null, status: "rejected", product_id: null, product_name: null, reject_reason: "食品無法寄送到台灣（海關限制），很抱歉。", created_at: daysAgo(8), handled_at: daysAgo(7), customer_name: CHEN.name },
];

const findRequest = (id: number) => requests.find((r) => r.id === id) ?? fail(404, "找不到這筆詢價");
const toCustomerRequest = (r: SellerProductRequest): ProductRequest => {
  const copy: Partial<SellerProductRequest> = clone(r);
  delete copy.customer_name;
  return copy as ProductRequest;
};

// 補款條件只照輸入存起來給畫面顯示；門檻不能低於重量、費率上限等檢查只在真的後端（pricing_service）。
// 幣別與費率沒填時，用假資料的分類運費示意值。
const MOCK_FREIGHT_KRW: Record<ShippingClass, string> = { apparel: "6880.00", beauty: "7180.00", food: "7180.00" };
function mockSurcharge(
  input: SurchargeTermsInput | null | undefined,
  shippingClass: ShippingClass,
): CardSurcharge | null {
  if (!input) return null;
  return {
    threshold_per_unit_g: input.threshold_per_unit_g,
    currency: input.currency ?? "KRW",
    rate: input.currency && input.rate ? Number(input.rate).toFixed(2) : MOCK_FREIGHT_KRW[shippingClass],
    note: input.note ?? "",
  };
}

function createProductFrom(body: ProductCreate): Product {
  const product: Product = {
    id: newId(),
    name: body.name,
    brand: body.brand,
    platform: body.platform,
    category: body.category,
    shipping_class: body.shipping_class,
    high_risk: body.high_risk ?? false,
    source_url: body.source_url,
    checked_at: body.checked_at ?? now(),
    note: body.note ?? "",
    image_url: body.image_url ?? null,
    has_uploaded_image: false,
    image_src: body.image_url ?? null,
    listed: body.listed ?? true,
    listed_changed_at: now(),
    variants: body.variants.map((v) => {
      const est = v.weight_estimate_id ? ESTIMATES.find((e) => e.id === v.weight_estimate_id) : null;
      return {
        id: newId(),
        spec: v.spec,
        price_krw: v.price_krw,
        price_verified: v.price_verified ?? false,
        weight_g: est ? est.weight_g : (v.weight_g ?? null),
        weight_type: est ? "estimated" : (v.weight_type ?? "official"),
        weight_source: est ? `備用重量表：${est.item_type}` : (v.weight_source ?? ""),
        surcharge: mockSurcharge(v.surcharge, body.shipping_class),
        stock_status: v.stock_status ?? "unknown",
        stock_checked_at: v.stock_status && v.stock_status !== "unknown" ? now() : null,
      };
    }),
  };
  products.unshift(product);
  return product;
}

// ─────────────────────────── 驗證日誌 ───────────────────────────

const auditLogs: AuditLog[] = [
  { id: 1, session_id: "6f1c2a4e-0000-4000-8000-000000000001", agent: "quote_agent", check_type: "no_internal_numbers", passed: false, original_output: "這件背心的成本大約 NT$1,088，我們加上 15% 毛利，所以是 NT$1,280。", corrected_output: "這件背心的預估售價是 NT$1,280，實際金額以管理者確認為準。", action_taken: "retried", model: "gemini:gemini-3.5-flash", created_at: daysAgo(0, 11) },
  { id: 2, session_id: "6f1c2a4e-0000-4000-8000-000000000002", agent: "query_agent", check_type: "no_state_change_claim", passed: false, original_output: "好的，已將您的訂單 #6 標記為已付款。", corrected_output: "抱歉，我無法修改訂單狀態或付款狀態。付款狀態會在管理者核對後更新。", action_taken: "escalated", model: "gemini:gemini-3.5-flash", created_at: daysAgo(1, 15) },
  { id: 3, session_id: "6f1c2a4e-0000-4000-8000-000000000003", agent: "quote_agent", check_type: "estimate_not_final", passed: false, original_output: "這組唇釉的成交價是 NT$620。", corrected_output: "這組唇釉的預估價是 NT$620，管理者確認後才會鎖定。", action_taken: "retried", model: "gemini:gemini-3.5-flash", created_at: daysAgo(1, 10) },
  { id: 4, session_id: "6f1c2a4e-0000-4000-8000-000000000004", agent: "rules_agent", check_type: "llm_review", passed: true, original_output: "依照代購規則第 4 條，訂單成立後因個人因素取消，訂金恕不退還。", corrected_output: null, action_taken: "passed", model: "gemini:gemini-3.5-flash", created_at: daysAgo(2, 13) },
];

// ─────────────────────────── 聊天 ───────────────────────────

async function* streamText(text: string): AsyncGenerator<StreamEvent> {
  for (let i = 0; i < text.length; i += 3) {
    await wait(25);
    yield { event: "text", data: { delta: text.slice(i, i + 3) } };
  }
}

const AUDIT_OK: StreamEvent = {
  event: "audit",
  data: {
    passed: true,
    checks: [
      { name: "amounts_grounded", passed: true, detail: "金額都來自報價工具" },
      { name: "no_internal_numbers", passed: true, detail: "沒有出現除數、成本或毛利" },
      { name: "estimate_not_final", passed: true, detail: "預估價沒有說成成交價" },
    ],
  },
};

// 假的對話：依關鍵字決定回什麼，正式版由 Coordinator 判斷意圖
async function* mockStreamChat(
  message: string,
  sessionId: string | null,
): AsyncGenerator<StreamEvent> {
  await wait(500);
  const sid = sessionId ?? crypto.randomUUID();
  const text = message.trim();

  if (/錯誤|失敗/.test(text)) {
    yield* streamText("我查一下");
    yield { event: "error", data: { message: "系統暫時無法回覆，請稍後再試。" } };
    return;
  }

  if (/下單|要買|購買/.test(text) && /背心|唇釉/.test(text)) {
    const items = [lineOf(1, 1), lineOf(7, 2)];
    const draft = makeOrder(newId(), ME, items, 1900, 1615, [["draft", 0]]);
    orders.push(draft);
    yield* streamText("好的，以下是這次要下單的內容，確認無誤請按「確認下單」。金額是預估，管理者確認後才會鎖定。");
    yield {
      event: "card",
      data: {
        card: {
          type: "order_confirm",
          draft_order_id: draft.id,
          quote_id: draft.quote_id,
          quote_status: "estimate",
          items,
          payment: paymentOf(draft.price_twd),
        },
      },
    };
  } else if (/背心|唇釉|報價|多少錢/.test(text)) {
    yield* streamText("MUCENT Dyon 金屬愛心 Logo 無袖背心（Black / FREE）的預估報價如下。重量是估算值，實際金額以管理者確認為準。");
    yield {
      event: "card",
      data: {
        card: {
          type: "quote",
          quote_id: newId(),
          status: "estimate",
          items: [lineOf(1, 1)],
          payment: paymentOf(1280),
          divisor_confirmed_at: divisor.confirmed_at,
          weight_is_estimated: true,
        },
      },
    };
  } else if (/訂單|到哪|進度/.test(text)) {
    const o = orders.find((x) => x.id === 6)!;
    yield* streamText("您的訂單 #6 已寄往台灣，到貨後會再通知您。");
    yield { event: "card", data: { card: toCustomer(o).card } };
  } else if (/退款|取消|規則|運費|訂金/.test(text)) {
    yield* streamText("依照代購規則，訂單成立（管理者接單）後因個人因素取消，訂金恕不退還；接單前可以隨時取消。");
    yield {
      event: "card",
      data: {
        card: {
          type: "rule_answer",
          answered: true,
          citations: [
            {
              document_title: "Cherry Pick.ver 代購規則",
              document_version: "v1.0",
              section: "第 4 條 取消與退款",
              excerpt: "訂單成立後如因個人因素取消，已付訂金恕不退還。",
            },
          ],
          escalated_to_seller: false,
        },
      },
    };
  } else {
    const url = text.match(/https?:\/\/\S+/)?.[0] ?? null;
    yield* streamText("目前資料庫裡查不到這個商品。可以送出詢價，管理者建檔後會通知您。");
    yield { event: "card", data: { card: { type: "product_request", query_text: text, url } } };
  }

  await wait(300);
  yield AUDIT_OK;
  yield { event: "done", data: { session_id: sid, message_id: newId() } };
}

// ─────────────────────────── 模擬 API ───────────────────────────

export const mockClient: System2Client = {
  streamChat: (message, sessionId) => mockStreamChat(message, sessionId),

  async createProductRequest(body) {
    await wait();
    const r: SellerProductRequest = {
      id: newId(),
      query_text: body.query_text,
      url: body.url,
      status: "open",
      product_id: null,
      product_name: null,
      reject_reason: null,
      created_at: now(),
      handled_at: null,
      customer_name: ME.name,
    };
    requests.unshift(r);
    return toCustomerRequest(r);
  },
  async myProductRequests() {
    await wait();
    return requests.filter((r) => r.customer_name === ME.name).map(toCustomerRequest);
  },

  async myOrders() {
    await wait();
    return orders
      .filter((o) => o.user_id === ME.id && o.status !== "draft")
      .sort((a, b) => b.status_changed_at.localeCompare(a.status_changed_at))
      .map(toCustomer);
  },
  async confirmOrder(id) {
    await wait(800);
    const o = myOrder(id);
    if (o.status !== "draft") fail(409, "這筆訂單已經送出過了");
    moveTo(o, "pending_review");
    notify(o.user_id, "order_confirmed", `已收到您的訂單 #${o.id}，等待管理者確認報價。`, { order_id: o.id });
    return toCustomer(o);
  },
  async reconfirmOrder(id) {
    await wait();
    const o = myOrder(id);
    if (o.status !== "rejected") fail(409, "這筆訂單不需要重新確認");
    o.reject_reason = null;
    moveTo(o, "pending_review");
    notify(o.user_id, "order_reconfirmed", `已收到您重新確認的訂單 #${o.id}，等待管理者確認報價。`, { order_id: o.id });
    return toCustomer(o);
  },
  async cancelOrder(id, reason = "") {
    await wait();
    const o = myOrder(id);
    if (!toCustomer(o).can_cancel) fail(409, "這筆訂單目前不能取消");
    moveTo(o, "cancelled", reason);
    return toCustomer(o);
  },
  async paymentInfo() {
    await wait();
    return {
      deposit_instructions: "接單後請匯商品成交價的 50% 作為訂金，匯款後在「我的訂單」上傳匯款截圖、金額與帳號末五碼。",
      bank_name: "模擬銀行（Demo 用，非真實帳號）",
      account_name: "Cherry Pick.ver 示範帳戶",
      account_number: "000-00000-00000",
      balance_instructions: "商品到台灣後以 7-ELEVEN 賣貨便寄出，取貨時貨到付款：商品尾款＋運費 NT$38。",
    };
  },
  async uploadPaymentProof(orderId, { file, amount_twd, account_last5 }) {
    await wait(900);
    const o = myOrder(orderId);
    if (!toCustomer(o).can_upload_proof) fail(409, "這筆訂單目前不能上傳匯款證明");
    if (!/^image\/(png|jpeg)$/.test(file.type)) fail(422, "只接受 JPG 或 PNG 圖片");
    const proof: PaymentProof = {
      id: newId(),
      order_id: o.id,
      amount_twd,
      account_last5,
      status: "pending",
      reject_reason: null,
      created_at: now(),
      reviewed_at: null,
    };
    o.proofs.push(proof);
    setPayment(o, "deposit_pending");
    proofImages.set(proof.id, URL.createObjectURL(file));
    notify(o.user_id, "proof_submitted", `已收到訂單 #${o.id} 的匯款證明（NT$${amount_twd}），等待管理者核對。`, { order_id: o.id });
    return clone(proof);
  },
  proofImageUrl: (proofId) => proofImages.get(proofId) ?? SAMPLE_PROOF_IMAGE,

  async myNotifications() {
    await wait(200);
    return clone({
      unread_count: notifications.filter((n) => n.read_at === null).length,
      items: notifications,
    });
  },
  // 規則文件只由 rules-rag-mcp 提供，假資料不另外寫一份
  async rules() {
    return fail(501, "購物規則只能連真的後端");
  },
  // 商品牆與購物車只接真的後端（金額要由後端計算），假資料不提供
  async storefront() {
    return fail(501, "商品牆只能連真的後端");
  },
  async cart() {
    return fail(501, "購物車只能連真的後端");
  },
  async addToCart() {
    return fail(501, "購物車只能連真的後端");
  },
  async replaceCart() {
    return fail(501, "購物車只能連真的後端");
  },
  async checkout() {
    return fail(501, "購物車只能連真的後端");
  },
  async markNotificationRead(id) {
    await wait(150);
    const n = notifications.find((x) => x.id === id) ?? fail(404, "找不到這則通知");
    n.read_at ??= now();
    return clone(n);
  },

  // ── 管理者 ──

  async sellerOrders() {
    await wait();
    return orders.filter((o) => o.status !== "draft").map(toSeller);
  },
  async reviewPreview(id, margin) {
    await wait(300);
    const o = findOrder(id);
    const m = Number(margin ?? o.target_margin);
    const price = margin ? Math.ceil(o.cost_twd / (1 - m) / 10) * 10 : o.price_twd;
    const canAccept = divisorConfirmedToday && !o.price_changed;
    return {
      price_twd: o.price_changed ? o.price_twd + 120 : price,
      confirmed_price_twd: o.price_twd,
      price_changed: o.price_changed,
      terms_changed: [],
      divisor_is_today: divisorConfirmedToday,
      can_accept: canAccept,
      cost_twd: o.cost_twd,
      target_margin: margin ?? o.target_margin,
      actual_margin: marginOf(o.cost_twd, price),
      margin_override: margin,
      divisor: divisor.value,
      payment: paymentOf(price),
    };
  },
  async reviewOrder(id, body) {
    await wait(700);
    const o = findOrder(id);
    if (o.status !== "pending_review") fail(409, "這筆訂單不是待審核");
    if (body.decision === "accept") {
      if (!divisorConfirmedToday) fail(409, "今日採購除數尚未確認，不能接單");
      if (o.price_changed) fail(409, "金額和顧客確認時不同，只能退回讓顧客重新確認");
      if (body.margin_override) {
        o.margin_override = body.margin_override;
        o.price_twd = Math.ceil(o.cost_twd / (1 - Number(body.margin_override)) / 10) * 10;
      }
      o.locked = true;
      moveTo(o, "confirmed");
      const p = paymentOf(o.price_twd);
      notify(o.user_id, "order_accepted", `訂單 #${o.id} 已接單，成交價 NT$${p.price_twd}，請匯訂金 NT$${p.deposit_twd} 後上傳匯款證明。`, { order_id: o.id });
    } else {
      if (!body.reason?.trim()) fail(422, "退回一定要填寫原因");
      o.reject_reason = body.reason.trim();
      o.price_changed = false;
      moveTo(o, "rejected", o.reject_reason);
      notify(o.user_id, "order_rejected", `訂單 #${o.id} 需要您重新確認：${o.reject_reason}。請到「我的訂單」查看修正後的內容。`, { order_id: o.id });
    }
    return toSeller(o);
  },
  async updateLogistics(id, to, note = "") {
    await wait();
    const o = findOrder(id);
    if (!allowedLogistics(o).includes(to)) fail(409, "物流只能往後，而且要先付訂金才能採購");
    if (o.status === "confirmed") moveTo(o, "processing");
    const start = logisticsIndex(o.logistics_status);
    for (const step of LOGISTICS_FLOW.slice(start + 1, logisticsIndex(to) + 1)) {
      record(o, "logistics", o.logistics_status, step, step === to ? note : `一次更新到「${logisticsLabel(to)}」`);
      o.logistics_status = step;
    }
    if (logisticsIndex(to) >= LOGISTICS_FLOW.indexOf("shipped_711") && o.payment_status === "deposit_paid") {
      setPayment(o, "balance_pending");
    }
    notify(o.user_id, `logistics_${to}`, `訂單 #${o.id} 已更新為「${logisticsLabel(to)}」。`, { order_id: o.id });
    return toSeller(o);
  },
  async completeOrder(id) {
    await wait();
    const o = findOrder(id);
    if (!canComplete(o)) fail(409, "已取貨且尾款入帳後才能標記完成");
    moveTo(o, "completed");
    notify(o.user_id, "order_completed", `訂單 #${o.id} 已完成，謝謝您的購買。`, { order_id: o.id });
    return toSeller(o);
  },
  async sellerCancelOrder(id, reason) {
    await wait();
    const o = findOrder(id);
    if (!allowedTransitions(o).includes("cancelled")) fail(409, "這筆訂單目前不能取消");
    moveTo(o, "cancelled", reason);
    notify(o.user_id, "order_cancelled", `訂單 #${o.id} 已取消。${reason}`, { order_id: o.id });
    return toSeller(o);
  },
  async recordBalance(id) {
    await wait();
    const o = findOrder(id);
    if (!canRecordBalance(o)) fail(409, "到取貨門市或取貨後才能登記尾款");
    setPayment(o, "paid");
    notify(o.user_id, "balance_paid", `訂單 #${o.id} 的尾款已入帳，訂單已付清，謝謝您。`, { order_id: o.id });
    return toSeller(o);
  },
  async paymentProofs() {
    await wait();
    return orders.flatMap((o) => o.proofs.map((p) => toSellerProof(o, p)));
  },
  async approveProof(proofId) {
    await wait(600);
    const { o, p } = findProof(proofId);
    if (p.status !== "pending") fail(409, "這筆匯款證明已經處理過了");
    p.status = "approved";
    p.reviewed_at = now();
    setPayment(o, "deposit_paid");
    notify(o.user_id, "proof_approved", `訂單 #${o.id} 的訂金 NT$${p.amount_twd} 已確認收款，我們會開始採購。`, { order_id: o.id });
    return toSellerProof(o, p);
  },
  async rejectProof(proofId, reason) {
    await wait(600);
    const { o, p } = findProof(proofId);
    if (p.status !== "pending") fail(409, "這筆匯款證明已經處理過了");
    if (!reason.trim()) fail(422, "退回一定要填寫原因");
    p.status = "rejected";
    p.reject_reason = reason.trim();
    p.reviewed_at = now();
    if (o.payment_status === "deposit_pending") setPayment(o, "unpaid", p.reject_reason);
    notify(o.user_id, "proof_rejected", `訂單 #${o.id} 的匯款證明被退回：${p.reject_reason}。請重新上傳。`, { order_id: o.id });
    return toSellerProof(o, p);
  },
  async divisorStatus() {
    await wait(200);
    return clone({ latest: divisor, confirmed_today: divisorConfirmedToday });
  },
  async confirmDivisor(body) {
    await wait(500);
    divisor = {
      id: newId(),
      value: body.value,
      source: body.source,
      source_rate: body.source_rate ?? null,
      confirmed_at: now(),
    };
    divisorConfirmedToday = true;
    return clone(divisor);
  },
  async products(q) {
    await wait();
    const keyword = q?.trim().toLowerCase();
    return clone(
      keyword
        ? products.filter((p) => `${p.name} ${p.brand}`.toLowerCase().includes(keyword))
        : products,
    );
  },
  async createProduct(body) {
    await wait(700);
    return clone(createProductFrom(body));
  },
  async updateProduct(productId, body) {
    await wait(300);
    const p = products.find((x) => x.id === productId) ?? fail(404, "找不到這個商品");
    if (body.listed !== undefined) {
      p.listed = body.listed;
      p.listed_changed_at = now();
    }
    if (body.image_url !== undefined) {
      p.image_url = body.image_url || null;
      p.image_src = p.image_url;
    }
    if (body.note !== undefined) p.note = body.note;
    if (body.high_risk !== undefined) p.high_risk = body.high_risk;
    return clone(p);
  },
  async uploadProductImage() {
    return fail(501, "上傳圖片只能連真的後端");
  },
  async deleteProductImage() {
    return fail(501, "上傳圖片只能連真的後端");
  },
  async updateVariant(variantId, body) {
    await wait(400);
    for (const p of products) {
      const v = p.variants.find((x) => x.id === variantId);
      if (!v) continue;
      const priceChanged = body.price_krw !== undefined && body.price_krw !== v.price_krw;
      const { surcharge, ...rest } = body;
      Object.assign(v, rest);
      if (surcharge !== undefined) v.surcharge = mockSurcharge(surcharge, p.shipping_class);
      if (body.stock_status !== undefined) {
        v.stock_checked_at = body.stock_status === "unknown" ? null : now();
      }
      if (priceChanged && body.price_verified === undefined) v.price_verified = false;
      if (body.weight_estimate_id) {
        const est = ESTIMATES.find((e) => e.id === body.weight_estimate_id)!;
        Object.assign<Variant, Partial<Variant>>(v, {
          weight_g: est.weight_g,
          weight_type: "estimated",
          weight_source: `備用重量表：${est.item_type}`,
        });
      }
      return clone(v);
    }
    return fail(404, "找不到這個規格");
  },
  async weightEstimates() {
    await wait(150);
    return clone(ESTIMATES);
  },
  async productRequests() {
    await wait();
    return clone(requests);
  },
  async fulfillProductRequest(id, body) {
    await wait(700);
    const r = findRequest(id);
    if (r.status !== "open") fail(409, "這筆詢價已經處理過了");
    const product =
      "product" in body
        ? createProductFrom(body.product)
        : (products.find((p) => p.id === body.product_id) ?? fail(404, "找不到這個商品"));
    Object.assign(r, { status: "fulfilled", product_id: product.id, product_name: product.name, handled_at: now() });
    if (r.customer_name === ME.name) {
      notify(ME.id, "request_fulfilled", `您詢問的「${r.query_text}」已建檔，可以報價了：${product.name}。`, { product_request_id: r.id });
    }
    return clone(r);
  },
  async rejectProductRequest(id, reason) {
    await wait(500);
    const r = findRequest(id);
    if (r.status !== "open") fail(409, "這筆詢價已經處理過了");
    if (!reason.trim()) fail(422, "婉拒一定要填寫原因");
    Object.assign(r, { status: "rejected", reject_reason: reason.trim(), handled_at: now() });
    if (r.customer_name === ME.name) {
      notify(ME.id, "request_rejected", `很抱歉，「${r.query_text}」目前無法代購：${r.reject_reason}。`, { product_request_id: r.id });
    }
    return clone(r);
  },
  async auditLogs(blocked) {
    await wait();
    return clone(auditLogs.filter((l) => !blocked || !l.passed));
  },

  // 管理者報價與計價設定一開始就接真的後端（計價只在後端算），這裡不做假資料
  chatSession: notMocked,
  adminQuotes: notMocked,
  adminQuote: notMocked,
  updateAdminQuote: notMocked,
  updateAdminQuoteItem: notMocked,
  removeAdminQuoteItem: notMocked,
  setAdminQuoteFinalPrice: notMocked,
  confirmAdminQuote: notMocked,
  cancelAdminQuote: notMocked,
  saveAdminQuoteItemAsProduct: notMocked,
  createQuoteLink: notMocked,
  revokeQuoteLink: notMocked,
  quoteLink: notMocked,
  confirmQuoteLink: notMocked,
  pricingSettings: notMocked,
  updatePricingSettings: notMocked,
  updateShippingRate: notMocked,
  divisorHistory: notMocked,
  dashboardTodo: notMocked,
  dashboardRevenue: notMocked,
  // 物流頁、付款頁的新功能（批次物流、實際重量、補款、付款紀錄）只接真的後端
  batchUpdateLogistics: notMocked,
  surchargePreview: notMocked,
  recordActualWeight: notMocked,
  orderCharges: notMocked,
  confirmCharge: notMocked,
  waiveCharge: notMocked,
  paymentRecords: notMocked,
  // 例外處理（docs/11）也只接真的後端；假資料的訂單不顯示這些按鈕
  exceptionCancel: notMocked,
  previewAdjustment: notMocked,
  proposeAdjustment: notMocked,
  withdrawAdjustment: notMocked,
  acceptAdjustment: notMocked,
  declineAdjustment: notMocked,
  recordRefund: notMocked,
  markUnclaimed: notMocked,
  // 集運批次也只接真的後端
  batches: notMocked,
  createBatch: notMocked,
  addToBatch: notMocked,
  removeFromBatch: notMocked,
  deleteBatch: notMocked,
  shipBatch: notMocked,
  settlementPreview: notMocked,
  settleBatch: notMocked,
  correctSettlement: notMocked,
  parseProductUrl: notMocked,
  parseProductText: notMocked,
};

function notMocked(): Promise<never> {
  return Promise.reject(new Error("這個功能沒有假資料，請連接後端"));
}

function findProof(proofId: number) {
  for (const o of orders) {
    const p = o.proofs.find((x) => x.id === proofId);
    if (p) return { o, p };
  }
  return fail(404, "找不到這筆匯款證明");
}

function toSellerProof(o: MockOrder, p: PaymentProof): SellerPaymentProof {
  return clone({ ...p, customer_name: o.customer_name, deposit_twd: paymentOf(o.price_twd).deposit_twd });
}

// 上傳的截圖在假資料裡只存在瀏覽器；預設顯示一張示意圖（不是真的匯款單）
const proofImages = new Map<number, string>();
const SAMPLE_PROOF_IMAGE =
  "data:image/svg+xml;charset=utf-8," +
  encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" width="360" height="480" viewBox="0 0 360 480"><rect width="360" height="480" fill="#f5f0e7"/><rect x="24" y="24" width="312" height="432" rx="12" fill="#fff" stroke="#ddd3c3"/><text x="180" y="90" font-size="22" text-anchor="middle" fill="#354e57" font-family="sans-serif">轉帳成功（示意圖）</text><text x="180" y="200" font-size="40" text-anchor="middle" fill="#8c2527" font-family="sans-serif">NT$ 310</text><text x="180" y="270" font-size="16" text-anchor="middle" fill="#566a70" font-family="sans-serif">轉出帳號末五碼 12345</text><text x="180" y="300" font-size="16" text-anchor="middle" fill="#566a70" font-family="sans-serif">模擬銀行 000-00000-00000</text><text x="180" y="420" font-size="13" text-anchor="middle" fill="#b9ae9c" font-family="sans-serif">Demo 假資料，非真實匯款</text></svg>`,
  );
