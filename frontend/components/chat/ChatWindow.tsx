"use client";

import { useEffect, useRef, useState } from "react";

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
    <div className="flex h-full flex-col gap-3">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <label htmlFor="customer" className="text-zinc-600">
          模擬登入身分
        </label>
        <select
          id="customer"
          className="rounded-md border border-zinc-300 bg-white px-2 py-1"
          value={customerId ?? ""}
          onChange={(e) => switchCustomer(Number(e.target.value))}
        >
          {customers.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}（{c.phone}）
            </option>
          ))}
        </select>
        <button
          type="button"
          className="rounded-md border border-zinc-300 px-2 py-1 text-zinc-600 hover:bg-zinc-100"
          onClick={() => setTurns([])}
        >
          清除對話
        </button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto rounded-lg border border-zinc-200 bg-white p-4">
        {turns.length === 0 && (
          <div className="flex flex-col gap-2 text-sm text-zinc-500">
            <p className="whitespace-pre-wrap text-ink">{WELCOME}</p>
            <p>試著問問看：</p>
            <div className="flex flex-wrap gap-2">
              {EXAMPLES.map((q) => (
                <button
                  key={q}
                  type="button"
                  className="rounded-full border border-zinc-300 px-3 py-1 hover:bg-zinc-100"
                  onClick={() => send(q)}
                >
                  {q}
                </button>
              ))}
            </div>
          </div>
        )}

        <div className="flex flex-col gap-4">
          {turns.map((t, i) => (
            <div key={i} className={t.role === "user" ? "self-end max-w-[80%]" : "max-w-[90%]"}>
              <div
                className={
                  t.role === "user"
                    ? "rounded-2xl rounded-br-sm bg-cherry px-4 py-2 text-white"
                    : "rounded-2xl rounded-bl-sm bg-zinc-100 px-4 py-2 text-zinc-900"
                }
              >
                {t.role === "user" ? (
                  <p className="whitespace-pre-wrap">{t.content}</p>
                ) : (
                  <Markdown>{t.content}</Markdown>
                )}
              </div>
              {t.meta && <TraceDetails meta={t.meta} />}
            </div>
          ))}
          {sending && <p className="text-sm text-zinc-500">思考中…</p>}
        </div>
        <div ref={bottomRef} />
      </div>

      {error && (
        <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">
          {error}
        </p>
      )}

      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          send(input);
        }}
      >
        <input
          id="chat-input"
          className="flex-1 rounded-lg border border-zinc-300 bg-white px-3 py-2"
          placeholder="輸入訊息…"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          disabled={sending}
        />
        <button
          type="submit"
          className="rounded-lg bg-cherry px-4 py-2 text-white disabled:opacity-50"
          disabled={sending || !input.trim()}
        >
          送出
        </button>
      </form>
    </div>
  );
}

// 顯示這一輪 LLM 呼叫了哪些工具，方便錯誤分析與填寫 Verification Log
function TraceDetails({ meta }: { meta: NonNullable<Turn["meta"]> }) {
  return (
    <details className="mt-1 text-xs text-zinc-500">
      <summary className="cursor-pointer select-none">
        {meta.model} · {meta.latency_ms} ms · 工具呼叫 {meta.tool_calls.length} 次
      </summary>
      <div className="mt-1 flex flex-col gap-2">
        {meta.tool_calls.map((call, i) => (
          <pre key={i} className="overflow-x-auto rounded bg-zinc-900 p-2 text-zinc-100">
            {`${call.name}(${JSON.stringify(call.arguments, null, 2)})\n→ ${JSON.stringify(call.result, null, 2)}`}
          </pre>
        ))}
      </div>
    </details>
  );
}
