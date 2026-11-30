"use client";

import { Hourglass, MessageSquareWarning } from "pulsoicon-react";

import Badge from "@/components/ui/Badge";
import { formatTwd } from "@/lib/format";
import { paymentLabel, paymentTone, statusLabel, statusTone } from "@/lib/labels";
import type { SellerAction, SellerOrderRow } from "@/lib/system2-seller-types";

export function actionLabel(action: SellerAction) {
  switch (action.kind) {
    case "accept":
      return "確認報價並接單";
    case "reject":
      return "退回";
    case "register_deposit":
      return `登記訂金 ${formatTwd(action.amount_twd)}`;
    case "register_balance":
      return `登記尾款 ${formatTwd(action.amount_twd)}`;
    case "advance":
      return `更新為「${statusLabel(action.to)}」`;
  }
}

// 後端給的毛利率是 "0.1500" 這種字串，這裡只轉成百分比顯示
export const formatMargin = (margin: string) => `${(Number(margin) * 100).toFixed(1)}%`;

// 後台的一筆訂單。按鈕完全依後端給的 available_actions 產生，前端不判斷流程。
export default function SellerOrderCard({
  order,
  selectable,
  selected,
  onToggleSelect,
  onAction,
}: {
  order: SellerOrderRow;
  selectable: boolean;
  selected: boolean;
  onToggleSelect: () => void;
  onAction: (action: SellerAction) => void;
}) {
  const { quote } = order;
  const isLocked = quote.status === "locked";
  const checkboxId = `select-order-${order.id}`;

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
            id={checkboxId}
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
            {statusLabel(order.status)}
          </Badge>
          <Badge tone={paymentTone(order.payment_status)}>
            {paymentLabel(order.payment_status)}
          </Badge>
        </span>
        {order.waiting_days > 0 && (
          <span
            className={`ml-auto inline-flex items-center gap-1 text-xs tabular-nums ${
              order.overdue ? "font-bold text-danger" : "text-muted-foreground"
            }`}
          >
            <Hourglass size={14} strokeWidth={1.75} aria-hidden />
            已等待 {order.waiting_days} 天{order.overdue && "，請盡快處理"}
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
          </li>
        ))}
      </ul>

      {/* 成本與毛利只有管理者看得到（SellerQuoteCard 只會送給管理者） */}
      <dl className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
        <div className="flex gap-1.5">
          <dt className="text-muted-foreground">{isLocked ? "成交價" : "預估售價"}</dt>
          <dd className="font-bold tabular-nums">{formatTwd(quote.payment.price_twd)}</dd>
        </div>
        <div className="flex gap-1.5">
          <dt className="text-muted-foreground">成本</dt>
          <dd className="tabular-nums">{formatTwd(quote.cost_twd)}</dd>
        </div>
        <div className="flex gap-1.5">
          <dt className="text-muted-foreground">毛利</dt>
          <dd className="tabular-nums">{formatMargin(quote.actual_margin)}</dd>
        </div>
      </dl>

      {order.reject_reason && (
        <p className="flex items-start gap-2 rounded-md bg-muted px-3 py-2 text-sm">
          <MessageSquareWarning
            size={16}
            strokeWidth={1.75}
            aria-hidden
            className="mt-0.5 shrink-0 text-muted-foreground"
          />
          <span>
            <span className="text-muted-foreground">退回原因：</span>
            {order.reject_reason}
          </span>
        </p>
      )}

      {order.available_actions.length > 0 && (
        <div className="flex flex-wrap justify-end gap-2 border-t border-border pt-3">
          {order.available_actions.map((action) => {
            const secondary = action.kind === "reject";
            return (
              <button
                key={action.kind + ("to" in action ? action.to : "")}
                type="button"
                onClick={() => onAction(action)}
                className={`press min-h-11 cursor-pointer rounded-md px-4 text-sm font-medium whitespace-nowrap ${
                  secondary
                    ? "border border-border-strong bg-card text-foreground hover:bg-muted"
                    : "bg-primary text-on-primary hover:bg-primary-hover"
                }`}
              >
                {actionLabel(action)}
              </button>
            );
          })}
        </div>
      )}
    </article>
  );
}
