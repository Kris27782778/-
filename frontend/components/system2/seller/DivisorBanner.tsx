"use client";

import { CircleCheck, TriangleAlert } from "pulsoicon-react";
import { useId, useState } from "react";

import { INPUT } from "@/components/system2/seller/SellerDialogs";
import ConfirmDialog from "@/components/ui/ConfirmDialog";
import { formatDateTime } from "@/lib/format";
import type { FxDivisorConfirm, FxDivisorStatus } from "@/lib/system2-domain";

const DEFAULT_SOURCE = "Creatrip 機場換錢";

// 當日採購除數。今天還沒確認就不能接單（後端的 can_accept 會是 false），
// 所以未確認時放在後台最上面提醒管理者。
export default function DivisorBanner({
  status,
  onConfirm,
}: {
  status: FxDivisorStatus;
  onConfirm: (body: FxDivisorConfirm) => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState("");
  const [rate, setRate] = useState("");
  const ids = { value: useId(), rate: useId(), help: useId() };
  // 只檢查輸入格式（到小數點第一位），除數本身由後端驗證並記錄
  const valid = /^\d{1,3}(\.\d)?$/.test(value) && Number(value) > 0;
  const validRate = rate === "" || (/^\d{1,3}(\.\d{1,2})?$/.test(rate) && Number(rate) > 0);
  const latest = status.latest;

  return (
    <>
      {status.confirmed_today && latest ? (
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-muted-foreground">
          <CircleCheck size={16} strokeWidth={1.75} aria-hidden className="text-success" />
          今日採購除數 <span className="font-medium text-foreground tabular-nums">{latest.value}</span>
          <span className="tabular-nums">
            （{latest.source}，{formatDateTime(latest.confirmed_at)} 確認）
          </span>
          <button
            type="button"
            onClick={() => setOpen(true)}
            className="press min-h-9 cursor-pointer rounded-md px-2 font-medium text-secondary-text hover:bg-muted"
          >
            重新確認
          </button>
        </p>
      ) : (
        <div
          role="status"
          className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-warning/30 bg-warning-soft px-4 py-3 text-warning"
        >
          <p className="flex items-start gap-2 text-sm">
            <TriangleAlert size={18} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0" />
            <span>
              <strong className="font-bold">今日採購除數尚未確認</strong>，目前不能接單。
              {latest && (
                <span className="tabular-nums">
                  （上次：{latest.value}，{formatDateTime(latest.confirmed_at)}）
                </span>
              )}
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
      )}

      <ConfirmDialog
        open={open}
        title="確認今日採購除數"
        confirmLabel="確認並鎖定"
        confirmDisabled={!valid || !validRate}
        onClose={() => setOpen(false)}
        onConfirm={async () => {
          await onConfirm({ value, source: DEFAULT_SOURCE, source_rate: rate || null });
          setOpen(false);
        }}
      >
        <label htmlFor={ids.rate} className="font-medium">
          參考匯率（選填）
        </label>
        <input
          id={ids.rate}
          inputMode="decimal"
          value={rate}
          onChange={(e) => setRate(e.target.value.trim())}
          placeholder="Creatrip 顯示的匯率，例如 38.69"
          className={`${INPUT} tabular-nums`}
        />
        <label htmlFor={ids.value} className="font-medium">
          採購除數
        </label>
        <input
          id={ids.value}
          inputMode="decimal"
          aria-describedby={ids.help}
          value={value}
          onChange={(e) => setValue(e.target.value.trim())}
          placeholder="例如 38.7"
          className={`${INPUT} tabular-nums`}
        />
        <p id={ids.help} className="text-muted-foreground">
          參考 {DEFAULT_SOURCE}匯率，四捨五入到小數點第一位。確認後今天的報價與接單都使用這個值。
        </p>
      </ConfirmDialog>
    </>
  );
}
