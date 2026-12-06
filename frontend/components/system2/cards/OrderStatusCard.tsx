"use client";

import { Package } from "pulsoicon-react";
import Link from "next/link";
import { useId } from "react";

import CardItems from "@/components/system2/cards/CardItems";
import OrderTimeline from "@/components/system2/cards/OrderTimeline";
import Badge from "@/components/ui/Badge";
import { formatTwd } from "@/lib/format";
import { logisticsTone, paymentTone, statusTone } from "@/lib/labels";
import type { OrderStatusCard as OrderStatusCardData } from "@/lib/system2-types";

// 訂單狀態卡：顧客在聊天中問訂單進度時顯示。只會是登入者本人的訂單（後端檢查，C13）。
export default function OrderStatusCard({ card }: { card: OrderStatusCardData }) {
  const titleId = useId();
  return (
    <section
      aria-labelledby={titleId}
      className="animate-enter w-full max-w-md overflow-hidden rounded-lg border border-border bg-card text-card-foreground shadow-sm"
    >
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
        <h3 id={titleId} className="flex items-center gap-2 font-serif text-base font-bold">
          <Package size={18} strokeWidth={1.75} aria-hidden className="text-primary" />
          訂單 #{card.order_id}
        </h3>
        <span className="flex flex-wrap gap-1.5">
          <Badge tone={statusTone(card.status)} withIcon>
            {card.status_label}
          </Badge>
          <Badge tone={paymentTone(card.payment_status)}>{card.payment_label}</Badge>
          {card.status === "processing" && (
            <Badge tone={logisticsTone(card.logistics_status)}>{card.logistics_label}</Badge>
          )}
        </span>
      </header>
      <div className="flex flex-col gap-4 px-4 py-4">
        <CardItems items={card.items} />
        <OrderTimeline status={card.status} logisticsStatus={card.logistics_status} history={card.history} />
      </div>
      <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-border bg-background/60 px-4 py-2.5 text-sm">
        <span className="text-muted-foreground">
          取貨時付款 <span className="font-bold text-foreground tabular-nums">{formatTwd(card.payment.cod_twd)}</span>
        </span>
        <Link href="/orders" className="font-medium text-primary underline-offset-2 hover:underline">
          到「我的訂單」查看
        </Link>
      </footer>
    </section>
  );
}
