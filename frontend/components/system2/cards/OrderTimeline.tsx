"use client";

import { Check } from "pulsoicon-react";

import { formatDateTime } from "@/lib/format";
import { statusLabel } from "@/lib/labels";
import type { OrderStatus, StatusHistoryEntry } from "@/lib/system2-types";

// 物流進度的固定順序，只用來排版顯示。訂單能不能往下一步由後端決定。
const STEPS: OrderStatus[] = [
  "pending_review",
  "accepted",
  "ordered",
  "kr_received",
  "awaiting_consolidation",
  "shipped_tw",
  "arrived",
];

// 訂單進度時間軸：走過的步驟顯示時間，目前這一步強調。
// 被退回或取消時，時間軸停在最後走到的步驟，並在最後加一行說明。
export default function OrderTimeline({
  status,
  history,
}: {
  status: OrderStatus;
  history: StatusHistoryEntry[];
}) {
  const reachedAt = new Map<OrderStatus, string>();
  for (const h of history) reachedAt.set(h.status, h.changed_at);
  const ended = status === "rejected" || status === "cancelled";
  const current = ended
    ? [...history].reverse().find((h) => STEPS.includes(h.status))?.status
    : status;

  return (
    <ol className="flex flex-col" aria-label="訂單進度">
      {STEPS.map((step, i) => {
        const at = reachedAt.get(step);
        const isCurrent = step === current && !ended;
        const done = at !== undefined && !isCurrent;
        return (
          <li key={step} className="relative flex gap-3 pb-3 last:pb-0">
            {i < STEPS.length - 1 && (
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
                  isCurrent ? "font-bold text-primary" : at ? "text-foreground" : "text-muted-foreground"
                }
              >
                {statusLabel(step)}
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
          {reachedAt.get(status) && (
            <span className="ml-2 text-xs font-normal tabular-nums">
              {formatDateTime(reachedAt.get(status)!)}
            </span>
          )}
        </li>
      )}
    </ol>
  );
}
