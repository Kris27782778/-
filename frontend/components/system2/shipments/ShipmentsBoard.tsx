"use client";

import { CircleCheck, Inbox } from "pulsoicon-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";

import { UnclaimedDialog } from "@/components/system2/seller/ExceptionDialogs";
import { ProgressDialog } from "@/components/system2/seller/SellerDialogs";
import SellerOrderCard, {
  type SellerAction,
} from "@/components/system2/seller/SellerOrderCard";
import BatchesPanel, {
  JoinBatchDialog,
} from "@/components/system2/shipments/BatchesPanel";
import OrderWeights from "@/components/system2/shipments/OrderWeights";
import WeightDialog from "@/components/system2/shipments/WeightDialog";
import { Loading } from "@/components/system/Guards";
import PageHeader, { ErrorBox } from "@/components/ui/PageHeader";
import { logisticsLabel } from "@/lib/labels";
import { client } from "@/lib/system2-client";
import type { SellerOrder, SellerOrderLine } from "@/lib/system2-domain";
import { LOGISTICS_FLOW, type LogisticsStatus } from "@/lib/system2-types";
import { useLoad } from "@/lib/use-load";

// 物流頁（docs/10 第 4.2 節）：依物流狀態分組列出已付訂金、處理中的訂單。
// 只是換個角度列出訂單，規則都在後端：能改成哪些物流（allowed_logistics）、
// 能不能記錄重量（can_record_weight）、寄 7-ELEVEN 前要先處理的補款（surcharge_blockers）。
const inShipping = (o: SellerOrder) =>
  o.status === "processing" ||
  (o.status === "confirmed" && o.payment_status === "deposit_paid");

// 未取貨退回（docs/11 第 3.4 節）：已到取貨門市、尾款未入帳的訂單才會有這個按鈕
const ACTIONS: SellerAction["kind"][] = ["advance", "mark_unclaimed"];

// 總覽「運送中」的範圍：已採購到打包中（和後端 dashboard_service 的 in_transit 相同）
const IN_TRANSIT = LOGISTICS_FLOW.slice(
  LOGISTICS_FLOW.indexOf("purchased"),
  LOGISTICS_FLOW.indexOf("shipped_711"),
);

const loadOrders = () => client.sellerOrders();
const loadBatches = () => client.batches();

// 「集運批次」分頁（docs/11 第 4 節）和物流狀態分頁並列
type Tab = LogisticsStatus | "batches";

