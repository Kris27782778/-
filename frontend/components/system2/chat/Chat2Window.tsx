"use client";

import { Cherry, CircleAlert, RotateCcw, SendHorizontal, ShieldAlert, ShieldCheck } from "pulsoicon-react";
import { useEffect, useRef, useState, type ReactNode } from "react";

import { useSession } from "@/components/system/SessionProvider";

import Markdown from "@/components/chat/Markdown";
import AdminQuoteChatCard from "@/components/system2/cards/AdminQuoteChatCard";
import OrderConfirmCard from "@/components/system2/cards/OrderConfirmCard";
import OrderStatusCard from "@/components/system2/cards/OrderStatusCard";
import ProductRequestCard from "@/components/system2/cards/ProductRequestCard";
import QuoteCard from "@/components/system2/cards/QuoteCard";
import QuoteCompareCard from "@/components/system2/cards/QuoteCompareCard";
import RuleAnswerCard from "@/components/system2/cards/RuleAnswerCard";
import { auditCheckLabel } from "@/lib/labels";
import { isApiError } from "@/lib/system2-api";
import { client } from "@/lib/system2-client";
import type { ChatMessage } from "@/lib/system2-domain";
import type { AdminQuoteCard, AuditCheck, Card, QuoteCard as QuoteCardData } from "@/lib/system2-types";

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

const SELLER_WELCOME = [
  "這裡是 AI 報價助手 🍒",
  "直接說商品、韓幣價格、重量與費用，我會建立報價草稿並交給後端計算；也可以叫我改數量、毛利率或售價。",
  "數字只會用你說過的；確認報價、存進商品資料庫請在右邊的報價卡按按鈕。",
].join("\n\n");

const SELLER_EXAMPLES = [
  "幫小美報價 MUCENT 背心 Black 1 件",
  "新商品：rom&nd 唇釉 韓幣 13,000、重量 30g、2 支，境內運費、包裝、其他成本都沒有",
  "毛利率改成 18%",
  "今天的除數是多少？",
];

// 管理者的 AI 報價頁：顯示管理者報價卡，並把 AI 建立或修改的報價交給右邊的編輯卡
export type SellerChat = {
  onAdminQuote: (card: AdminQuoteCard) => void;
  onOpenQuote: (quoteId: number) => void;
  focusQuoteId: number | null; // 右邊開著的報價，隨訊息送給後端，AI 才知道「這張」是哪張
};

// 對話編號存在瀏覽器，重新整理或換頁後從後端讀回對話紀錄（紀錄本身存在後端 messages）。
// 依登入者與頁面分開；按「新對話」才清掉。
const storageKey = (userId: number, seller: boolean) =>
  `cpv:chat-session:${userId}:${seller ? "quotes" : "chat"}`;

// 後端存的對話紀錄（含稽核結果）轉成畫面用的格式
function toTurns(messages: ChatMessage[]): Turn[] {
  return messages.map((m) =>
    m.role === "user"
      ? { role: "user", text: m.content }
      : {
          role: "assistant",
          text: m.content,
          cards: m.cards,
          audit: m.audit,
          error: null,
          streaming: false,
        },
  );
}

