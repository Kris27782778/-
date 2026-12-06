"use client";

import { CircleCheck, Inbox } from "pulsoicon-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";

import DivisorBanner from "@/components/system2/seller/DivisorBanner";
import {
  AcceptDialog,
  CancelOrderDialog,
  ProgressDialog,
  ProofReviewDialog,
  RejectOrderDialog,
} from "@/components/system2/seller/SellerDialogs";
import SellerOrderCard, {
  actionLabel,
  advanceTarget,
  type SellerAction,
} from "@/components/system2/seller/SellerOrderCard";
import { Loading } from "@/components/system/Guards";
import PageHeader, { ErrorBox } from "@/components/ui/PageHeader";
import { client } from "@/lib/system2-client";
import type { SellerOrder } from "@/lib/system2-domain";
import { LOGISTICS_FLOW, type LogisticsStatus } from "@/lib/system2-types";
import { useLoad } from "@/lib/use-load";

// 後台分頁：依「管理者下一步要做什麼」把訂單分組。只是分頁顯示，
// 每筆訂單能按哪些按鈕仍由後端的 allowed_transitions／allowed_logistics 決定。
type Tab = "review" | "deposit" | "purchase" | "transit" | "balance" | "customer" | "done";

// 7-ELEVEN 寄出以後算「取貨與尾款」
const PICKUP_FROM = LOGISTICS_FLOW.indexOf("shipped_711");

function tabOf(o: SellerOrder): Tab {
  if (o.status === "cancelled" || o.status === "completed") return "done";
  if (o.status === "pending_review") return "review";
  // 草稿（顧客還沒按確認下單）與退回的訂單都在等顧客
  if (o.status === "draft" || o.status === "rejected") return "customer";
  if (o.status === "confirmed") return o.payment_status === "deposit_paid" ? "purchase" : "deposit";
  return LOGISTICS_FLOW.indexOf(o.logistics_status) >= PICKUP_FROM ? "balance" : "transit";
}

const TABS: { key: Tab; label: string; empty: string }[] = [
  { key: "review", label: "待審核", empty: "沒有待審核的訂單。" },
  { key: "deposit", label: "待收訂金", empty: "沒有等待付訂金的訂單。" },
  { key: "purchase", label: "待採購", empty: "沒有要去韓國下單的訂單。" },
  { key: "transit", label: "運送中", empty: "沒有運送中的訂單。" },
  { key: "balance", label: "取貨與尾款", empty: "沒有等待取貨或尾款入帳的訂單。" },
  { key: "customer", label: "等顧客回覆", empty: "沒有等待顧客回覆的訂單。" },
  { key: "done", label: "已完成", empty: "還沒有完成的訂單。" },
];

const isTab = (value: string | null): value is Tab => TABS.some((t) => t.key === value);

type Dialog =
  | { kind: "accept" | "reject" | "cancel" | "review_proof"; order: SellerOrder }
  | { kind: "advance"; to: LogisticsStatus; orders: SellerOrder[] }
  | { kind: "record_balance" | "complete"; orders: SellerOrder[] }
  | null;

const loadOrders = () => client.sellerOrders();
const loadDivisor = () => client.divisorStatus();

