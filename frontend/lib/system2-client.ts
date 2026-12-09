// System 2 畫面取得資料的唯一入口。畫面只呼叫這裡的 client，不直接 fetch。
//
// 開發方式：先用假資料把畫面做完，再一支一支換成真的 API。
//   - realClient：照後端 REST API 寫好的真實呼叫（還沒接上的不保證正確，接的時候要測）。
//   - mockClient：假資料（lib/mock/system2-mock-backend.ts），只為了讓畫面能操作。
//   - client：畫面實際用的版本。預設全部用假資料；接好一支，就在 WIRED 加上它的名稱。
//
// 前端只負責顯示：金額、狀態流程、權限都以後端回傳為準（專案憲法第四條）。

import type {
  AdminFinalPrice,
  AdminQuote,
  AdminQuoteItemUpdate,
  AdminQuoteSummary,
  AdminQuoteUpdate,
  QuoteLinkCreate,
  QuoteLinkCreated,
  QuoteLinkView,
  AuditLog,
  Cart,
  ChatSession,
  CustomerOrder,
  FxDivisor,
  FxDivisorConfirm,
  FxDivisorStatus,
  Notification,
  NotificationList,
  Rules,
  OrderReview,
  PaymentInfo,
  PaymentProof,
  PricingSettings,
  PricingSettingsUpdate,
  Product,
  ProductCreate,
  ProductRequest,
  ProductRequestCreate,
  ProductRequestFulfill,
  ProductUpdate,
  ReviewPreview,
  SellerOrder,
  SellerPaymentProof,
  SellerProductRequest,
  ShippingClass,
  Storefront,
  Variant,
  VariantUpdate,
  WeightEstimate,
  DashboardRevenue,
  ParsedPageText,
  ParsedProductUrl,
  DashboardTodo,
  ChargeStatus,
  PaymentKind,
  PaymentRecord,
  SellerCharge,
  SurchargePreview,
  AdjustmentRequest,
  OrderAdjustment,
  SellerCancelRequest,
  ShippingBatch,
  BatchSettlementPreview,
} from "@/lib/system2-domain";
import { API_BASE, ApiError, post, request } from "@/lib/system2-api";
import type {
  AdminQuoteStatus,
  OrderConfirmCard,
  LogisticsStatus,
  StreamEvent,
} from "@/lib/system2-types";
import { mockClient } from "@/lib/mock/system2-mock-backend";

export type ProofUpload = { file: File; amount_twd: number; account_last5: string };

