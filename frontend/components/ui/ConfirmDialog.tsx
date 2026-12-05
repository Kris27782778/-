"use client";

import { CircleAlert, LoaderCircle } from "pulsoicon-react";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";

// 改變資料前的確認視窗。用原生 <dialog>：自動鎖住鍵盤焦點、按 Esc 關閉、背景不能點。
// 送出中不能關閉；失敗時錯誤訊息留在視窗裡，直到使用者再試一次或關閉。
export default function ConfirmDialog({
  open,
  title,
  children,
  confirmLabel,
  tone = "primary",
  confirmDisabled = false,
  onConfirm,
  onClose,
}: {
  open: boolean;
  title: string;
  children: ReactNode;
  confirmLabel: string;
  tone?: "primary" | "danger";
  confirmDisabled?: boolean;
  onConfirm: () => Promise<void>;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      setError(null);
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  async function handleConfirm() {
    setSubmitting(true);
    setError(null);
    try {
      await onConfirm();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  const confirmClass =
    tone === "danger"
      ? "bg-destructive text-on-destructive hover:bg-[#8f1e18]"
      : "bg-primary text-on-primary hover:bg-primary-hover";

  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      onCancel={(e) => {
        e.preventDefault();
        if (!submitting) onClose();
      }}
      className="m-auto w-[min(92vw,28rem)] rounded-lg border border-border bg-card p-0 text-card-foreground shadow-lg animate-enter backdrop:bg-ink/40"
    >
      <div className="flex flex-col gap-4 p-5">
        <h2 id={titleId} className="font-serif text-lg font-bold">
          {title}
        </h2>
        <div className="flex flex-col gap-3 text-sm">{children}</div>
        {error && (
          <p
            role="alert"
            className="flex items-start gap-2 rounded-md bg-danger-soft px-3 py-2.5 text-sm text-danger"
          >
            <CircleAlert size={18} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0" />
            {error}
          </p>
        )}
        <div className="flex flex-wrap justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            disabled={submitting}
            className="press min-h-11 cursor-pointer rounded-md border border-border-strong bg-card px-4 font-medium hover:bg-muted disabled:cursor-not-allowed disabled:opacity-50"
          >
            取消
          </button>
          <button
            type="button"
            onClick={handleConfirm}
            disabled={submitting || confirmDisabled}
            className={`press flex min-h-11 cursor-pointer items-center gap-2 rounded-md px-4 font-medium whitespace-nowrap disabled:cursor-not-allowed disabled:opacity-50 ${confirmClass}`}
          >
            {submitting && (
              <LoaderCircle animated={false}
                size={18}
                strokeWidth={1.75}
                aria-hidden
                className="animate-spin motion-reduce:animate-none"
              />
            )}
            {submitting ? "處理中…" : confirmLabel}
          </button>
        </div>
      </div>
    </dialog>
  );
}
