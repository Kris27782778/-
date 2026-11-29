"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";

import { Cherry, CircleAlert, RotateCcw, SendHorizontal } from "pulsoicon-react";

import Markdown from "@/components/chat/Markdown";
import { api, type ChatMessage, type ChatResponse, type Customer } from "@/lib/api";

type Turn = ChatMessage & { meta?: Pick<ChatResponse, "tool_calls" | "model" | "latency_ms"> };

const WELCOME = [
  "歡迎使用 Cherry Pick.ver AI 🍒",
  "我可以協助查詢韓國美妝與服飾商品、建立代購訂單，以及查詢和更新訂單狀態。",
  "請問今天想查詢哪一項商品呢？",
].join("\n\n");

const EXAMPLES = [
  "Cherry Pick.ver 有哪些韓國美妝和服飾商品？",
  "有沒有 Olive Young 的唇釉？",
  "我想買 MUSINSA 的 MUCENT 背心",
  "幫我查詢我的代購訂單",
];

export default function ChatWindow() {
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [customerId, setCustomerId] = useState<number | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    api
      .customers()
      .then((list) => {
        setCustomers(list);
        setCustomerId(list[0]?.id ?? null);
      })
      .catch((e: Error) => setError(e.message));
  }, []);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [turns, sending]);

  async function send(text: string) {
    if (!text.trim() || customerId === null || sending) return;
    const next: Turn[] = [...turns, { role: "user", content: text.trim() }];
    setTurns(next);
    setInput("");
    setSending(true);
    setError(null);
    try {
      const res = await api.chat(
        customerId,
        next.map(({ role, content }) => ({ role, content })),
      );
      setTurns([
        ...next,
        {
          role: "assistant",
          content: res.reply,
          meta: { tool_calls: res.tool_calls, model: res.model, latency_ms: res.latency_ms },
        },
      ]);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSending(false);
    }
  }

  function switchCustomer(id: number) {
    setCustomerId(id);
    setTurns([]);
    setError(null);
  }

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-lg border border-border bg-card shadow-md">
      <div className="flex items-center justify-between gap-2 border-b border-border px-3 py-2 sm:px-4">
        <div className="flex min-w-0 flex-1 items-center gap-2 text-sm">
          <label htmlFor="customer" className="shrink-0 text-muted-foreground">
            <span className="sm:hidden">身分</span>
            <span className="hidden sm:inline">模擬登入身分</span>
          </label>
          <select
            id="customer"
            className="min-h-11 min-w-0 flex-1 cursor-pointer rounded-md border border-border-strong bg-card px-3 text-base text-foreground transition-colors duration-200 hover:border-secondary-text sm:flex-none"
            value={customerId ?? ""}
            onChange={(e) => switchCustomer(Number(e.target.value))}
          >
            {customers.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}（{c.phone}）
              </option>
            ))}
          </select>
        </div>
        <button
          type="button"
          className="flex min-h-11 min-w-11 shrink-0 cursor-pointer items-center justify-center gap-1.5 rounded-md px-3 text-sm font-medium text-foreground transition-colors duration-200 ease-(--ease-out) hover:bg-muted"
          onClick={() => setTurns([])}
        >
          <RotateCcw size={18} strokeWidth={1.75} aria-hidden />
          {/* 手機只顯示 icon，文字留給螢幕閱讀器 */}
          <span className="sr-only sm:not-sr-only">清除對話</span>
        </button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto bg-background px-3 py-5 sm:px-4">
        <div className="flex flex-col gap-4">
          {turns.length === 0 && (
            <>
              <AssistantRow>
                <div className={AI_BUBBLE}>
                  <p className="whitespace-pre-wrap">{WELCOME}</p>
                </div>
              </AssistantRow>
              <div className="flex flex-col gap-2 pl-11">
                <p className="text-sm text-muted-foreground">試著問問看：</p>
                <div className="flex flex-wrap gap-2">
                  {EXAMPLES.map((q) => (
                    <button
                      key={q}
                      type="button"
                      className="min-h-9 cursor-pointer rounded-full border border-border-strong bg-card px-3.5 py-1.5 text-sm text-foreground transition-colors duration-200 ease-(--ease-out) hover:border-secondary hover:bg-secondary-soft"
                      onClick={() => send(q)}
                    >
                      {q}
                    </button>
                  ))}
                </div>
              </div>
            </>
          )}

          {turns.map((t, i) =>
            t.role === "user" ? (
              <div key={i} className="max-w-[85%] self-end">
                <div className="rounded-lg rounded-tr-sm bg-primary-soft px-4 py-2.5 text-primary">
                  <p className="whitespace-pre-wrap">{t.content}</p>
                </div>
              </div>
            ) : (
              <AssistantRow key={i}>
                <div className={AI_BUBBLE}>
                  <Markdown>{t.content}</Markdown>
                </div>
                {t.meta && <TraceDetails meta={t.meta} />}
              </AssistantRow>
            ),
          )}

          {sending && (
            <AssistantRow>
              <div className={`${AI_BUBBLE} flex w-fit items-center gap-1 py-4`}>
                <span className="sr-only">思考中…</span>
                {[0, 150, 300].map((delay) => (
                  <span
                    key={delay}
                    aria-hidden
                    className="typing-dot size-1.5 rounded-full bg-secondary"
                    style={{ animationDelay: `${delay}ms` }}
                  />
                ))}
              </div>
            </AssistantRow>
          )}
        </div>
        <div ref={bottomRef} />
      </div>

      {error && (
        <p
          role="alert"
          className="flex items-start gap-2 border-t border-border bg-danger-soft px-4 py-2.5 text-sm text-danger"
        >
          <CircleAlert size={18} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0" />
          {error}
        </p>
      )}

      <form
        className="flex gap-2 border-t border-border px-3 py-3 sm:px-4"
        onSubmit={(e) => {
          e.preventDefault();
          send(input);
        }}
      >
        <label htmlFor="chat-input" className="sr-only">
          輸入訊息
        </label>
        <input
          id="chat-input"
          className="min-h-11 min-w-0 flex-1 rounded-md border border-border-strong bg-card px-3.5 text-base text-foreground transition-[border-color,box-shadow] duration-200 placeholder:text-muted-foreground focus:border-ring focus:shadow-[0_0_0_3px_rgba(79,115,129,0.2)] focus:outline-none disabled:bg-muted"
          placeholder="輸入想查詢的商品或訂單…"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          disabled={sending}
        />
        <button
          type="submit"
          className="flex min-h-11 shrink-0 cursor-pointer items-center gap-2 rounded-md bg-primary px-4 font-medium whitespace-nowrap text-on-primary transition-colors duration-200 ease-(--ease-out) hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:bg-primary"
          disabled={sending || !input.trim()}
        >
          <SendHorizontal size={18} strokeWidth={1.75} aria-hidden />
          送出
        </button>
      </form>
    </div>
  );
}

