"use client";

import { Info, Receipt } from "pulsoicon-react";
import { useId } from "react";

import CardItems from "@/components/system2/cards/CardItems";
import PaymentSummary from "@/components/system2/cards/PaymentSummary";
import Badge from "@/components/ui/Badge";
import { formatDateTime } from "@/lib/format";
import type { QuoteCard as QuoteCardData } from "@/lib/system2-types";

// 報價卡：顧客詢價時夾在 AI 回覆中顯示。
// status 為 estimate 時必須明顯標示「預估，待管理者確認」，不能讓顧客誤以為是成交價（C9）。
export default function QuoteCard({ card }: { card: QuoteCardData }) {
  const titleId = useId();
  const isEstimate = card.status === "estimate";

  return (
    <section
      aria-labelledby={titleId}
      className="animate-enter w-full max-w-md overflow-hidden rounded-lg border border-border bg-card text-card-foreground shadow-sm"
    >
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
        <h3 id={titleId} className="flex items-center gap-2 font-serif text-base font-bold">
          <Receipt size={18} strokeWidth={1.75} aria-hidden className="text-primary" />
          報價明細
        </h3>
        {isEstimate ? (
          <Badge tone="warning" withIcon>
            預估，待管理者確認
          </Badge>
        ) : (
          <Badge tone="success" withIcon>
            已鎖定報價
          </Badge>
        )}
      </header>

      <div className="flex flex-col gap-4 px-4 py-4">
        <CardItems items={card.items} />

        {card.weight_is_estimated && (
          <p className="flex items-start gap-2 rounded-md bg-warning-soft px-3 py-2 text-sm text-warning">
            <Info size={16} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0" />
            部分品項的重量是估算值，不是實際秤重。
          </p>
        )}

        <PaymentSummary payment={card.payment} />
      </div>

      <footer className="flex flex-wrap justify-between gap-x-4 gap-y-1 border-t border-border bg-background/60 px-4 py-2.5 text-xs text-muted-foreground">
        <span>報價編號 #{card.quote_id}</span>
        <span className="tabular-nums">
          匯率基準時間 {formatDateTime(card.divisor_confirmed_at)}
        </span>
      </footer>
    </section>
  );
}
