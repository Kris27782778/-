"use client";

import { CircleAlert, CircleCheck, ExternalLink, LoaderCircle, PackageSearch, Send } from "pulsoicon-react";
import { useId, useState } from "react";

import type { ProductRequestCard as ProductRequestCardData } from "@/lib/system2-types";

type SubmitState = "idle" | "submitting" | "done" | "error";

// 詢價卡：查不到商品時顯示。內容是顧客原本的說法與網址，沒有 AI 猜的商品資訊（C2）。
// 顧客按「送出詢價」才會送出；按鈕呼叫的 API 由外部透過 onSubmit 傳入。
export default function ProductRequestCard({
  card,
  onSubmit,
}: {
  card: ProductRequestCardData;
  onSubmit: (card: ProductRequestCardData) => Promise<void>;
}) {
  const titleId = useId();
  const [state, setState] = useState<SubmitState>("idle");
  const [error, setError] = useState<string | null>(null);

  async function submit() {
    if (state === "submitting" || state === "done") return;
    setState("submitting");
    setError(null);
    try {
      await onSubmit(card);
      setState("done");
    } catch (e) {
      setError((e as Error).message);
      setState("error");
    }
  }

  return (
    <section
      aria-labelledby={titleId}
      className="animate-enter w-full max-w-md overflow-hidden rounded-lg border border-border bg-card text-card-foreground shadow-sm"
    >
      <header className="border-b border-border px-4 py-3">
        <h3 id={titleId} className="flex items-center gap-2 font-serif text-base font-bold">
          <PackageSearch size={18} strokeWidth={1.75} aria-hidden className="text-primary" />
          詢問新商品
        </h3>
      </header>
      <div className="flex flex-col gap-3 px-4 py-4 text-sm">
        <p className="text-muted-foreground">目前還沒有這個商品的資料。送出後由管理者確認並建檔，完成後會通知您。</p>
        <dl className="flex flex-col gap-2 rounded-md bg-background px-3 py-2.5">
          <div>
            <dt className="text-xs text-muted-foreground">您想找的商品</dt>
            <dd className="break-words">{card.query_text}</dd>
          </div>
          {card.url && (
            <div>
              <dt className="text-xs text-muted-foreground">商品網址</dt>
              <dd>
                <a
                  href={card.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 break-all text-secondary-text underline"
                >
                  {card.url}
                  <ExternalLink size={14} strokeWidth={1.75} aria-hidden className="shrink-0" />
                </a>
              </dd>
            </div>
          )}
        </dl>
      </div>
      <footer className="flex flex-col gap-3 border-t border-border bg-background/60 px-4 py-3">
        {state === "done" ? (
          <p role="status" className="animate-enter flex items-start gap-2 rounded-md bg-success-soft px-3 py-2.5 text-sm text-success">
            <CircleCheck size={18} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0" autoAnimated={false} play />
            已送出詢價，管理者處理後會通知您。
          </p>
        ) : (
          <>
            {state === "error" && (
              <p role="alert" className="flex items-start gap-2 rounded-md bg-danger-soft px-3 py-2.5 text-sm text-danger">
                <CircleAlert size={18} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0" />
                送出失敗：{error}
              </p>
            )}
            <button
              type="button"
              onClick={submit}
              disabled={state === "submitting"}
              className="press flex min-h-11 cursor-pointer items-center justify-center gap-2 self-end rounded-md bg-primary px-5 font-medium whitespace-nowrap text-on-primary hover:bg-primary-hover disabled:cursor-wait disabled:opacity-70"
            >
              {state === "submitting" ? (
                <>
                  <LoaderCircle animated={false} size={18} strokeWidth={1.75} aria-hidden className="animate-spin motion-reduce:animate-none" />
                  送出中…
                </>
              ) : (
                <>
                  <Send size={18} strokeWidth={1.75} aria-hidden />
                  送出詢價
                </>
              )}
            </button>
          </>
        )}
      </footer>
    </section>
  );
}
