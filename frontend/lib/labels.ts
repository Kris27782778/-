// 只用來把狀態代碼翻成中文顯示，不做任何判斷。

const STATUS_LABELS: Record<string, string> = {
  draft: "草稿",
  pending_review: "待審核",
  accepted: "已接單",
  ordered: "已完成訂購",
  kr_received: "韓國端已收貨",
  awaiting_consolidation: "等待集運",
  shipped_tw: "已寄往臺灣",
  arrived: "已到貨",
  rejected: "已退回",
  cancelled: "已取消",
};

const PAYMENT_LABELS: Record<string, string> = {
  unpaid: "未付款",
  deposit_paid: "已付訂金",
  paid: "已付清",
};

export const statusLabel = (s: string) => STATUS_LABELS[s] ?? s;
export const paymentLabel = (s: string) => PAYMENT_LABELS[s] ?? s;

// 狀態徽章的顏色分組，對應 design-system/cherry-pick-ver/MASTER.md〈訂單狀態色〉。
// 同樣只用來決定顯示顏色，狀態本身仍由後端決定。
export type BadgeTone = "info" | "success" | "warning" | "danger" | "neutral";

const STATUS_TONES: Record<string, BadgeTone> = {
  draft: "warning",
  pending_review: "warning",
  accepted: "info",
  ordered: "info",
  kr_received: "info",
  awaiting_consolidation: "info",
  shipped_tw: "info",
  arrived: "success",
  rejected: "danger",
  cancelled: "danger",
};

const PAYMENT_TONES: Record<string, BadgeTone> = {
  unpaid: "warning",
  deposit_paid: "warning",
  paid: "success",
};

export const statusTone = (s: string): BadgeTone => STATUS_TONES[s] ?? "neutral";
export const paymentTone = (s: string): BadgeTone => PAYMENT_TONES[s] ?? "neutral";

// 稽核 AI 的檢查項目，對照後端 backend/app/agents/system2/audit.py。沒有對應的直接顯示代碼。
const AUDIT_CHECK_LABELS: Record<string, string> = {
  amounts_grounded: "金額出處",
  quote_verified: "報價重算",
  no_internal_numbers: "內部數字外洩",
  estimate_not_final: "預估價用語",
  weight_source_honest: "重量照實標示",
  payment_info_grounded: "付款帳號出處",
  order_owner: "訂單擁有者",
  confirm_matches_cart: "確認卡等於購物車",
  no_state_change_claim: "沒有聲稱改了狀態",
  admin_inputs_grounded: "報價數字出處",
  admin_quote_verified: "管理者報價重算",
  no_confirm_claim: "沒有聲稱已確認報價",
  llm_review: "AI 審查",
  llm_review_unavailable: "AI 審查無法執行",
};

export const auditCheckLabel = (name: string) => AUDIT_CHECK_LABELS[name] ?? name;

// 管理者報價的狀態（對照 backend/app/schemas/system2/enums.py 的 AdminQuoteStatus）
const ADMIN_QUOTE_LABELS: Record<string, string> = {
  draft: "草稿",
  estimated: "已試算",
  pending_confirmation: "待顧客確認",
  confirmed: "已確認",
  locked: "已鎖價",
  expired: "已過期",
  cancelled: "已取消",
};

const ADMIN_QUOTE_TONES: Record<string, BadgeTone> = {
  draft: "warning",
  estimated: "info",
  pending_confirmation: "warning",
  confirmed: "success",
  locked: "success",
  expired: "neutral",
  cancelled: "danger",
};

export const adminQuoteLabel = (s: string) => ADMIN_QUOTE_LABELS[s] ?? s;
export const adminQuoteTone = (s: string): BadgeTone => ADMIN_QUOTE_TONES[s] ?? "neutral";

