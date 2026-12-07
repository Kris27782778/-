"use client";

import { Scale, TriangleAlert } from "pulsoicon-react";

import SurchargeTerms from "@/components/system2/cards/SurchargeTerms";
import Badge from "@/components/ui/Badge";
import { formatTwd } from "@/lib/format";
import type { BadgeTone } from "@/lib/labels";
import type {
  ChargeStatus,
  SellerOrder,
  SellerOrderLine,
} from "@/lib/system2-domain";

const grams = new Intl.NumberFormat("zh-TW");
export const formatGrams = (g: number) => `${grams.format(g)} g`;

export const CHARGE_TONES: Record<ChargeStatus, BadgeTone> = {
  proposed: "warning",
  confirmed: "info",
  waived: "neutral",
  cancelled: "neutral",
};

// 物流頁每筆訂單的品項：預估重量、實際重量、補款條件與補款。
// 能不能記錄重量（can_record_weight）與原因都由後端判斷，這裡只顯示。
export default function OrderWeights({
  order,
  onRecord,
}: {
  order: SellerOrder;
  onRecord: (item: SellerOrderLine) => void;
}) {
  if (order.items.length === 0) return null;
  return (
    <section
      aria-label={`訂單 ${order.id} 的實際重量`}
      className="flex flex-col gap-2 rounded-md bg-background px-3 py-2.5"
    >
      <h3 className="flex items-center gap-1.5 text-sm font-bold">
        <Scale size={16} strokeWidth={1.75} aria-hidden />
        實際重量
      </h3>
      <ul className="flex flex-col gap-2.5">
        {order.items.map((item) => {
          const charges = order.charges.filter(
            (c) => c.order_item_id === item.id && c.status !== "cancelled",
          );
          return (
            <li key={item.id} className="flex flex-col gap-1.5 text-sm">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <span className="min-w-0 font-medium">
                  {item.name} × {item.qty}
                </span>
                <span className="text-muted-foreground tabular-nums">
                  預估{" "}
                  {item.estimated_weight_g !== null
                    ? formatGrams(item.estimated_weight_g)
                    : "—"}
                </span>
                <span
                  className={`tabular-nums ${item.actual_weight_g !== null ? "font-bold" : "text-muted-foreground"}`}
                >
                  實際{" "}
                  {item.actual_weight_g !== null
                    ? formatGrams(item.actual_weight_g)
                    : "未記錄"}
                </span>
                {item.can_record_weight ? (
                  <button
                    type="button"
                    onClick={() => onRecord(item)}
                    className="press ml-auto min-h-11 cursor-pointer rounded-md border border-border-strong bg-card px-3 font-medium whitespace-nowrap hover:bg-muted"
                  >
                    {item.actual_weight_g !== null
                      ? "修改實際重量"
                      : "記錄實際重量"}
                  </button>
                ) : (
                  <span className="ml-auto text-xs text-muted-foreground">
                    {item.record_weight_reason}
                  </span>
                )}
              </div>
              {item.surcharge_terms && (
                <SurchargeTerms terms={item.surcharge_terms} compact />
              )}
              {charges.map((c) => (
                <p key={c.id} className="flex flex-wrap items-center gap-2">
                  <Badge tone={CHARGE_TONES[c.status]}>
                    補款{c.status_label}
                  </Badge>
                  <span className="font-bold tabular-nums">
                    {formatTwd(c.amount_twd)}
                  </span>
                  {c.status === "proposed" && (
                    <span className="text-xs text-muted-foreground">
                      到付款頁確認或不收
                    </span>
                  )}
                  {c.status === "waived" && c.reason && (
                    <span className="text-xs text-muted-foreground">
                      原因：{c.reason}
                    </span>
                  )}
                </p>
              ))}
            </li>
          );
        })}
      </ul>
      {order.surcharge_blockers.length > 0 && (
        <div className="flex items-start gap-2 rounded-md bg-warning-soft px-3 py-2 text-sm text-warning">
          <TriangleAlert
            size={16}
            strokeWidth={1.75}
            aria-hidden
            className="mt-0.5 shrink-0"
          />
          <div>
            <p className="font-bold">寄 7-ELEVEN 前要先處理：</p>
            <ul className="list-disc pl-5">
              {order.surcharge_blockers.map((b) => (
                <li key={b}>{b}</li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </section>
  );
}