export default function ShipmentsBoard() {
  const orders = useLoad(loadOrders);
  const batches = useLoad(loadBatches);
  const router = useRouter();
  const pathname = usePathname();
  // 分頁記在網址（?tab=物流狀態），總覽的卡片可以直接打開
  const requested = useSearchParams().get("tab");
  const [tab, setTab] = useState<Tab | null>(
    requested === "batches"
      ? "batches"
      : (LOGISTICS_FLOW.find((s) => s === requested) ?? null),
  );
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [target, setTarget] = useState<LogisticsStatus | "">("");
  const [advance, setAdvance] = useState<{
    to: LogisticsStatus;
    orders: SellerOrder[];
  } | null>(null);
  const [weighing, setWeighing] = useState<{
    order: SellerOrder;
    item: SellerOrderLine;
  } | null>(null);
  const [unclaimed, setUnclaimed] = useState<SellerOrder | null>(null);
  const [joining, setJoining] = useState<SellerOrder[]>([]);
  const [notice, setNotice] = useState<string | null>(null);

  const shipping = (orders.data ?? []).filter(inShipping);
  const counts = new Map<LogisticsStatus, number>();
  for (const o of shipping)
    counts.set(o.logistics_status, (counts.get(o.logistics_status) ?? 0) + 1);
  // 預設打開第一個有訂單的狀態；?tab=in_transit（總覽的「運送中」）打開運送中範圍內第一個有訂單的狀態
  const range = requested === "in_transit" ? IN_TRANSIT : LOGISTICS_FLOW;
  const active: Tab = tab ?? range.find((s) => counts.has(s)) ?? range[0];
  const visible = shipping.filter((o) => o.logistics_status === active);
  const selectable = visible.filter(
    (o) => o.allowed_logistics.length > 0 || o.can_join_batch,
  );
  const openBatches = (batches.data ?? []).filter((b) => b.status === "open");
  const unsettled = (batches.data ?? []).filter(
    (b) => b.status !== "settled",
  ).length;
  const selectedOrders = visible.filter((o) => selected.has(o.id));
  // 每一筆都能加入批次（後端 can_join_batch）才出現「加入集運批次」
  const canJoin =
    selectedOrders.length > 0 && selectedOrders.every((o) => o.can_join_batch);
  // 批次只能選每一筆都允許的物流狀態；同一分頁的訂單目前狀態相同，通常選項也相同
  const commonTargets = LOGISTICS_FLOW.filter(
    (s) =>
      selectedOrders.length > 0 &&
      selectedOrders.every((o) => o.allowed_logistics.includes(s)),
  );

  function switchTab(next: Tab) {
    setTab(next);
    setSelected(new Set());
    setTarget("");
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
    setTarget("");
    setAdvance(null);
    setWeighing(null);
    setUnclaimed(null);
    setJoining([]);
    setNotice(message);
  }

  // 批次變了：訂單的物流與 can_* 也跟著變，兩份都重新讀
  function reloadAll(message: string) {
    setSelected(new Set());
    setJoining([]);
    setNotice(message);
    orders.reload();
    batches.reload();
  }

  return (
    <div className="flex flex-col gap-4 pb-10">
      <PageHeader
        title="物流"
        description="已付訂金的訂單依物流狀態分組。韓國倉收貨後記錄實際重量；可以勾選多筆一起更新，任何一筆不能更新時整批都不改。"
        uses={[
          "sellerOrders",
          "updateLogistics",
          "batchUpdateLogistics",
          "markUnclaimed",
          "surchargePreview",
          "recordActualWeight",
          "batches",
          "createBatch",
          "addToBatch",
          "removeFromBatch",
          "deleteBatch",
          "shipBatch",
          "settlementPreview",
          "settleBatch",
          "correctSettlement",
        ]}
      />

      <div
        role="tablist"
        aria-label="依物流狀態分組的訂單"
        className="-mx-4 flex gap-1 overflow-x-auto px-4 pb-1 sm:mx-0 sm:flex-wrap sm:px-0"
      >
        {LOGISTICS_FLOW.map((s) => {
          const isActive = s === active;
          const count = counts.get(s) ?? 0;
          return (
            <button
              key={s}
              type="button"
              role="tab"
              aria-selected={isActive}
              onClick={() => switchTab(s)}
              className={`press flex min-h-11 shrink-0 cursor-pointer items-center gap-1.5 rounded-md px-3 text-sm font-medium whitespace-nowrap ${
                isActive
                  ? "bg-primary-soft text-primary"
                  : count > 0
                    ? "text-foreground hover:bg-muted"
                    : "text-muted-foreground hover:bg-muted"
              }`}
            >
              {logisticsLabel(s)}
              {count > 0 && (
                <span
                  className={`min-w-5 rounded-full px-1.5 text-center text-xs tabular-nums ${
                    isActive
                      ? "bg-primary text-on-primary"
                      : "bg-muted text-muted-foreground"
                  }`}
                >
                  {count}
                </span>
              )}
            </button>
          );
        })}
        <button
          type="button"
          role="tab"
          aria-selected={active === "batches"}
          onClick={() => switchTab("batches")}
          className={`press flex min-h-11 shrink-0 cursor-pointer items-center gap-1.5 rounded-md px-3 text-sm font-medium whitespace-nowrap ${
            active === "batches"
              ? "bg-primary-soft text-primary"
              : "text-foreground hover:bg-muted"
          }`}
        >
          集運批次
          {unsettled > 0 && (
            <span
              className={`min-w-5 rounded-full px-1.5 text-center text-xs tabular-nums ${
                active === "batches"
                  ? "bg-primary text-on-primary"
                  : "bg-muted text-muted-foreground"
              }`}
            >
              {unsettled}
            </span>
          )}
        </button>
      </div>

      {notice && (
        <p
          role="status"
          className="animate-enter flex items-center gap-2 rounded-md bg-success-soft px-4 py-2.5 text-sm text-success"
        >
          <CircleCheck
            size={18}
            strokeWidth={1.75}
            aria-hidden
            autoAnimated={false}
            play
          />
          {notice}
        </p>
      )}

      {active !== "batches" && selectable.length > 0 && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg bg-muted/60 px-4 py-2.5 text-sm">
          <label className="flex min-h-11 cursor-pointer items-center gap-2">
            <input
              type="checkbox"
              aria-label="全選這個分頁的訂單"
              checked={selectable.every((o) => selected.has(o.id))}
              onChange={(e) =>
                setSelected(
                  e.target.checked
                    ? new Set(selectable.map((o) => o.id))
                    : new Set(),
                )
              }
              className="size-5 cursor-pointer accent-primary"
            />
            全選
          </label>
          <span className="text-muted-foreground" aria-live="polite">
            已選 {selectedOrders.length} 筆
          </span>
          {selectedOrders.length > 0 && (
            <span className="ml-auto flex flex-wrap items-center gap-2">
              {canJoin && (
                <button
                  type="button"
                  onClick={() => {
                    setNotice(null);
                    setJoining(selectedOrders);
                  }}
                  className="press min-h-11 cursor-pointer rounded-md border border-border-strong bg-card px-4 font-medium whitespace-nowrap hover:bg-muted"
                >
                  加入集運批次
                </button>
              )}
              {commonTargets.length > 0 ? (
                <>
                  <select
                    value={target}
                    onChange={(e) =>
                      setTarget(e.target.value as LogisticsStatus | "")
                    }
                    aria-label="批次更新到的物流狀態"
                    className="min-h-11 cursor-pointer rounded-md border border-border-strong bg-card px-2 text-sm"
                  >
                    <option value="">選擇物流狀態…</option>
                    {commonTargets.map((s) => (
                      <option key={s} value={s}>
                        {logisticsLabel(s)}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    disabled={!target}
                    onClick={() => {
                      if (!target) return;
                      setNotice(null);
                      setAdvance({ to: target, orders: selectedOrders });
                    }}
                    className="press min-h-11 cursor-pointer rounded-md bg-primary px-4 font-medium whitespace-nowrap text-on-primary hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {selectedOrders.length} 筆一起更新
                  </button>
                </>
              ) : canJoin ? null : (
                <span className="text-warning">
                  選到的訂單沒有共同可以更新的物流狀態，請分開更新。
                </span>
              )}
            </span>
          )}
        </div>
      )}

      {orders.error && (
        <ErrorBox message={orders.error} onRetry={orders.reload} />
      )}
      {orders.loading && <Loading />}

      {active === "batches" && (
        <div role="tabpanel" aria-label="集運批次">
          {batches.error && (
            <ErrorBox message={batches.error} onRetry={batches.reload} />
          )}
          {batches.loading && <Loading />}
          {batches.data && (
            <BatchesPanel
              batches={batches.data}
              onChange={() => {
                orders.reload();
                batches.reload();
              }}
              onNotice={setNotice}
            />
          )}
        </div>
      )}

      {active !== "batches" && orders.data && (
        <div
          role="tabpanel"
          aria-label={logisticsLabel(active)}
          className="flex flex-col gap-3"
        >
          {visible.length === 0 ? (
            <p className="flex flex-col items-center gap-2 rounded-lg border border-dashed border-border-strong px-4 py-12 text-muted-foreground">
              <Inbox size={28} strokeWidth={1.5} aria-hidden />
              沒有「{logisticsLabel(active)}」的訂單。
            </p>
          ) : (
            visible.map((order) => (
              <SellerOrderCard
                key={order.id}
                order={order}
                selectable={
                  order.allowed_logistics.length > 0 || order.can_join_batch
                }
                selected={selected.has(order.id)}
                onToggleSelect={() => toggle(order.id)}
                actionKinds={ACTIONS}
                onAction={(action) => {
                  setNotice(null);
                  if (action.kind === "advance")
                    setAdvance({ to: action.to, orders: [order] });
                  else if (action.kind === "mark_unclaimed")
                    setUnclaimed(order);
                }}
              >
                <OrderWeights
                  order={order}
                  onRecord={(item) => {
                    setNotice(null);
                    setWeighing({ order, item });
                  }}
                />
              </SellerOrderCard>
            ))
          )}
        </div>
      )}

      <ProgressDialog
        orders={advance?.orders ?? []}
        kind={advance ? "advance" : null}
        to={advance?.to ?? null}
        onClose={() => setAdvance(null)}
        onDone={(updated) =>
          replace(
            updated,
            `已更新 ${updated.length} 筆訂單的物流，已通知顧客。`,
          )
        }
      />
      <JoinBatchDialog
        orders={joining}
        openBatches={openBatches}
        onClose={() => setJoining([])}
        onDone={(b) =>
          reloadAll(
            `已加入集運批次 #${b.id}（共 ${b.orders.length} 筆），物流改成「等待集運」。到「集運批次」分頁寄出。`,
          )
        }
      />
      <UnclaimedDialog
        order={unclaimed}
        onClose={() => setUnclaimed(null)}
        onDone={(o) =>
          replace(
            [o],
            `已把 #${o.id} 標記為未取貨退回，訂單取消、訂金不退，已通知顧客。`,
          )
        }
      />
      <WeightDialog
        target={weighing}
        onClose={() => setWeighing(null)}
        onDone={(o) => {
          const proposed = o.charges.some((c) => c.status === "proposed");
          replace(
            [o],
            proposed
              ? `已記錄 #${o.id} 的實際重量，產生建議補款，請到付款頁確認或不收。`
              : `已記錄 #${o.id} 的實際重量。`,
          );
        }}
      />
    </div>
  );
}
