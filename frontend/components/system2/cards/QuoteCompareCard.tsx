"use client";

import { Info, Receipt } from "pulsoicon-react";
import { useId } from "react";

import StockBadge from "@/components/system2/products/StockBadge";
import Badge from "@/components/ui/Badge";
import { formatTwd } from "@/lib/format";
import type { QuoteCard } from "@/lib/system2-types";

// 同一則回覆有好幾張報價卡（顧客問「各個顏色多少錢」）時，合成一張比較表，不要疊好幾張大卡片。
// 每一列就是後端的一張報價卡：售價、訂金照卡片欄位顯示，前端不加總、不換算（憲法第四條第 3 款）。
export default function QuoteCompareCard({ cards }: { cards: QuoteCard[] }) {
  const titleId = useId();
  const allEstimate = cards.every((c) => c.status === "estimate");
  const weightEstimated = cards.some((c) => c.weight_is_estimated);
  const shipping = new Set(cards.map((c) => c.payment.tw_shipping_twd));

  return (
    <section
      aria-labelledby={titleId}
      className="animate-enter w-full max-w-md overflow-hidden rounded-lg border border-border bg-card text-card-foreground shadow-sm"
    >
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
        <h3 id={titleId} className="flex items-center gap-2 font-serif text-base font-bold">
          <Receipt size={18} strokeWidth={1.75} aria-hidden className="text-primary" />
          各規格報價
        </h3>
        {allEstimate ? (
          <Badge tone="warning" withIcon>
            預估，待管理者確認
          </Badge>
        ) : (
          <Badge tone="info">含已鎖定報價</Badge>
        )}
      </header>

      <ul className="flex flex-col divide-y divide-border px-4">
        {cards.map((card) => {
          const first = card.items[0];
          return (
            <li key={card.quote_id} className="flex flex-col gap-1 py-3">
              <div className="flex items-baseline justify-between gap-4">
                <p className="min-w-0 font-medium">
                  {card.items.map((i) => `${i.spec} × ${i.qty}`).join("、")}
                </p>
                <p className="shrink-0 font-bold text-primary tabular-nums">
                  {formatTwd(card.payment.price_twd)}
                </p>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-sm text-muted-foreground">
                <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <span className="tabular-nums">訂金 {formatTwd(card.payment.deposit_twd)}</span>
                  {card.status === "locked" && <span>已鎖定</span>}
                  <StockBadge status={first.stock_status} checkedAt={first.stock_checked_at} />
                </span>
                <span className="text-xs">#{card.quote_id}</span>
              </div>
            </li>
          );
        })}
      </ul>

      <div className="flex flex-col gap-2 border-t border-border px-4 py-3 text-sm">
        {shipping.size === 1 && (
          <p className="text-muted-foreground">
            每筆另加賣貨便運費 {formatTwd(cards[0].payment.tw_shipping_twd)}，取貨時和尾款一起付。
          </p>
        )}
        {weightEstimated && (
          <p className="flex items-start gap-2 rounded-md bg-warning-soft px-3 py-2 text-warning">
            <Info size={16} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0" />
            部分規格的重量是估算值，不是實際秤重。
          </p>
        )}
      </div>
    </section>
  );
}
