"use client";

import { Cherry, CircleAlert, RotateCcw, SendHorizontal, ShieldAlert, ShieldCheck } from "pulsoicon-react";
import { useEffect, useRef, useState, type ReactNode } from "react";

import Markdown from "@/components/chat/Markdown";
import OrderConfirmCard from "@/components/system2/cards/OrderConfirmCard";
import OrderStatusCard from "@/components/system2/cards/OrderStatusCard";
import ProductRequestCard from "@/components/system2/cards/ProductRequestCard";
import QuoteCard from "@/components/system2/cards/QuoteCard";
import RuleAnswerCard from "@/components/system2/cards/RuleAnswerCard";
import { auditCheckLabel } from "@/lib/labels";
import { client } from "@/lib/system2-client";
import type { AuditCheck, Card } from "@/lib/system2-types";

type Audit = { passed: boolean; checks: AuditCheck[] };

type Turn =
  | { role: "user"; text: string }
  | {
      role: "assistant";
      text: string;
      cards: Card[];
      audit: Audit | null;
      error: string | null;
      streaming: boolean;
    };

const WELCOME = [
  "歡迎使用 Cherry Pick.ver AI 🍒",
  "可以直接說想買的商品（例如「MUCENT 背心多少錢」），或貼上 Olive Young、MUSINSA 的商品網址。",
  "也可以問訂單進度、訂金怎麼付、能不能退款。",
].join("\n\n");

const EXAMPLES = [
  "MUCENT 背心多少錢？",
  "我要下單背心 Black 1 件、唇釉 2 支",
  "我的訂單到哪了？",
  "訂單成立後可以取消退款嗎？",
  "我想買 Anua 魚腥草化妝水",
];

