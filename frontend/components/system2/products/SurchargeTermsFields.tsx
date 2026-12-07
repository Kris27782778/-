"use client";

import { useId } from "react";

import { INPUT } from "@/components/system2/seller/SellerDialogs";
import type { CardSurcharge } from "@/lib/system2-types";
import type {
  FreightCurrency,
  SurchargeTermsInput,
} from "@/lib/system2-domain";

// 「特殊商品：超重補款」的表單狀態。數字都是字串，送出前才轉成後端格式。
export type SurchargeDraft = {
  enabled: boolean;
  threshold: string; // 每件門檻（公克）
  currency: FreightCurrency | ""; // 空白＝用國際運費費率（後端帶入）
  rate: string;
  note: string;
};

export const emptySurcharge = (): SurchargeDraft => ({
  enabled: false,
  threshold: "",
  currency: "",
  rate: "",
  note: "",
});

// 已有的條件轉成表單狀態（"6880.00" 顯示成 6880）
export const surchargeDraftOf = (
  terms: CardSurcharge | null | undefined,
): SurchargeDraft =>
  terms
    ? {
        enabled: true,
        threshold: String(terms.threshold_per_unit_g),
        currency: terms.currency,
        rate: String(Number(terms.rate)),
        note: terms.note,
      }
    : emptySurcharge();

// 只檢查格式；門檻不能低於重量、費率上限等規則由後端 pricing_service 決定
export function surchargeProblem(d: SurchargeDraft): string | null {
  if (!d.enabled) return null;
  if (!/^\d+$/.test(d.threshold) || Number(d.threshold) <= 0)
    return "補款門檻要是正整數（公克）";
  if (d.currency && !/^\d+(\.\d{1,2})?$/.test(d.rate))
    return "補款費率要是數字（最多兩位小數）";
  if (!d.currency && d.rate) return "填了補款費率請選幣別";
  return null;
}

export function surchargeInput(d: SurchargeDraft): SurchargeTermsInput | null {
  if (!d.enabled) return null;
  return {
    threshold_per_unit_g: Number(d.threshold),
    currency: d.currency || null,
    rate: d.currency ? d.rate : null,
    note: d.note.trim(),
  };
}

// 商品規格與管理者報價共用的「特殊商品：超重補款」欄位（docs/10 第 3.1 節）。
// 和「高風險」不同：高風險是提高毛利率、不向顧客補收；特殊商品是事先講好、超重時補收運費。
export default function SurchargeTermsFields({
  value,
  onChange,
  hint = "修改只影響之後的新報價、新訂單；已經下的訂單照下單時的條件。",
}: {
  value: SurchargeDraft;
  onChange: (next: SurchargeDraft) => void;
  hint?: string;
}) {
  const id = useId();
  const set = (patch: Partial<SurchargeDraft>) =>
    onChange({ ...value, ...patch });
  return (
    <fieldset className="flex flex-col gap-2 rounded-md border border-border px-3 py-2.5">
      <legend className="sr-only">超重補款條件</legend>
      <label className="flex min-h-11 cursor-pointer items-center gap-2">
        <input
          type="checkbox"
          checked={value.enabled}
          onChange={(e) => set({ enabled: e.target.checked })}
          className="size-5 cursor-pointer accent-primary"
        />
        特殊商品：實際重量超過門檻要補收運費
      </label>
      {value.enabled && (
        <>
          <label
            className="flex min-w-0 flex-col gap-1"
            htmlFor={`${id}-threshold`}
          >
            <span className="text-xs text-muted-foreground">
              每件門檻（公克）
            </span>
            <input
              id={`${id}-threshold`}
              inputMode="numeric"
              value={value.threshold}
              onChange={(e) => set({ threshold: e.target.value.trim() })}
              placeholder="例如 1800"
              className={`${INPUT} tabular-nums`}
            />
          </label>
          {/* 對話框很窄：門檻自己一行，幣別與費率並排；min-w-0 避免撐出水平捲軸 */}
          <div className="grid grid-cols-2 gap-2">
            <label
              className="flex min-w-0 flex-col gap-1"
              htmlFor={`${id}-currency`}
            >
              <span className="text-xs text-muted-foreground">費率幣別</span>
              <select
                id={`${id}-currency`}
                value={value.currency}
                onChange={(e) =>
                  set({
                    currency: e.target.value as SurchargeDraft["currency"],
                  })
                }
                className={`${INPUT} cursor-pointer`}
              >
                <option value="">用國際運費費率</option>
                <option value="KRW">韓幣 ₩</option>
                <option value="TWD">台幣 NT$</option>
              </select>
            </label>
            <label
              className="flex min-w-0 flex-col gap-1"
              htmlFor={`${id}-rate`}
            >
              <span className="text-xs text-muted-foreground">
                超出部分每公斤
              </span>
              <input
                id={`${id}-rate`}
                inputMode="decimal"
                value={value.rate}
                disabled={!value.currency}
                onChange={(e) => set({ rate: e.target.value.trim() })}
                placeholder={value.currency ? "例如 6880" : "不填"}
                className={`${INPUT} tabular-nums disabled:opacity-50`}
              />
            </label>
          </div>
          <label className="flex flex-col gap-1" htmlFor={`${id}-note`}>
            <span className="text-xs text-muted-foreground">
              給顧客看的說明（選填）
            </span>
            <input
              id={`${id}-note`}
              value={value.note}
              maxLength={200}
              onChange={(e) => set({ note: e.target.value })}
              placeholder="例如 長靴，實際重量超過 1.8 kg 補收運費"
              className={INPUT}
            />
          </label>
          <p className="text-xs text-muted-foreground">
            門檻不能低於這件的重量。顧客在確認卡、確認連結頁會看到條件，確認下單就是同意。
            {hint}
          </p>
        </>
      )}
    </fieldset>
  );
}
