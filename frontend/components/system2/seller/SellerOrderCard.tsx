"use client";

import { Hourglass, MessageSquareWarning, Receipt } from "pulsoicon-react";
import type { ReactNode } from "react";

import Badge from "@/components/ui/Badge";
import { formatDateTime, formatTwd } from "@/lib/format";
import { logisticsLabel, logisticsTone, paymentTone, statusTone } from "@/lib/labels";
import type { SellerOrder } from "@/lib/system2-domain";
import type { LogisticsStatus } from "@/lib/system2-types";

// 管理者在一筆訂單上能按的按鈕。全部由後端給的欄位推出來：
// allowed_transitions（能改成哪些訂單狀態）、allowed_logistics（物流能往後改成哪些）、
// has_pending_proof、can_record_balance、can_complete。
export type SellerAction =
  | { kind: "accept" }
  | { kind: "reject" }
  | { kind: "cancel" }
  | { kind: "review_proof" }
  | { kind: "record_balance" }
  | { kind: "complete" }
  | { kind: "advance"; to: LogisticsStatus }
  // 例外處理（docs/11 第 3 節）
  | { kind: "shortage_cancel" }
  | { kind: "adjust" }
  | { kind: "withdraw_adjustment" }
  | { kind: "record_refund" }
  | { kind: "mark_unclaimed" };

export function actionsOf(order: SellerOrder): SellerAction[] {
  const actions: SellerAction[] = [];
  const allowed = order.allowed_transitions;
  if (order.has_pending_proof) actions.push({ kind: "review_proof" });
  if (allowed.includes("confirmed")) actions.push({ kind: "accept" });
  const next = advanceTarget(order);
  if (next) actions.push({ kind: "advance", to: next });
  if (order.can_record_balance) actions.push({ kind: "record_balance" });
  if (order.can_complete) actions.push({ kind: "complete" });
  if (allowed.includes("rejected")) actions.push({ kind: "reject" });
  if (allowed.includes("cancelled")) actions.push({ kind: "cancel" });
  if (order.can_record_refund) actions.push({ kind: "record_refund" });
  if (order.can_adjust) actions.push({ kind: "adjust" });
  if (order.adjustments.some((a) => a.status === "proposed") && order.status === "confirmed")
    actions.push({ kind: "withdraw_adjustment" });
  if (order.can_seller_cancel) actions.push({ kind: "shortage_cancel" });
  if (order.can_mark_unclaimed) actions.push({ kind: "mark_unclaimed" });
  return actions;
}

// 物流的下一步（可以多筆一起更新）；要跳過幾步用卡片上的「跳到…」
export const advanceTarget = (order: SellerOrder): LogisticsStatus | null => order.allowed_logistics[0] ?? null;

export function actionLabel(action: SellerAction, order?: SellerOrder) {
  switch (action.kind) {
    case "accept":
      return "確認報價並接單";
    case "reject":
      return "退回";
    case "cancel":
      return "取消訂單";
    case "review_proof":
      return "核對匯款證明";
    case "record_balance":
      return order ? `登記尾款入帳 ${formatTwd(order.payment.cod_twd)}` : "登記尾款入帳";
    case "complete":
      return "標記完成";
    case "advance":
      return `更新為「${logisticsLabel(action.to)}」`;
    case "shortage_cancel":
      return "缺貨／管理者取消";
    case "adjust":
      return "部分缺貨";
    case "withdraw_adjustment":
      return "撤回部分缺貨修改";
    case "record_refund":
      return order ? `已退款 ${formatTwd(order.refund_due_twd)}` : "已退款";
    case "mark_unclaimed":
      return "未取貨退回";
  }
}

const SECONDARY = new Set<SellerAction["kind"]>([
  "reject",
  "cancel",
  "shortage_cancel",
  "adjust",
  "withdraw_adjustment",
  "mark_unclaimed",
]);

// 後端給的毛利率是 "0.1500" 這種字串，這裡只轉成百分比顯示
export const formatMargin = (margin: string) => `${(Number(margin) * 100).toFixed(1)}%`;

