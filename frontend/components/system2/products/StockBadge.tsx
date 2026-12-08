"use client";

import Badge from "@/components/ui/Badge";
import { formatDateTime } from "@/lib/format";
import type { BadgeTone } from "@/lib/labels";
import type { StockStatus } from "@/lib/system2-types";

export const STOCK_LABEL: Record<StockStatus, string> = {
  unknown: "庫存未確認",
  in_stock: "有貨",
  out_of_stock: "缺貨",
};

const STOCK_TONE: Record<StockStatus, BadgeTone> = {
  unknown: "neutral",
  in_stock: "success",
  out_of_stock: "danger",
};

// 庫存是管理者最後一次確認的結果，不是即時庫存，所以一定附確認時間（docs/11 第 2 節）。
// 狀態與時間都來自後端，前端不判斷能不能下單。
export default function StockBadge({
  status,
  checkedAt,
}: {
  status: StockStatus | null | undefined;
  checkedAt?: string | null;
}) {
  const value = status ?? "unknown";
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      <Badge tone={STOCK_TONE[value]}>{STOCK_LABEL[value]}</Badge>
      {checkedAt && value !== "unknown" && (
        <span className="text-xs text-muted-foreground tabular-nums">
          {formatDateTime(checkedAt)} 確認
        </span>
      )}
    </span>
  );
}