// onTurnDone：每輪回覆結束或確認下單後呼叫，讓商品牆重新讀取共用的購物車
export default function Chat2Window({
  onTurnDone,
  seller,
}: { onTurnDone?: () => void; seller?: SellerChat } = {}) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const abortRef = useRef<AbortController | null>(null);
  const { user } = useSession();
  const key = user ? storageKey(user.id, Boolean(seller)) : null;
  const [restoring, setRestoring] = useState(true);
  // 讀回舊對話時，已送出的草稿訂單 → 目前狀態文字（確認卡不再顯示「確認下單」）
  const [submitted, setSubmitted] = useState<Record<number, string>>({});
  const sellerRef = useRef(seller);
  useEffect(() => {
    sellerRef.current = seller;
  });

  useEffect(() => () => abortRef.current?.abort(), []);

  // 讀回上次的對話（換登入者時也重新讀）
  useEffect(() => {
    if (user === undefined) return; // 登入狀態還在確認中
    let cancelled = false;
    const saved = key ? localStorage.getItem(key) : null;
    // 沒有存過對話就直接結束讀取；setState 都放在 Promise 回呼裡
    Promise.resolve(saved ? client.chatSession(saved) : null)
      .then((session) => {
        if (cancelled || !session) return;
        const restored = toTurns(session.messages);
        setTurns(restored);
        setSessionId(session.session_id);
        const hasConfirmCard = restored.some(
          (t) => t.role === "assistant" && t.cards.some((c) => c.type === "order_confirm"),
        );
        // 我的訂單不含草稿：列在裡面的就是已經送出過的
        if (hasConfirmCard && !sellerRef.current) {
          client
            .myOrders()
            .then((orders) => {
              if (!cancelled) {
                setSubmitted(Object.fromEntries(orders.map((o) => [o.id, o.status_label])));
              }
            })
            .catch(() => {}); // 讀不到就照舊顯示按鈕，按了由後端判斷
        }
        // AI 報價頁：重新打開最後一張報價
        const last = restored
          .flatMap((t) => (t.role === "assistant" ? t.cards : []))
          .filter((c): c is AdminQuoteCard => c.type === "admin_quote")
          .at(-1);
        if (last) sellerRef.current?.onOpenQuote(last.quote_id);
      })
      .catch((e: unknown) => {
        // 對話不存在或不是自己的（後端回 404）：當作新對話；連線失敗則保留，下次再讀
        if (!cancelled && key && isApiError(e, 404)) localStorage.removeItem(key);
      })
      .finally(() => {
        if (!cancelled) setRestoring(false);
      });
    return () => {
      cancelled = true;
    };
  }, [key, user]);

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
    if (!message || sending || restoring) return;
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
      for await (const ev of client.streamChat(
        message,
        sessionId,
        controller.signal,
        seller?.focusQuoteId,
      )) {
        switch (ev.event) {
          case "text":
            updateLast((t) => ({ text: t.text + ev.data.delta }));
            break;
          case "card":
            // 管理者專用的卡片不會送給顧客（後端已擋），這裡再保險一次
            const sellerOnly = ev.data.card.type === "seller_quote" || ev.data.card.type === "admin_quote";
            if (seller && ev.data.card.type === "admin_quote") {
              const card = ev.data.card;
              updateLast((t) => ({ cards: [...t.cards, card] }));
              seller.onAdminQuote(card);
            } else if (!sellerOnly) {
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
            if (key) localStorage.setItem(key, ev.data.session_id);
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
    if (key) localStorage.removeItem(key);
  }

  // 同一則回覆有兩張以上報價卡時合成一張比較表，放在第一張報價卡的位置
  function renderCards(cards: Card[]) {
    const quotes = cards.filter((c): c is QuoteCardData => c.type === "quote");
    if (quotes.length < 2) return cards.map(renderCard);
    return cards.map((card, i) =>
      card.type !== "quote" ? (
        renderCard(card, i)
      ) : card === quotes[0] ? (
        <QuoteCompareCard key={i} cards={quotes} />
      ) : null,
    );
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
            submittedLabel={submitted[card.draft_order_id] ?? null}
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
      case "admin_quote":
        return seller ? <AdminQuoteChatCard key={key} card={card} onOpen={seller.onOpenQuote} /> : null;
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
          {restoring && <p className="text-center text-sm text-muted-foreground">讀取對話紀錄中…</p>}
          {!restoring && turns.length === 0 && (
            <>
              <AssistantRow>
                <div className={AI_BUBBLE}>
                  <p className="whitespace-pre-wrap">{seller ? SELLER_WELCOME : WELCOME}</p>
                </div>
              </AssistantRow>
              <div className="flex flex-col gap-2 pl-11">
                <p className="text-sm text-muted-foreground">試著問問看：</p>
                <div className="flex flex-wrap gap-2">
                  {(seller ? SELLER_EXAMPLES : EXAMPLES).map((q) => (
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
                  {renderCards(t.cards)}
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
          placeholder={seller ? "輸入商品、價格、重量或要修改的地方…" : "輸入商品名稱、網址或問題…"}
          maxLength={2000}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          disabled={sending || restoring}
        />
        <button
          type="submit"
          className="press flex min-h-11 shrink-0 cursor-pointer items-center gap-2 rounded-md bg-primary px-4 font-medium whitespace-nowrap text-on-primary hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-50"
          disabled={sending || restoring || !input.trim()}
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