export type System2Client = {
  // ── 顧客 ──
  streamChat: (
    message: string,
    sessionId: string | null,
    signal?: AbortSignal,
    // 管理者在 AI 報價頁右邊開著的報價（後端轉成摘要給 AI；顧客送了也不採用）
    focusQuoteId?: number | null,
  ) => AsyncGenerator<StreamEvent>;
  chatSession: (sessionId: string) => Promise<ChatSession>;
  createProductRequest: (body: ProductRequestCreate) => Promise<ProductRequest>;
  myProductRequests: () => Promise<ProductRequest[]>;
  myOrders: () => Promise<CustomerOrder[]>;
  confirmOrder: (orderId: number) => Promise<CustomerOrder>;
  reconfirmOrder: (orderId: number) => Promise<CustomerOrder>;
  cancelOrder: (orderId: number, reason?: string) => Promise<CustomerOrder>;
  paymentInfo: () => Promise<PaymentInfo>;
  uploadPaymentProof: (orderId: number, body: ProofUpload) => Promise<PaymentProof>;
  proofImageUrl: (proofId: number) => string;
  myNotifications: () => Promise<NotificationList>;
  markNotificationRead: (id: number) => Promise<Notification>;
  rules: () => Promise<Rules>;
  storefront: () => Promise<Storefront>;
  cart: () => Promise<Cart>;
  addToCart: (variantId: number, qty: number) => Promise<Cart>;
  replaceCart: (items: { variant_id: number; qty: number }[]) => Promise<Cart>;
  checkout: () => Promise<OrderConfirmCard>;

  // ── 管理者 ──
  sellerOrders: () => Promise<SellerOrder[]>;
  reviewPreview: (orderId: number, marginOverride: string | null) => Promise<ReviewPreview>;
  reviewOrder: (orderId: number, body: OrderReview) => Promise<SellerOrder>;
  // 物流只能往後；處理中由物流帶動，完成要已取貨＋已付清（後端判斷）
  updateLogistics: (
    orderId: number,
    to: LogisticsStatus,
    note?: string,
    // 改成已採購時可以填實際韓幣單價（docs/11 第 7 節第 7 項）
    purchasePrices?: { item_id: number; unit_price_krw: number }[],
  ) => Promise<SellerOrder>;
  // 批次更新物流：任何一筆不能改就整批不改（409 的訊息列出每筆原因）
  batchUpdateLogistics: (
    orderIds: number[],
    to: LogisticsStatus,
    note?: string,
  ) => Promise<SellerOrder[]>;
  completeOrder: (orderId: number, note?: string) => Promise<SellerOrder>;
  // 實際重量與超重補款（docs/10）：金額都由後端計算，前端只顯示
  surchargePreview: (
    orderId: number,
    itemId: number,
    actualWeightG: number,
  ) => Promise<SurchargePreview>;
  recordActualWeight: (
    orderId: number,
    itemId: number,
    body: { actual_weight_g: number; update_variant: boolean },
  ) => Promise<SellerOrder>;
  orderCharges: (status?: ChargeStatus) => Promise<SellerCharge[]>;
  confirmCharge: (chargeId: number) => Promise<SellerCharge>;
  waiveCharge: (chargeId: number, reason: string) => Promise<SellerCharge>;
  paymentRecords: (kind?: PaymentKind, month?: string) => Promise<PaymentRecord[]>;
  sellerCancelOrder: (orderId: number, reason: string) => Promise<SellerOrder>;
  recordBalance: (orderId: number, note?: string) => Promise<SellerOrder>;
  // 例外處理（docs/11 第 3 節）：金額都由後端算，請求裡沒有金額
  exceptionCancel: (orderId: number, body: SellerCancelRequest) => Promise<SellerOrder>;
  previewAdjustment: (orderId: number, body: AdjustmentRequest) => Promise<OrderAdjustment>;
  proposeAdjustment: (orderId: number, body: AdjustmentRequest) => Promise<SellerOrder>;
  withdrawAdjustment: (orderId: number, adjustmentId: number) => Promise<SellerOrder>;
  acceptAdjustment: (orderId: number, adjustmentId: number) => Promise<CustomerOrder>;
  declineAdjustment: (orderId: number, adjustmentId: number) => Promise<CustomerOrder>;
  recordRefund: (orderId: number, accountLast5: string, note?: string) => Promise<PaymentRecord>;
  markUnclaimed: (orderId: number, note: string) => Promise<SellerOrder>;
  // 集運批次（docs/11 第 4 節）
  batches: () => Promise<ShippingBatch[]>;
  createBatch: (orderIds: number[], note?: string) => Promise<ShippingBatch>;
  addToBatch: (batchId: number, orderIds: number[]) => Promise<ShippingBatch>;
  removeFromBatch: (batchId: number, orderId: number) => Promise<ShippingBatch>;
  deleteBatch: (batchId: number) => Promise<void>;
  shipBatch: (batchId: number, note?: string) => Promise<ShippingBatch>;
  settlementPreview: (
    batchId: number,
    billedKg?: number,
    actualCostKrw?: number,
  ) => Promise<BatchSettlementPreview>;
  settleBatch: (
    batchId: number,
    body: { billed_kg: number; actual_cost_krw: number; accept_difference: boolean; reason: string },
  ) => Promise<ShippingBatch>;
  correctSettlement: (
    batchId: number,
    body: { billed_kg: number; actual_cost_krw: number; reason: string },
  ) => Promise<ShippingBatch>;
  paymentProofs: () => Promise<SellerPaymentProof[]>;
  approveProof: (proofId: number, note?: string) => Promise<SellerPaymentProof>;
  rejectProof: (proofId: number, reason: string) => Promise<SellerPaymentProof>;
  divisorStatus: () => Promise<FxDivisorStatus>;
  confirmDivisor: (body: FxDivisorConfirm) => Promise<FxDivisor>;
  products: (q?: string) => Promise<Product[]>;
  createProduct: (body: ProductCreate) => Promise<Product>;
  parseProductUrl: (url: string) => Promise<ParsedProductUrl>;
  parseProductText: (text: string) => Promise<ParsedPageText>;
  updateProduct: (productId: number, body: ProductUpdate) => Promise<Product>;
  uploadProductImage: (productId: number, file: File) => Promise<Product>;
  deleteProductImage: (productId: number) => Promise<Product>;
  updateVariant: (variantId: number, body: VariantUpdate) => Promise<Variant>;
  weightEstimates: () => Promise<WeightEstimate[]>;
  productRequests: () => Promise<SellerProductRequest[]>;
  fulfillProductRequest: (
    requestId: number,
    body: ProductRequestFulfill,
  ) => Promise<SellerProductRequest>;
  rejectProductRequest: (requestId: number, reason: string) => Promise<SellerProductRequest>;
  auditLogs: (blocked?: boolean) => Promise<AuditLog[]>;

  // ── 管理者報價（AI 報價助手）與計價設定 ──
  adminQuotes: (status?: AdminQuoteStatus) => Promise<AdminQuoteSummary[]>;
  adminQuote: (quoteId: number) => Promise<AdminQuote>;
  updateAdminQuote: (quoteId: number, body: AdminQuoteUpdate) => Promise<AdminQuote>;
  updateAdminQuoteItem: (
    quoteId: number,
    itemId: number,
    body: AdminQuoteItemUpdate,
  ) => Promise<AdminQuote>;
  removeAdminQuoteItem: (quoteId: number, itemId: number) => Promise<AdminQuote>;
  setAdminQuoteFinalPrice: (
    quoteId: number,
    itemId: number,
    body: AdminFinalPrice,
  ) => Promise<AdminQuote>;
  confirmAdminQuote: (quoteId: number) => Promise<AdminQuote>;
  cancelAdminQuote: (quoteId: number) => Promise<AdminQuote>;
  saveAdminQuoteItemAsProduct: (
    quoteId: number,
    itemId: number,
    listed: boolean,
  ) => Promise<AdminQuote>;
  // 代客建單：產生／撤回顧客確認連結（管理者），打開／確認連結（登入者）
  createQuoteLink: (quoteId: number, body: QuoteLinkCreate) => Promise<QuoteLinkCreated>;
  revokeQuoteLink: (quoteId: number) => Promise<AdminQuote>;
  quoteLink: (token: string) => Promise<QuoteLinkView>;
  confirmQuoteLink: (token: string) => Promise<{ order_id: number }>;
  pricingSettings: () => Promise<PricingSettings>;
  updatePricingSettings: (body: PricingSettingsUpdate) => Promise<PricingSettings>;
  updateShippingRate: (shippingClass: ShippingClass, krwPerKg: number) => Promise<PricingSettings>;
  divisorHistory: () => Promise<FxDivisor[]>;
  dashboardTodo: () => Promise<DashboardTodo>;
  dashboardRevenue: (month?: string) => Promise<DashboardRevenue>;
};

