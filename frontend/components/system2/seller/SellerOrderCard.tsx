"use client";

import { Hourglass, MessageSquareWarning, Receipt } from "pulsoicon-react";

import Badge from "@/components/ui/Badge";
import { formatTwd } from "@/lib/format";
import { paymentLabel, paymentTone, statusLabel, statusTone } from "@/lib/labels";
import type { SellerOrder } from "@/lib/system2-domain";
import type { OrderStatus } from "@/lib/system2-types";

// 管理者在一筆訂單上能按的按鈕。全部由後端給的欄位推出來：
// allowed_transitions（能改成哪些狀態）、has_pending_proof、can_record_balance。
export type SellerAction =
  | { kind: "accept" }
  | { kind: "reject" }
  | { kind: "cancel" }
  | { kind: "review_proof" }
  | { kind: "record_balance" }
  | { kind: "advance"; to: OrderStatus };

const SHIPPING: OrderStatus[] = ["ordered", "kr_received", "awaiting_consolidation", "shipped_tw", "arrived"];

export function actionsOf(order: SellerOrder): SellerAction[] {
  const actions: SellerAction[] = [];
  const allowed = order.allowed_transitions;
  if (order.has_pending_proof) actions.push({ kind: "review_proof" });
  if (allowed.includes("accepted")) actions.push({ kind: "accept" });
  for (const to of allowed) if (SHIPPING.includes(to)) actions.push({ kind: "advance", to });
  if (order.can_record_balance) actions.push({ kind: "record_balance" });
  if (allowed.includes("rejected")) actions.push({ kind: "reject" });
  if (allowed.includes("cancelled")) actions.push({ kind: "cancel" });
  return actions;
}

// 只能往下一步的物流狀態（可以多筆一起更新）
export const advanceTarget = (order: SellerOrder): OrderStatus | null =>
  order.allowed_transitions.find((s) => SHIPPING.includes(s)) ?? null;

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
      return order ? `登記尾款 ${formatTwd(order.payment.cod_twd)}` : "登記尾款";
    case "advance":
      return `更新為「${statusLabel(action.to)}」`;
  }
}

const SECONDARY = new Set<SellerAction["kind"]>(["reject", "cancel"]);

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
}: {
  order: SellerOrder;
  selectable: boolean;
  selected: boolean;
  onToggleSelect: () => void;
  onAction: (action: SellerAction) => void;
}) {
  const { quote } = order;
  const isLocked = quote.status === "locked";
  const actions = actionsOf(order);
  const days = waitingDays(order.status_changed_at);
  const finished = order.status === "cancelled" || order.payment_status === "paid";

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
          <Badge tone={paymentTone(order.payment_status)}>{paymentLabel(order.payment_status)}</Badge>
          {order.has_pending_proof && <Badge tone="info">訂金待核對</Badge>}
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

      {actions.length > 0 && (
        <div className="flex flex-wrap justify-end gap-2 border-t border-border pt-3">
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
