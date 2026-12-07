"use client";

import { PanelRight } from "pulsoicon-react";

import Badge from "@/components/ui/Badge";
import { formatTwd } from "@/lib/format";
import { adminQuoteLabel, adminQuoteTone } from "@/lib/labels";
import type { AdminQuoteCard } from "@/lib/system2-types";

// 聊天裡的管理者報價卡（只出現在管理者的 AI 報價頁）。只顯示摘要，
// 修改、確認都在右邊的報價卡做；金額來自後端的卡片，不在這裡計算。
export default function AdminQuoteChatCard({
  card,
  onOpen,
}: {
  card: AdminQuoteCard;
  onOpen?: (quoteId: number) => void;
}) {
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-border bg-card p-3 text-sm shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="flex items-center gap-2 font-medium">
          管理者報價 #{card.quote_id}
          <Badge tone={adminQuoteTone(card.status)}>{adminQuoteLabel(card.status)}</Badge>
        </p>
        <p className="text-base font-bold text-primary tabular-nums">{formatTwd(card.price_twd)}</p>
      </div>
      <ul className="flex flex-col gap-0.5">
        {card.items.map((item) => (
          <li key={item.item_id} className="flex justify-between gap-3 tabular-nums">
            <span className="min-w-0 truncate">
              {item.product_name}・{item.spec} × {item.qty}
              {item.surcharge && <span className="ml-1 text-xs text-warning">特殊商品</span>}
              {item.stock_status === "out_of_stock" && <span className="ml-1 text-xs text-danger">缺貨</span>}
            </span>
            <span className="shrink-0">
              {formatTwd(item.final_unit_price_twd)}／件
              {item.price_overridden && <span className="ml-1 text-xs text-primary">自訂</span>}
            </span>
          </li>
        ))}
      </ul>
      {/* 已確認、過期、取消的報價不能再改，不顯示「要處理」 */}
      {(card.status === "draft" || card.status === "estimated") &&
        card.confirm_blockers.length > 0 && (
          <p className="text-warning">還有 {card.confirm_blockers.length} 項要處理才能確認</p>
        )}
      {onOpen && (
        <button
          type="button"
          onClick={() => onOpen(card.quote_id)}
          className="press flex min-h-9 w-fit cursor-pointer items-center gap-1.5 rounded-md px-2.5 font-medium text-secondary-text hover:bg-muted"
        >
          <PanelRight size={16} strokeWidth={1.75} aria-hidden />
          開啟這張報價
        </button>
      )}
    </div>
  );
}
