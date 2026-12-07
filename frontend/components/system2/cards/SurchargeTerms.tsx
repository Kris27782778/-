"use client";

import { Scale } from "pulsoicon-react";

import { formatKrw, formatTwd } from "@/lib/format";
import type { CardSurcharge } from "@/lib/system2-types";

const grams = new Intl.NumberFormat("zh-TW");

// 費率照後端給的數字顯示（"6880.00" → ₩ 6,880），不做任何換算
export function surchargeRateText(
  terms: Pick<CardSurcharge, "currency" | "rate">,
) {
  const rate = Number(terms.rate);
  return terms.currency === "KRW" ? formatKrw(rate) : formatTwd(rate);
}

// 特殊商品的超重補款條件（docs/10 第 3.1 節）。門檻、費率都是後端給的，前端只負責顯示。
// 顧客按「確認下單」或「確認訂單」就是同意這個條件，所以報價卡、確認卡、確認連結頁都要顯示。
export default function SurchargeTerms({
  terms,
  compact = false,
}: {
  terms: CardSurcharge;
  compact?: boolean;
}) {
  const text = `實際重量超過每件 ${grams.format(terms.threshold_per_unit_g)} g 時，超出部分每公斤補收運費 ${surchargeRateText(terms)}`;
  return (
    <div
      className={`flex items-start gap-1.5 rounded-md bg-warning-soft text-warning ${
        compact ? "px-2 py-1.5 text-xs" : "px-2.5 py-2 text-sm"
      }`}
    >
      <Scale
        size={compact ? 14 : 16}
        strokeWidth={2}
        aria-hidden
        className="mt-0.5 shrink-0"
      />
      <p className="min-w-0">
        <span className="font-bold">特殊商品：</span>
        {text}
        {terms.note && (
          <span className="block text-foreground/80">{terms.note}</span>
        )}
      </p>
    </div>
  );
}