export default function SellerDashboard() {
  const orders = useLoad(loadOrders);
  const divisor = useLoad(loadDivisor);
  const router = useRouter();
  const pathname = usePathname();
  // 分頁記在網址（?tab=），總覽的卡片可以直接打開對應分頁，重新整理也留在同一頁
  const requested = useSearchParams().get("tab");
  const [tab, setTab] = useState<Tab>(isTab(requested) ? requested : "review");
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [dialog, setDialog] = useState<Dialog>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const all = orders.data ?? [];
  const counts = Object.fromEntries(TABS.map((t) => [t.key, 0])) as Record<Tab, number>;
  for (const o of all) counts[tabOf(o)] += 1;

  const visible = all.filter((o) => tabOf(o) === tab);
  const selectableIds = visible.filter((o) => advanceTarget(o) !== null).map((o) => o.id);
  const selectedOrders = visible.filter((o) => selected.has(o.id));
  // 多筆一起更新時，只能選「下一步相同」的訂單，例如都要更新為「已寄往台灣」
  const bulkTargets = [...new Set(selectedOrders.map(advanceTarget))];
  const bulkTarget = bulkTargets.length === 1 ? bulkTargets[0] : null;

  function switchTab(next: Tab) {
    setTab(next);
    setSelected(new Set());
    router.replace(`${pathname}?tab=${next}`, { scroll: false });
  }

  function toggle(id: number) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function replace(updated: SellerOrder[], message: string) {
    const byId = new Map(updated.map((o) => [o.id, o]));
    orders.setData((prev) => prev?.map((o) => byId.get(o.id) ?? o) ?? prev);
    setSelected(new Set());
    setDialog(null);
    setNotice(message);
  }

  function handleAction(order: SellerOrder, action: SellerAction) {
    setNotice(null);
    if (action.kind === "advance") setDialog({ kind: "advance", to: action.to, orders: [order] });
    else if (action.kind === "record_balance" || action.kind === "complete")
      setDialog({ kind: action.kind, orders: [order] });
    else setDialog({ kind: action.kind, order });
  }

  const single = dialog && "order" in dialog ? dialog : null;
  const multi = dialog && "orders" in dialog ? dialog : null;

  return (
    <div className="flex flex-col gap-4 pb-10">
      <PageHeader
        title="訂單審核"
        uses={[
          "sellerOrders",
          "divisorStatus",
          "confirmDivisor",
          "reviewPreview",
          "reviewOrder",
          "updateLogistics",
          "completeOrder",
          "recordBalance",
          "approveProof",
          "rejectProof",
        ]}
      />

      {divisor.data && (
        <DivisorBanner
          status={divisor.data}
          onConfirm={async (body) => {
            const latest = await client.confirmDivisor(body);
            divisor.setData({ latest, confirmed_today: true });
          }}
        />
      )}

      <div
        role="tablist"
        aria-label="依下一步分類的訂單"
        className="-mx-4 flex gap-1 overflow-x-auto px-4 pb-1 sm:mx-0 sm:flex-wrap sm:px-0"
      >
        {TABS.map((t) => {
          const active = t.key === tab;
          const count = counts[t.key];
          return (
            <button
              key={t.key}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => switchTab(t.key)}
              className={`press flex min-h-11 shrink-0 cursor-pointer items-center gap-1.5 rounded-md px-3 text-sm font-medium whitespace-nowrap ${
                active ? "bg-primary-soft text-primary" : "text-foreground hover:bg-muted"
              }`}
            >
              {t.label}
              {count > 0 && (
                <span
                  className={`min-w-5 rounded-full px-1.5 text-center text-xs tabular-nums ${
                    active ? "bg-primary text-on-primary" : "bg-muted text-muted-foreground"
                  }`}
                >
                  {count}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {notice && (
        <p
          role="status"
          className="animate-enter flex items-center gap-2 rounded-md bg-success-soft px-4 py-2.5 text-sm text-success"
        >
          <CircleCheck size={18} strokeWidth={1.75} aria-hidden autoAnimated={false} play />
          {notice}
        </p>
      )}

      {selectableIds.length > 1 && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg bg-muted/60 px-4 py-2.5 text-sm">
          <label className="flex min-h-11 cursor-pointer items-center gap-2">
            <input
              type="checkbox"
              aria-label="全選這個分頁的訂單"
              checked={selectableIds.every((id) => selected.has(id))}
              onChange={(e) => setSelected(e.target.checked ? new Set(selectableIds) : new Set())}
              className="size-5 cursor-pointer accent-primary"
            />
            全選
          </label>
          <span className="text-muted-foreground" aria-live="polite">
            已選 {selectedOrders.length} 筆
          </span>
          {selectedOrders.length > 0 && (
            <span className="ml-auto flex flex-wrap items-center gap-2">
              {bulkTarget ? (
                <button
                  type="button"
                  onClick={() => {
                    setNotice(null);
                    setDialog({ kind: "advance", to: bulkTarget, orders: selectedOrders });
                  }}
                  className="press min-h-11 cursor-pointer rounded-md bg-primary px-4 font-medium whitespace-nowrap text-on-primary hover:bg-primary-hover"
                >
                  {selectedOrders.length} 筆一起{actionLabel({ kind: "advance", to: bulkTarget })}
                </button>
              ) : (
                <span className="text-warning">選到的訂單下一步不同，請分開更新。</span>
              )}
            </span>
          )}
        </div>
      )}

      {orders.error && <ErrorBox message={orders.error} onRetry={orders.reload} />}
      {orders.loading && <Loading />}

      {orders.data && (
        <div role="tabpanel" aria-label={TABS.find((t) => t.key === tab)?.label} className="flex flex-col gap-3">
          {visible.length === 0 ? (
            <p className="flex flex-col items-center gap-2 rounded-lg border border-dashed border-border-strong px-4 py-12 text-muted-foreground">
              <Inbox size={28} strokeWidth={1.5} aria-hidden />
              {TABS.find((t) => t.key === tab)?.empty}
            </p>
          ) : (
            visible.map((order) => (
              <SellerOrderCard
                key={order.id}
                order={order}
                selectable={selectableIds.length > 1 && advanceTarget(order) !== null}
                selected={selected.has(order.id)}
                onToggleSelect={() => toggle(order.id)}
                onAction={(action) => handleAction(order, action)}
              />
            ))
          )}
        </div>
      )}

      <AcceptDialog
        order={single?.kind === "accept" ? single.order : null}
        onClose={() => setDialog(null)}
        onDone={(o) => replace([o], `已接單 #${o.id}，成交價已鎖定，已通知顧客付訂金。`)}
      />
      <RejectOrderDialog
        order={single?.kind === "reject" ? single.order : null}
        onClose={() => setDialog(null)}
        onDone={(o) => replace([o], `已退回 #${o.id}，已通知顧客。`)}
      />
      <CancelOrderDialog
        order={single?.kind === "cancel" ? single.order : null}
        onClose={() => setDialog(null)}
        onDone={(o) => replace([o], `已取消 #${o.id}，已通知顧客。`)}
      />
      <ProofReviewDialog
        key={single?.kind === "review_proof" ? single.order.id : "closed"}
        order={single?.kind === "review_proof" ? single.order : null}
        onClose={() => setDialog(null)}
        onDone={() => {
          // 核對後付款狀態與可用按鈕都會變，重新讀一次最準
          setDialog(null);
          setNotice("已處理匯款證明，已通知顧客。");
          orders.reload();
        }}
      />
      <ProgressDialog
        orders={multi?.orders ?? []}
        kind={multi?.kind ?? null}
        to={multi?.kind === "advance" ? multi.to : null}
        onClose={() => setDialog(null)}
        onDone={(updated) =>
          replace(
            updated,
            multi?.kind === "record_balance"
              ? `已登記尾款入帳，訂單已付清，已通知顧客。`
              : multi?.kind === "complete"
                ? `訂單已完成，已通知顧客。`
                : `已更新 ${updated.length} 筆訂單的物流，已通知顧客。`,
          )
        }
      />
    </div>
  );
}
