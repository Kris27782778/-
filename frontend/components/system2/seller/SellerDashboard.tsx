"use client";

import { CircleCheck, Inbox } from "pulsoicon-react";
import { useMemo, useState } from "react";

import DivisorBanner from "@/components/system2/seller/DivisorBanner";
import {
  AcceptDialog,
  ActionConfirmDialog,
  RejectDialog,
} from "@/components/system2/seller/SellerDialogs";
import SellerOrderCard, { actionLabel } from "@/components/system2/seller/SellerOrderCard";
import type { OrderStatus } from "@/lib/system2-types";
import type {
  DivisorStatus,
  NextAction,
  PricePreview,
  SellerAction,
  SellerOrderRow,
} from "@/lib/system2-seller-types";

// 後台需要的 API。預覽頁傳入模擬版本，B 的 API 完成後換成真的呼叫即可，畫面不用改。
export type SellerApi = {
  applyAction: (
    order: SellerOrderRow,
    action: SellerAction,
    extra?: { reason?: string; price_twd?: number },
  ) => Promise<SellerOrderRow>;
  previewPrice: (order: SellerOrderRow, price: number) => Promise<PricePreview>;
  confirmDivisor: (value: string) => Promise<DivisorStatus>;
};

const TABS: { key: NextAction; label: string; empty: string }[] = [
  { key: "review", label: "待審核", empty: "沒有待審核的訂單。" },
  { key: "await_deposit", label: "待收訂金", empty: "沒有等待付訂金的訂單。" },
  { key: "to_purchase", label: "待採購", empty: "沒有要去韓國下單的訂單。" },
  { key: "in_transit", label: "運送中", empty: "沒有運送中的訂單。" },
  { key: "await_balance", label: "待收尾款", empty: "沒有等待付尾款的訂單。" },
  { key: "await_customer", label: "等顧客回覆", empty: "沒有等待顧客回覆的訂單。" },
  { key: "done", label: "已完成", empty: "還沒有完成的訂單。" },
];

type PendingAction = { action: SellerAction; orderIds: number[] } | null;

const advanceTarget = (o: SellerOrderRow): OrderStatus | null => {
  const a = o.available_actions.find((x) => x.kind === "advance");
  return a?.kind === "advance" ? a.to : null;
};

export default function SellerDashboard({
  initialOrders,
  initialDivisor,
  api,
}: {
  initialOrders: SellerOrderRow[];
  initialDivisor: DivisorStatus;
  api: SellerApi;
}) {
  const [orders, setOrders] = useState(initialOrders);
  const [divisor, setDivisor] = useState(initialDivisor);
  const [tab, setTab] = useState<NextAction>("review");
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [accepting, setAccepting] = useState<SellerOrderRow | null>(null);
  const [rejecting, setRejecting] = useState<SellerOrderRow | null>(null);
  const [pending, setPending] = useState<PendingAction>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const counts = useMemo(() => {
    const c = {} as Record<NextAction, number>;
    for (const t of TABS) c[t.key] = 0;
    for (const o of orders) c[o.next_action] += 1;
    return c;
  }, [orders]);

  const visible = orders.filter((o) => o.next_action === tab);
  const selectableIds = visible.filter((o) => advanceTarget(o) !== null).map((o) => o.id);
  const selectedOrders = visible.filter((o) => selected.has(o.id));

  // 多筆一起更新時，只能選「下一步相同」的訂單，例如都要更新為「已寄往臺灣」
  const bulkTargets = [...new Set(selectedOrders.map(advanceTarget))];
  const bulkTarget = bulkTargets.length === 1 ? bulkTargets[0] : null;

  function switchTab(next: NextAction) {
    setTab(next);
    setSelected(new Set());
  }

  function toggle(id: number) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function replace(updated: SellerOrderRow[]) {
    const byId = new Map(updated.map((o) => [o.id, o]));
    setOrders((prev) => prev.map((o) => byId.get(o.id) ?? o));
    setSelected(new Set());
  }

  function handleAction(order: SellerOrderRow, action: SellerAction) {
    setNotice(null);
    if (action.kind === "accept") setAccepting(order);
    else if (action.kind === "reject") setRejecting(order);
    else setPending({ action, orderIds: [order.id] });
  }

  const pendingOrders = pending ? orders.filter((o) => pending.orderIds.includes(o.id)) : [];

  return (
    <div className="flex flex-col gap-4">
      <DivisorBanner
        status={divisor}
        onConfirm={async (value) => setDivisor(await api.confirmDivisor(value))}
      />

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
                    setPending({
                      action: { kind: "advance", to: bulkTarget },
                      orderIds: selectedOrders.map((o) => o.id),
                    });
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

      <div
        role="tabpanel"
        aria-label={TABS.find((t) => t.key === tab)?.label}
        className="flex flex-col gap-3"
      >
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

      <AcceptDialog
        order={accepting}
        onClose={() => setAccepting(null)}
        onPreview={api.previewPrice}
        onConfirm={async (order, price) => {
          replace([await api.applyAction(order, { kind: "accept" }, { price_twd: price })]);
          setAccepting(null);
          setNotice(`已接單 #${order.id}，成交價已鎖定，已通知顧客付訂金。`);
        }}
      />

      <RejectDialog
        order={rejecting}
        onClose={() => setRejecting(null)}
        onConfirm={async (order, reason) => {
          replace([await api.applyAction(order, { kind: "reject" }, { reason })]);
          setRejecting(null);
          setNotice(`已退回 #${order.id}，已通知顧客。`);
        }}
      />

      <ActionConfirmDialog
        orders={pendingOrders}
        action={pending?.action ?? null}
        onClose={() => setPending(null)}
        onConfirm={async () => {
          if (!pending) return;
          const updated = await Promise.all(
            pendingOrders.map((o) => api.applyAction(o, pending.action)),
          );
          replace(updated);
          setPending(null);
          setNotice(`已完成 ${updated.length} 筆：${actionLabel(pending.action)}，已通知顧客。`);
        }}
      />
    </div>
  );
}
