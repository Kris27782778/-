"use client";

import { CircleAlert, CircleCheck, ClipboardCheck, LoaderCircle } from "pulsoicon-react";
import Link from "next/link";
import { useId, useState } from "react";

import CardItems from "@/components/system2/cards/CardItems";
import PaymentSummary from "@/components/system2/cards/PaymentSummary";
import Badge from "@/components/ui/Badge";
import type { OrderConfirmCard as OrderConfirmCardData } from "@/lib/system2-types";

type SubmitState = "idle" | "submitting" | "done" | "error";

// 確認卡：顧客決定下單時顯示。訂單一定要由顧客自己按「確認下單」才送出，
// AI 只能建立草稿（憲法第一條第 2 款）。按鈕呼叫的 API（POST /api/orders/{id}/confirm）
// 由外部透過 onConfirm 傳入，這個元件不直接呼叫後端。
// submittedLabel：讀回舊對話時，這張草稿已經送出過，傳入訂單目前的狀態文字（後端的 status_label），
// 就不再顯示「確認下單」按鈕
export default function OrderConfirmCard({
  card,
  onConfirm,
  submittedLabel = null,
}: {
  card: OrderConfirmCardData;
  onConfirm: (draftOrderId: number) => Promise<void>;
  submittedLabel?: string | null;
}) {
  const titleId = useId();
  const [state, setState] = useState<SubmitState>("idle");
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  async function handleConfirm() {
    if (state === "submitting" || state === "done") return;
    setState("submitting");
    setErrorMessage(null);
    try {
      await onConfirm(card.draft_order_id);
      setState("done");
    } catch (e) {
      setErrorMessage((e as Error).message);
      setState("error");
    }
  }

  return (
    <section
      aria-labelledby={titleId}
      className="animate-enter w-full max-w-md overflow-hidden rounded-lg border border-border bg-card text-card-foreground shadow-sm"
    >
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
        <h3 id={titleId} className="flex items-center gap-2 font-serif text-base font-bold">
          <ClipboardCheck size={18} strokeWidth={1.75} aria-hidden className="text-primary" />
          確認下單內容
        </h3>
        <Badge tone="warning" withIcon>
          預估金額
        </Badge>
      </header>

      <div className="flex flex-col gap-4 px-4 py-4">
        <CardItems items={card.items} />
        <PaymentSummary payment={card.payment} />
      </div>

      <footer className="flex flex-col gap-3 border-t border-border bg-background/60 px-4 py-3">
        {submittedLabel && state !== "done" ? (
          <p role="status" className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
            <CircleCheck size={18} strokeWidth={1.75} aria-hidden className="text-success" />
            這筆訂單已送出，目前狀態：<strong>{submittedLabel}</strong>
            <Link href="/orders" className="font-medium text-secondary-text hover:underline">
              查看我的訂單
            </Link>
          </p>
        ) : state === "done" ? (
          <p
            role="status"
            className="animate-enter flex items-start gap-2 rounded-md bg-success-soft px-3 py-2.5 text-sm text-success"
          >
            {/* 送出成功的那一刻播放勾勾的動畫，強調訂單已送出 */}
            <CircleCheck
              size={18}
              strokeWidth={1.75}
              aria-hidden
              className="mt-0.5 shrink-0"
              autoAnimated={false}
              play
            />
            已送出訂單，等待管理者確認報價。
          </p>
        ) : (
          <>
            <p className="text-sm text-muted-foreground">
              送出後由管理者確認報價，確認後訂單才會成立。
              {card.items.some((item) => item.surcharge) &&
                "按「確認下單」也代表同意上面特殊商品的超重補款條件。"}
            </p>
            {state === "error" && (
              <p
                role="alert"
                className="flex items-start gap-2 rounded-md bg-danger-soft px-3 py-2.5 text-sm text-danger"
              >
                <CircleAlert size={18} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0" />
                <span>
                  送出失敗：{errorMessage}
                  <br />
                  請稍後再按一次「確認下單」。
                </span>
              </p>
            )}
            <button
              type="button"
              onClick={handleConfirm}
              disabled={state === "submitting"}
              className="flex min-h-11 cursor-pointer items-center justify-center gap-2 self-end rounded-md bg-primary px-5 font-medium whitespace-nowrap text-on-primary press hover:bg-primary-hover disabled:cursor-wait disabled:opacity-70"
            >
              {state === "submitting" ? (
                <>
                  <LoaderCircle animated={false}
                    size={18}
                    strokeWidth={1.75}
                    aria-hidden
                    className="animate-spin motion-reduce:animate-none"
                  />
                  送出中…
                </>
              ) : (
                <>
                  <ClipboardCheck size={18} strokeWidth={1.75} aria-hidden />
                  確認下單
                </>
              )}
            </button>
          </>
        )}
      </footer>
    </section>
  );
}