// 進入目前狀態幾天了，只用來提醒管理者
export const waitingDays = (iso: string) =>
  Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 86_400_000));

export default function SellerOrderCard({
  order,
  selectable,
  selected,
  onToggleSelect,
  onAction,
  actionKinds,
  children,
}: {
  order: SellerOrder;
  selectable: boolean;
  selected: boolean;
  onToggleSelect: () => void;
  onAction: (action: SellerAction) => void;
  // 付款頁、物流頁只顯示和那頁有關的按鈕；不給就全部顯示
  actionKinds?: SellerAction["kind"][];
  // 放在按鈕上面的額外內容（物流頁的實際重量、付款頁的取貨付款明細）
  children?: ReactNode;
}) {
  const { quote } = order;
  const isLocked = quote.status === "locked";
  const actions = actionsOf(order).filter((a) => !actionKinds || actionKinds.includes(a.kind));
  const days = waitingDays(order.status_changed_at);
  const finished = order.status === "cancelled" || order.status === "completed";
  const pendingAdjustment = order.adjustments.find((a) => a.status === "proposed");
  // 可以一次跳過幾步：下一步以外的選項放在下拉選單
  const jumps = !actionKinds || actionKinds.includes("advance") ? order.allowed_logistics.slice(1) : [];
  const showLogistics =
    order.status === "confirmed" ||
    order.status === "processing" ||
    order.status === "completed" ||
    order.logistics_status === "returned_unclaimed";

  return (
    <article
      aria-label={`訂單 ${order.id}，${order.customer_name}`}
      className={`flex flex-col gap-3 rounded-lg border bg-card p-4 shadow-sm transition-colors duration-200 ${
        selected ? "border-secondary bg-secondary-soft/40" : "border-border"
      }`}
    >
      <header className="flex flex-wrap items-center gap-x-3 gap-y-2">
        {selectable && (
          <input
            type="checkbox"
            checked={selected}
            onChange={onToggleSelect}
            aria-label={`選取訂單 ${order.id}`}
            className="size-5 cursor-pointer accent-primary"
          />
        )}
        <span className="text-sm text-muted-foreground tabular-nums">#{order.id}</span>
        <span className="font-medium">{order.customer_name}</span>
        <span className="flex flex-wrap gap-1.5">
          <Badge tone={statusTone(order.status)} withIcon>
            {order.status_label}
          </Badge>
          <Badge tone={paymentTone(order.payment_status)}>{order.payment_label}</Badge>
          {showLogistics && <Badge tone={logisticsTone(order.logistics_status)}>{order.logistics_label}</Badge>}
          {order.source !== "website" && <Badge tone="neutral">{order.source === "line" ? "LINE" : "其他管道"}</Badge>}
        </span>
        {!finished && days > 0 && (
          <span
            className={`ml-auto inline-flex items-center gap-1 text-xs tabular-nums ${
              days >= 3 ? "font-bold text-danger" : "text-muted-foreground"
            }`}
          >
            <Hourglass size={14} strokeWidth={1.75} aria-hidden />
            已等待 {days} 天
          </span>
        )}
      </header>

      <ul className="flex flex-col gap-0.5 text-sm">
        {quote.items.map((item) => (
          <li key={item.variant_id}>
            <span className="mr-1 text-secondary-text">{item.brand}</span>
            {item.product_name}
            <span className="text-muted-foreground">
              {" "}
              · {item.spec} × {item.qty}
            </span>
            {item.weight_type === "estimated" && (
              <span className="ml-1.5 text-xs text-warning">重量估算</span>
            )}
          </li>
        ))}
      </ul>

      {/* 成本與毛利只有管理者看得到（SellerQuoteCard 只會送給管理者） */}
      <dl className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
        <div className="flex gap-1.5">
          <dt className="text-muted-foreground">{isLocked ? "成交價" : "預估售價"}</dt>
          <dd className="font-bold tabular-nums">{formatTwd(order.payment.price_twd)}</dd>
        </div>
        <div className="flex gap-1.5">
          <dt className="text-muted-foreground">成本</dt>
          <dd className="tabular-nums">{formatTwd(quote.cost_twd)}</dd>
        </div>
        <div className="flex gap-1.5">
          <dt className="text-muted-foreground">毛利</dt>
          <dd className="tabular-nums">
            {formatMargin(quote.actual_margin)}
            <span className="text-muted-foreground">（目標 {formatMargin(quote.target_margin)}）</span>
          </dd>
        </div>
        <div className="flex gap-1.5">
          <dt className="text-muted-foreground">訂金</dt>
          <dd className="tabular-nums">{formatTwd(order.payment.deposit_twd)}</dd>
        </div>
      </dl>

      {order.customer_confirmed_at && (
        <p className="text-xs text-muted-foreground">
          顧客用確認連結確認：{order.customer_name}・{formatDateTime(order.customer_confirmed_at)}
          {order.note && <>・備註：{order.note}</>}
        </p>
      )}

      {order.reject_reason && (
        <p className="flex items-start gap-2 rounded-md bg-muted px-3 py-2 text-sm">
          <MessageSquareWarning size={16} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0 text-muted-foreground" />
          <span>
            <span className="text-muted-foreground">退回原因：</span>
            {order.reject_reason}
          </span>
        </p>
      )}

      {order.latest_proof?.status === "rejected" && !order.has_pending_proof && order.payment_status === "unpaid" && (
        <p className="flex items-start gap-2 rounded-md bg-muted px-3 py-2 text-sm">
          <Receipt size={16} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0 text-muted-foreground" />
          <span>
            <span className="text-muted-foreground">上次匯款證明已退回：</span>
            {order.latest_proof.reject_reason}（等顧客重新上傳）
          </span>
        </p>
      )}

      {pendingAdjustment && (
        <p className="flex items-start gap-2 rounded-md bg-warning-soft px-3 py-2 text-sm text-warning">
          <Hourglass size={16} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0" />
          <span>
            部分缺貨等顧客決定：
            {pendingAdjustment.removals.map((r) => `${r.name} × ${r.qty}`).join("、")}，新金額{" "}
            {formatTwd(pendingAdjustment.after.price_twd)}。決定之前不能改成已採購。
          </span>
        </p>
      )}

      {order.refund_due_twd > 0 && (
        <p className="flex items-start gap-2 rounded-md bg-muted px-3 py-2 text-sm">
          <Receipt size={16} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0 text-muted-foreground" />
          <span>
            待退款 <span className="font-bold tabular-nums">{formatTwd(order.refund_due_twd)}</span>
            ，退完款請在付款頁按「已退款」。
          </span>
        </p>
      )}

      {children}

      {actions.length > 0 && (
        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-border pt-3">
          {jumps.length > 0 && (
            <label className="mr-auto flex items-center gap-2 text-sm text-muted-foreground">
              跳到
              <select
                value=""
                onChange={(e) => {
                  if (e.target.value) onAction({ kind: "advance", to: e.target.value as LogisticsStatus });
                }}
                aria-label={`訂單 ${order.id} 的物流一次更新到`}
                className="min-h-11 cursor-pointer rounded-md border border-border-strong bg-card px-2 text-sm text-foreground"
              >
                <option value="">選擇物流狀態…</option>
                {jumps.map((s) => (
                  <option key={s} value={s}>
                    {logisticsLabel(s)}
                  </option>
                ))}
              </select>
            </label>
          )}
          {actions.map((action) => (
            <button
              key={action.kind + ("to" in action ? action.to : "")}
              type="button"
              onClick={() => onAction(action)}
              className={`press min-h-11 cursor-pointer rounded-md px-4 text-sm font-medium whitespace-nowrap ${
                SECONDARY.has(action.kind)
                  ? "border border-border-strong bg-card text-foreground hover:bg-muted"
                  : "bg-primary text-on-primary hover:bg-primary-hover"
              }`}
            >
              {actionLabel(action, order)}
            </button>
          ))}
        </div>
      )}
    </article>
  );
}
