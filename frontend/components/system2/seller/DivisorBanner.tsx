"use client";

import { CircleCheck, TriangleAlert } from "pulsoicon-react";
import { useId, useState } from "react";

import ConfirmDialog from "@/components/ui/ConfirmDialog";
import { formatDateTime } from "@/lib/format";
import type { DivisorStatus } from "@/lib/system2-seller-types";

// 當日採購除數。沒確認就不能報價（商業規則：報價一律使用當日確認的除數），
// 所以未確認時放在後台最上面提醒管理者。
export default function DivisorBanner({
  status,
  onConfirm,
}: {
  status: DivisorStatus;
  onConfirm: (value: string) => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState("");
  const inputId = useId();
  const helpId = useId();
  const valid = /^\d{1,3}(\.\d)?$/.test(value) && Number(value) > 0;

  if (status.confirmed) {
    return (
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-muted-foreground">
        <CircleCheck size={16} strokeWidth={1.75} aria-hidden className="text-success" />
        今日採購除數{" "}
        <span className="font-medium text-foreground tabular-nums">{status.value}</span>
        <span className="tabular-nums">（{formatDateTime(status.confirmed_at)} 確認）</span>
      </p>
    );
  }

  return (
    <>
      <div
        role="status"
        className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-warning/30 bg-warning-soft px-4 py-3 text-warning"
      >
        <p className="flex items-start gap-2 text-sm">
          <TriangleAlert size={18} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0" />
          <span>
            <strong className="font-bold">今日採購除數尚未確認</strong>
            ，顧客目前無法取得報價。
          </span>
        </p>
        <button
          type="button"
          onClick={() => setOpen(true)}
          className="press min-h-11 cursor-pointer rounded-md bg-primary px-4 text-sm font-medium whitespace-nowrap text-on-primary hover:bg-primary-hover"
        >
          確認今日除數
        </button>
      </div>

      <ConfirmDialog
        open={open}
        title="確認今日採購除數"
        confirmLabel="確認並鎖定"
        confirmDisabled={!valid}
        onClose={() => setOpen(false)}
        onConfirm={async () => {
          await onConfirm(value);
          setOpen(false);
        }}
      >
        <label htmlFor={inputId} className="font-medium">
          採購除數
        </label>
        <input
          id={inputId}
          inputMode="decimal"
          aria-describedby={helpId}
          value={value}
          onChange={(e) => setValue(e.target.value.trim())}
          placeholder="例如 38.7"
          className="min-h-11 rounded-md border border-border-strong bg-card px-3.5 text-base tabular-nums focus:border-ring focus:shadow-[0_0_0_3px_rgba(79,115,129,0.2)] focus:outline-none"
        />
        <p id={helpId} className="text-muted-foreground">
          參考 Creatrip「機場換錢」匯率，四捨五入到小數點第一位。確認後今天的報價都會使用這個值。
        </p>
      </ConfirmDialog>
    </>
  );
}
