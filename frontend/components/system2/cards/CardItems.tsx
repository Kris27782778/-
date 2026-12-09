"use client";

import { Scale } from "pulsoicon-react";

import SurchargeTerms from "@/components/system2/cards/SurchargeTerms";
import StockBadge from "@/components/system2/products/StockBadge";
import { formatKrw } from "@/lib/format";
import type { CardLine, WeightType } from "@/lib/system2-types";

// 估算重量一定要照實標示，不能說成實測（C3）
const WEIGHT_LABEL: Record<WeightType, string> = {
  official: "官網標示",
  provided: "管理者提供",
  estimated: "估算",
  measured: "實測",
};

// 卡片上的品項清單。只顯示後端給的欄位，不自己算小計。
export default function CardItems({ items }: { items: CardLine[] }) {
  return (
    <ul className="flex flex-col divide-y divide-border">
      {items.map((item) => (
        <li key={item.variant_id} className="flex flex-col gap-1 py-3 first:pt-0 last:pb-0">
          <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5">
            <p className="min-w-0 font-medium">
              <span className="mr-1.5 text-sm text-secondary-text">{item.brand}</span>
              {item.product_name}
            </p>
            <p className="shrink-0 text-sm text-muted-foreground tabular-nums">
              {formatKrw(item.unit_price_krw)} / 件
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
            <span>
              {item.spec}
              <span className="text-muted-foreground"> × {item.qty}</span>
            </span>
            <span
              className={`inline-flex items-center gap-1 tabular-nums ${
                item.weight_type === "estimated" ? "text-warning" : "text-muted-foreground"
              }`}
            >
              <Scale size={14} strokeWidth={1.75} aria-hidden />
              {item.weight_g} g（{WEIGHT_LABEL[item.weight_type]}）
            </span>
            <StockBadge status={item.stock_status} checkedAt={item.stock_checked_at} />
          </div>
          {item.surcharge && <SurchargeTerms terms={item.surcharge} compact />}
        </li>
      ))}
    </ul>
  );
}