// onTurnDone：每輪回覆結束或確認下單後呼叫，讓商品牆重新讀取共用的購物車
export default function Chat2Window({ onTurnDone }: { onTurnDone?: () => void } = {}) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => () => abortRef.current?.abort(), []);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns]);

  // 只更新最後一則 AI 回覆
  function updateLast(update: (t: Extract<Turn, { role: "assistant" }>) => Partial<Turn>) {
    setTurns((prev) => {
      const last = prev[prev.length - 1];
      if (!last || last.role !== "assistant") return prev;
      return [...prev.slice(0, -1), { ...last, ...update(last) } as Turn];
    });
  }

  async function send(text: string) {
    const message = text.trim();
    if (!message || sending) return;
    setInput("");
    setSending(true);
    setTurns((prev) => [
      ...prev,
      { role: "user", text: message },
      { role: "assistant", text: "", cards: [], audit: null, error: null, streaming: true },
    ]);

    const controller = new AbortController();
    abortRef.current = controller;
    try {
      for await (const ev of client.streamChat(message, sessionId, controller.signal)) {
        switch (ev.event) {
          case "text":
            updateLast((t) => ({ text: t.text + ev.data.delta }));
            break;
          case "card":
            // 管理者專用的卡片不會送給顧客（後端已擋），這裡再保險一次
            const sellerOnly = ev.data.card.type === "seller_quote" || ev.data.card.type === "admin_quote";
            if (!sellerOnly) {
              updateLast((t) => ({ cards: [...t.cards, ev.data.card] }));
            }
            break;
          case "audit":
            updateLast(() => ({ audit: ev.data }));
            break;
          case "error":
            updateLast(() => ({ error: ev.data.message }));
            break;
          case "done":
            setSessionId(ev.data.session_id);
            break;
        }
      }
    } catch (e) {
      if (!controller.signal.aborted) {
        updateLast(() => ({ error: `連線中斷：${(e as Error).message}` }));
      }
    } finally {
      updateLast(() => ({ streaming: false }));
      setSending(false);
      onTurnDone?.();
    }
  }

  function reset() {
    abortRef.current?.abort();
    setTurns([]);
    setSessionId(null);
    setSending(false);
  }

  function renderCard(card: Card, key: number) {
    switch (card.type) {
      case "quote":
        return <QuoteCard key={key} card={card} />;
      case "order_confirm":
        return (
          <OrderConfirmCard
            key={key}
            card={card}
            onConfirm={async (id) => {
              await client.confirmOrder(id);
              onTurnDone?.();
            }}
          />
        );
      case "order_status":
        return <OrderStatusCard key={key} card={card} />;
      case "rule_answer":
        return <RuleAnswerCard key={key} card={card} />;
      case "product_request":
        return (
          <ProductRequestCard
            key={key}
            card={card}
            onSubmit={async (c) => {
              await client.createProductRequest({
                query_text: c.query_text,
                url: c.url,
                session_id: sessionId,
              });
            }}
          />
        );
      default:
        return null;
    }
  }

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-lg border border-border bg-card shadow-md">
      <div className="flex items-center justify-between gap-2 border-b border-border px-3 py-2 sm:px-4">
        <p className="text-sm text-muted-foreground">每則回覆送出前都會經過稽核 AI 檢查</p>
        <button
          type="button"
          className="press flex min-h-11 min-w-11 shrink-0 cursor-pointer items-center justify-center gap-1.5 rounded-md px-3 text-sm font-medium text-foreground hover:bg-muted"
          onClick={reset}
        >
          <RotateCcw size={18} strokeWidth={1.75} aria-hidden />
          <span className="sr-only sm:not-sr-only">新對話</span>
        </button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto bg-background px-3 py-5 sm:px-4" aria-live="polite">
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
                      className="press min-h-9 cursor-pointer rounded-full border border-border-strong bg-card px-3.5 py-1.5 text-sm text-foreground hover:border-secondary hover:bg-secondary-soft"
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
                  <p className="whitespace-pre-wrap break-words">{t.text}</p>
                </div>
              </div>
            ) : (
              <AssistantRow key={i}>
                <div className="flex flex-col gap-3">
                  {t.text ? (
                    <div className={AI_BUBBLE}>
                      <Markdown>{t.text}</Markdown>
                    </div>
                  ) : (
                    t.streaming && <TypingDots />
                  )}
                  {t.cards.map(renderCard)}
                  {t.error && (
                    <p
                      role="alert"
                      className="flex items-start gap-2 rounded-md bg-danger-soft px-3 py-2.5 text-sm text-danger"
                    >
                      <CircleAlert size={18} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0" />
                      {t.error}
                    </p>
                  )}
                  {t.audit && <AuditBadge audit={t.audit} />}
                </div>
              </AssistantRow>
            ),
          )}
        </div>
        <div ref={bottomRef} />
      </div>

      <form
        className="flex gap-2 border-t border-border px-3 py-3 sm:px-4"
        onSubmit={(e) => {
          e.preventDefault();
          send(input);
        }}
      >
        <label htmlFor="chat2-input" className="sr-only">
          輸入訊息
        </label>
        <input
          id="chat2-input"
          className="min-h-11 min-w-0 flex-1 rounded-md border border-border-strong bg-card px-3.5 text-base text-foreground transition-[border-color,box-shadow] duration-200 placeholder:text-muted-foreground focus:border-ring focus:shadow-[0_0_0_3px_rgba(79,115,129,0.2)] focus:outline-none disabled:bg-muted"
          placeholder="輸入商品名稱、網址或問題…"
          maxLength={2000}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          disabled={sending}
        />
        <button
          type="submit"
          className="press flex min-h-11 shrink-0 cursor-pointer items-center gap-2 rounded-md bg-primary px-4 font-medium whitespace-nowrap text-on-primary hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-50"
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

function TypingDots() {
  return (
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
  );
}

// 稽核 AI 的檢查結果：讓評審看得到每則回覆都有被驗證（E「顯示驗證結果」）
function AuditBadge({ audit }: { audit: Audit }) {
  const Icon = audit.passed ? ShieldCheck : ShieldAlert;
  return (
    <details className="w-fit max-w-md text-xs">
      <summary
        className={`inline-flex cursor-pointer list-none items-center gap-1 rounded-sm px-2 py-1 font-medium select-none ${
          audit.passed ? "bg-success-soft text-success" : "bg-warning-soft text-warning"
        }`}
      >
        <Icon size={14} strokeWidth={1.75} aria-hidden />
        {audit.passed ? "已通過稽核" : "稽核後已修正"}
        <span className="font-normal opacity-80">（{audit.checks.length} 項檢查）</span>
      </summary>
      <ul className="mt-1.5 flex flex-col gap-1 rounded-md border border-border bg-card px-3 py-2">
        {audit.checks.map((c, i) => (
          <li key={i} className="flex gap-2">
            <span className={c.passed ? "text-success" : "text-danger"}>{c.passed ? "✓" : "✗"}</span>
            <span>
              <span className="font-medium">{auditCheckLabel(c.name)}</span>
              <span className="text-muted-foreground"> · {c.detail}</span>
            </span>
          </li>
        ))}
      </ul>
    </details>
  );
}
