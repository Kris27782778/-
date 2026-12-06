"use client";

import { Check } from "pulsoicon-react";

import { formatDateTime } from "@/lib/format";
import { historyLabel, statusLabel } from "@/lib/labels";
import type { HistoryKind, LogisticsStatus, OrderStatus, StatusHistoryEntry } from "@/lib/system2-types";

type Step = { kind: HistoryKind; status: string };

// 進度的固定順序，只用來排版顯示。能不能往下一步由後端決定。
// 送出 → 接單 → 物流 9 步（未採購不顯示）→ 完成
const STEPS: Step[] = [
  { kind: "order", status: "pending_review" },
  { kind: "order", status: "confirmed" },
  ...(
    [
      "purchased",
      "kr_received",
      "awaiting_consolidation",
      "shipped_tw",
      "arrived_tw",
      "packing",
      "shipped_711",
      "at_store",
      "picked_up",
    ] as const
  ).map((status): Step => ({ kind: "logistics", status })),
  { kind: "order", status: "completed" },
];

// 2026-12-06 以前的訂單狀態紀錄裡，物流進度記在訂單狀態，這裡對應到新的步驟
const OLD_ORDER_STEPS: Record<string, Step> = {
  accepted: { kind: "order", status: "confirmed" },
  ordered: { kind: "logistics", status: "purchased" },
  kr_received: { kind: "logistics", status: "kr_received" },
  awaiting_consolidation: { kind: "logistics", status: "awaiting_consolidation" },
  shipped_tw: { kind: "logistics", status: "shipped_tw" },
  arrived: { kind: "logistics", status: "arrived_tw" },
};

const keyOf = (s: Step) => `${s.kind}:${s.status}`;

function currentStep(status: OrderStatus, logistics: LogisticsStatus): Step | null {
  if (status === "draft" || status === "pending_review") return { kind: "order", status: "pending_review" };
  if (status === "confirmed") return { kind: "order", status: "confirmed" };
  if (status === "processing") return { kind: "logistics", status: logistics };
  return null; // 完成、退回、取消：沒有「目前這一步」
}

// 訂單進度時間軸：走過的步驟顯示時間，目前這一步強調。
// 被退回或取消時，時間軸停在最後走到的步驟，並在最後加一行說明。
// 付款的紀錄不放在時間軸上（付款狀態另外用標籤顯示）。
export default function OrderTimeline({
  status,
  logisticsStatus,
  history,
}: {
  status: OrderStatus;
  logisticsStatus: LogisticsStatus;
  history: StatusHistoryEntry[];
}) {
  const reachedAt = new Map<string, string>();
  for (const h of history) {
    const step = h.kind === "order" ? (OLD_ORDER_STEPS[h.status] ?? h) : h;
    reachedAt.set(keyOf(step), h.changed_at);
  }
  const ended = status === "rejected" || status === "cancelled";
  // 用確認連結成立的訂單（docs/09 第 2 節）沒有「待審核」這一步：紀錄裡沒有它、訂單也已經過了審核，就不顯示
  const inReview = status === "draft" || status === "pending_review";
  const skipReview = !inReview && history.length > 0 && !history.some((h) => h.kind === "order" && h.status === "pending_review");
  const steps = skipReview ? STEPS.slice(1) : STEPS;
  const current = currentStep(status, logisticsStatus);
  const currentKey = current ? keyOf(current) : null;
  // 目前這一步之前的步驟都算走過（物流可能跳步）
  const currentIndex = currentKey ? steps.findIndex((s) => keyOf(s) === currentKey) : -1;
  const endedAt = [...history].reverse().find((h) => h.kind === "order" && h.status === status)?.changed_at;

  return (
    <ol className="flex flex-col" aria-label="訂單進度">
      {steps.map((step, i) => {
        const key = keyOf(step);
        const at = reachedAt.get(key);
        const isCurrent = key === currentKey;
        const done = !isCurrent && (at !== undefined || status === "completed" || i < currentIndex);
        return (
          <li key={key} className="relative flex gap-3 pb-3 last:pb-0">
            {i < steps.length - 1 && (
              <span
                aria-hidden
                className={`absolute top-6 left-[11px] h-[calc(100%-1.25rem)] w-0.5 ${
                  done ? "bg-secondary" : "bg-border"
                }`}
              />
            )}
            <span
              aria-hidden
              className={`relative z-10 grid size-6 shrink-0 place-items-center rounded-full border-2 ${
                isCurrent
                  ? "border-primary bg-primary text-on-primary"
                  : done
                    ? "border-secondary bg-secondary-soft text-secondary-text"
                    : "border-border bg-card"
              }`}
            >
              {done && <Check size={14} strokeWidth={2.5} />}
              {isCurrent && <span className="size-2 rounded-full bg-on-primary" />}
            </span>
            <div className="flex min-w-0 flex-1 flex-wrap items-baseline justify-between gap-x-3 text-sm">
              <span
                className={
                  isCurrent ? "font-bold text-primary" : done ? "text-foreground" : "text-muted-foreground"
                }
              >
                {historyLabel(step.kind, step.status)}
                {isCurrent && <span className="sr-only">（目前）</span>}
              </span>
              {at && (
                <span className="text-xs text-muted-foreground tabular-nums">
                  {formatDateTime(at)}
                </span>
              )}
            </div>
          </li>
        );
      })}
      {ended && (
        <li className="mt-2 rounded-md bg-danger-soft px-3 py-2 text-sm font-medium text-danger">
          訂單{statusLabel(status)}
          {endedAt && <span className="ml-2 text-xs font-normal tabular-nums">{formatDateTime(endedAt)}</span>}
        </li>
      )}
    </ol>
  );
}