const patch = <T>(path: string, body: unknown) =>
  request<T>(path, { method: "PATCH", body: JSON.stringify(body) });

// SSE：後端每個事件是「event: 名稱\ndata: JSON\n\n」（backend/app/schemas/system2/cards.py 的 to_sse）
async function* streamChat(
  message: string,
  sessionId: string | null,
  signal?: AbortSignal,
  focusQuoteId?: number | null,
): AsyncGenerator<StreamEvent> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/api/chat/stream`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify({
        message,
        ...(sessionId ? { session_id: sessionId } : {}),
        ...(focusQuoteId ? { focus_quote_id: focusQuoteId } : {}),
      }),
      signal,
    });
  } catch (e) {
    if (signal?.aborted) throw e;
    throw new ApiError(0, "network_error", `連不到後端（${API_BASE}），請確認 FastAPI 有啟動。`);
  }
  if (!res.ok || !res.body) {
    const body = await res.json().catch(() => null);
    const text = typeof body?.message === "string" ? body.message : `後端回傳錯誤（${res.status}）`;
    throw new ApiError(res.status, body?.code ?? "http_error", text);
  }

  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value.replace(/\r\n/g, "\n");
    let end: number;
    while ((end = buffer.indexOf("\n\n")) !== -1) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      let event = "";
      const data: string[] = [];
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
      }
      if (event && data.length > 0) {
        yield { event, data: JSON.parse(data.join("\n")) } as StreamEvent;
      }
    }
  }
}

export const realClient: System2Client = {
  streamChat,
  chatSession: (id) => request(`/api/chat/sessions/${encodeURIComponent(id)}`),
  createProductRequest: (body) => post("/api/product-requests", body),
  myProductRequests: () => request("/api/product-requests/me"),
  myOrders: () => request("/api/orders/me"),
  confirmOrder: (id) => post(`/api/orders/${id}/confirm`),
  reconfirmOrder: (id) => post(`/api/orders/${id}/reconfirm`),
  cancelOrder: (id, reason = "") => post(`/api/orders/${id}/cancel`, { reason }),
  paymentInfo: () => request("/api/payment-info"),
  uploadPaymentProof: (orderId, { file, amount_twd, account_last5 }) => {
    const form = new FormData();
    form.append("file", file);
    form.append("amount_twd", String(amount_twd));
    form.append("account_last5", account_last5);
    return request(`/api/orders/${orderId}/payment-proofs`, { method: "POST", body: form });
  },
  proofImageUrl: (proofId) => `${API_BASE}/api/payment-proofs/${proofId}/image`,
  myNotifications: () => request("/api/notifications/me"),
  markNotificationRead: (id) => post(`/api/notifications/${id}/read`),
  rules: () => request("/api/rules"),
  storefront: () => request("/api/storefront"),
  cart: () => request("/api/cart"),
  addToCart: (variantId, qty) => post("/api/cart/items", { variant_id: variantId, qty }),
  replaceCart: (items) => request("/api/cart", { method: "PUT", body: JSON.stringify({ items }) }),
  checkout: () => post("/api/cart/checkout"),

  sellerOrders: () => request("/api/orders"),
  reviewPreview: (id, margin) =>
    request(
      `/api/orders/${id}/review-preview${margin ? `?margin_override=${encodeURIComponent(margin)}` : ""}`,
    ),
  reviewOrder: (id, body) => post(`/api/orders/${id}/review`, body),
  updateLogistics: (id, to, note = "", purchasePrices = []) =>
    patch(`/api/orders/${id}/logistics`, { to_status: to, note, purchase_prices: purchasePrices }),
  batchUpdateLogistics: (ids, to, note = "") =>
    post("/api/orders/logistics:batch", { order_ids: ids, to_status: to, note }),
  completeOrder: (id, note = "") => post(`/api/orders/${id}/complete`, { note }),
  surchargePreview: (id, itemId, grams) =>
    request(`/api/orders/${id}/items/${itemId}/surcharge-preview?actual_weight_g=${grams}`),
  recordActualWeight: (id, itemId, body) =>
    request(`/api/orders/${id}/items/${itemId}/actual-weight`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  orderCharges: (status) => request(`/api/order-charges${status ? `?status=${status}` : ""}`),
  confirmCharge: (id) => post(`/api/order-charges/${id}/confirm`),
  waiveCharge: (id, reason) => post(`/api/order-charges/${id}/waive`, { reason }),
  paymentRecords: (kind, month) => {
    const params = new URLSearchParams();
    if (kind) params.set("kind", kind);
    if (month) params.set("month", month);
    const query = params.toString();
    return request(`/api/payment-records${query ? `?${query}` : ""}`);
  },
  sellerCancelOrder: (id, reason) => post(`/api/orders/${id}/cancel`, { reason }),
  recordBalance: (id, note = "") => post(`/api/orders/${id}/payments`, { note }),
  exceptionCancel: (id, body) => post(`/api/orders/${id}/seller-cancel`, body),
  previewAdjustment: (id, body) => post(`/api/orders/${id}/adjustments:preview`, body),
  proposeAdjustment: (id, body) => post(`/api/orders/${id}/adjustments`, body),
  withdrawAdjustment: (id, aid) => post(`/api/orders/${id}/adjustments/${aid}/withdraw`),
  acceptAdjustment: (id, aid) => post(`/api/orders/${id}/adjustments/${aid}/accept`),
  declineAdjustment: (id, aid) => post(`/api/orders/${id}/adjustments/${aid}/decline`),
  recordRefund: (id, accountLast5, note = "") =>
    post(`/api/orders/${id}/refund`, { account_last5: accountLast5, note }),
  markUnclaimed: (id, note) => post(`/api/orders/${id}/unclaimed`, { note }),
  batches: () => request("/api/batches"),
  createBatch: (orderIds, note = "") => post("/api/batches", { order_ids: orderIds, note }),
  addToBatch: (id, orderIds) => post(`/api/batches/${id}/orders`, { order_ids: orderIds }),
  removeFromBatch: (id, orderId) => request(`/api/batches/${id}/orders/${orderId}`, { method: "DELETE" }),
  deleteBatch: (id) => request(`/api/batches/${id}`, { method: "DELETE" }),
  shipBatch: (id, note = "") => post(`/api/batches/${id}/ship`, { note }),
  settlementPreview: (id, billedKg, actualCostKrw) => {
    const params = new URLSearchParams();
    if (billedKg !== undefined) params.set("billed_kg", String(billedKg));
    if (actualCostKrw !== undefined) params.set("actual_cost_krw", String(actualCostKrw));
    const query = params.toString();
    return request(`/api/batches/${id}/settlement-preview${query ? `?${query}` : ""}`);
  },
  settleBatch: (id, body) => post(`/api/batches/${id}/settle`, body),
  correctSettlement: (id, body) => post(`/api/batches/${id}/correct`, body),
  paymentProofs: () => request("/api/payment-proofs"),
  approveProof: (id, note = "") => post(`/api/payment-proofs/${id}/approve`, { note }),
  rejectProof: (id, reason) => post(`/api/payment-proofs/${id}/reject`, { reason }),
  divisorStatus: () => request("/api/fx/divisor"),
  confirmDivisor: (body) => post("/api/fx/divisor", body),
  products: (q) => request(`/api/products${q ? `?q=${encodeURIComponent(q)}` : ""}`),
  createProduct: (body) => post("/api/products", body),
  parseProductUrl: (url) => post("/api/products/parse-url", { url }),
  parseProductText: (text) => post("/api/products/parse-text", { text }),
  updateProduct: (id, body) => patch(`/api/products/${id}`, body),
  uploadProductImage: (id, file) => {
    const form = new FormData();
    form.append("file", file);
    return request(`/api/products/${id}/image`, { method: "POST", body: form });
  },
  deleteProductImage: (id) => request(`/api/products/${id}/image`, { method: "DELETE" }),
  updateVariant: (id, body) => patch(`/api/products/variants/${id}`, body),
  weightEstimates: () => request("/api/weight-estimates"),
  productRequests: () => request("/api/product-requests"),
  fulfillProductRequest: (id, body) => post(`/api/product-requests/${id}/fulfill`, body),
  rejectProductRequest: (id, reason) => post(`/api/product-requests/${id}/reject`, { reason }),
  // 只有管理者能看；blocked=true 只列出沒通過的檢查（在後端篩，才不會被筆數上限截掉）
  auditLogs: (blocked) => request(`/api/audit-logs${blocked ? "?blocked=true" : ""}`),

  adminQuotes: (status) => request(`/api/admin-quotes${status ? `?status=${status}` : ""}`),
  adminQuote: (id) => request(`/api/admin-quotes/${id}`),
  updateAdminQuote: (id, body) => patch(`/api/admin-quotes/${id}`, body),
  updateAdminQuoteItem: (id, itemId, body) => patch(`/api/admin-quotes/${id}/items/${itemId}`, body),
  removeAdminQuoteItem: (id, itemId) =>
    request(`/api/admin-quotes/${id}/items/${itemId}`, { method: "DELETE" }),
  setAdminQuoteFinalPrice: (id, itemId, body) =>
    request(`/api/admin-quotes/${id}/items/${itemId}/final-price`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  confirmAdminQuote: (id) => post(`/api/admin-quotes/${id}/confirm`),
  cancelAdminQuote: (id) => post(`/api/admin-quotes/${id}/cancel`),
  createQuoteLink: (id, body) => post(`/api/admin-quotes/${id}/link`, body),
  revokeQuoteLink: (id) => request(`/api/admin-quotes/${id}/link`, { method: "DELETE" }),
  quoteLink: (token) => request(`/api/quote-links/${encodeURIComponent(token)}`),
  confirmQuoteLink: (token) => post(`/api/quote-links/${encodeURIComponent(token)}/confirm`),
  saveAdminQuoteItemAsProduct: (id, itemId, listed) =>
    post(`/api/admin-quotes/${id}/items/${itemId}/save-product`, { listed }),
  pricingSettings: () => request("/api/settings/pricing"),
  updatePricingSettings: (body) => patch("/api/settings/pricing", body),
  updateShippingRate: (shippingClass, krwPerKg) =>
    request(`/api/settings/shipping-rates/${shippingClass}`, {
      method: "PUT",
      body: JSON.stringify({ krw_per_kg: krwPerKg }),
    }),
  divisorHistory: () => request("/api/fx/divisor/history"),
  dashboardTodo: () => request("/api/dashboard/todo"),
  dashboardRevenue: (month) =>
    request(
      month
        ? `/api/dashboard/revenue?month=${encodeURIComponent(month)}`
        : "/api/dashboard/revenue",
    ),
};

// ★ 已接上真的後端的 API。還沒接的（不在清單裡的）繼續用假資料。
const WIRED: (keyof System2Client)[] = [
  "streamChat",
  "auditLogs",
  "chatSession",
  "createProductRequest",
  "myProductRequests",
  "myOrders",
  "confirmOrder",
  "reconfirmOrder",
  "cancelOrder",
  "paymentInfo",
  "uploadPaymentProof",
  "proofImageUrl",
  "myNotifications",
  "markNotificationRead",
  "rules",
  "storefront",
  "cart",
  "addToCart",
  "replaceCart",
  "checkout",
  "sellerOrders",
  "reviewPreview",
  "reviewOrder",
  "updateLogistics",
  "batchUpdateLogistics",
  "completeOrder",
  "surchargePreview",
  "recordActualWeight",
  "orderCharges",
  "confirmCharge",
  "waiveCharge",
  "paymentRecords",
  "sellerCancelOrder",
  "recordBalance",
  "exceptionCancel",
  "previewAdjustment",
  "proposeAdjustment",
  "withdrawAdjustment",
  "acceptAdjustment",
  "declineAdjustment",
  "recordRefund",
  "markUnclaimed",
  "batches",
  "createBatch",
  "addToBatch",
  "removeFromBatch",
  "deleteBatch",
  "shipBatch",
  "settlementPreview",
  "settleBatch",
  "correctSettlement",
  "paymentProofs",
  "approveProof",
  "rejectProof",
  "divisorStatus",
  "confirmDivisor",
  "products",
  "createProduct",
  "parseProductUrl",
  "parseProductText",
  "updateProduct",
  "uploadProductImage",
  "deleteProductImage",
  "updateVariant",
  "weightEstimates",
  "productRequests",
  "fulfillProductRequest",
  "rejectProductRequest",
  "adminQuotes",
  "adminQuote",
  "updateAdminQuote",
  "updateAdminQuoteItem",
  "removeAdminQuoteItem",
  "setAdminQuoteFinalPrice",
  "confirmAdminQuote",
  "cancelAdminQuote",
  "saveAdminQuoteItemAsProduct",
  "createQuoteLink",
  "revokeQuoteLink",
  "quoteLink",
  "confirmQuoteLink",
  "pricingSettings",
  "updatePricingSettings",
  "updateShippingRate",
  "divisorHistory",
  "dashboardTodo",
  "dashboardRevenue",
];

export const client: System2Client = { ...mockClient };
for (const key of WIRED) {
  (client as Record<string, unknown>)[key] = realClient[key];
}

// 畫面用來顯示「這頁還在用假資料」的提示
export const isMocked = (...keys: (keyof System2Client)[]) =>
  keys.some((key) => !WIRED.includes(key));

// 商品圖片：後端上傳的圖片是「/api/...」相對路徑，要接上後端網址；官網圖片網址原樣使用
export const imageUrl = (src: string | null): string | null =>
  src && src.startsWith("/") ? `${API_BASE}${src}` : src;