const AI_BUBBLE =
  "rounded-lg rounded-tl-sm border border-border bg-card px-4 py-2.5 text-card-foreground";

// AI 訊息：左側放品牌頭像
function AssistantRow({ children }: { children: ReactNode }) {
  return (
    <div className="flex max-w-[92%] gap-3">
      <span className="grid size-8 shrink-0 place-items-center rounded-full bg-primary-soft text-primary">
        <Cherry size={18} strokeWidth={1.75} aria-hidden />
      </span>
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}

// 顯示這一輪 LLM 呼叫了哪些工具，方便錯誤分析與填寫 Verification Log
function TraceDetails({ meta }: { meta: NonNullable<Turn["meta"]> }) {
  return (
    <details className="mt-1.5 text-xs text-muted-foreground">
      <summary className="cursor-pointer select-none rounded-sm hover:text-foreground">
        {meta.model} · {meta.latency_ms} ms · 工具呼叫 {meta.tool_calls.length} 次
      </summary>
      <div className="mt-1 flex flex-col gap-2">
        {meta.tool_calls.map((call, i) => (
          <pre key={i} className="overflow-x-auto rounded-md bg-ink p-2.5 text-cream">
            {`${call.name}(${JSON.stringify(call.arguments, null, 2)})\n→ ${JSON.stringify(call.result, null, 2)}`}
          </pre>
        ))}
      </div>
    </details>
  );
}
