"use client";

import Link from "next/link";
import { CircleCheck, Inbox } from "pulsoicon-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";

import DivisorBanner from "@/components/system2/seller/DivisorBanner";
import {
  AdjustmentDialog,
  ShortageCancelDialog,
  WithdrawAdjustmentDialog,
} from "@/components/system2/seller/ExceptionDialogs";
import { AcceptDialog, CancelOrderDialog, RejectOrderDialog } from "@/components/system2/seller/SellerDialogs";
import SellerOrderCard, { type SellerAction } from "@/components/system2/seller/SellerOrderCard";
import { Loading } from "@/components/system/Guards";
import PageHeader, { ErrorBox } from "@/components/ui/PageHeader";
import { formatTwd } from "@/lib/format";
import { client } from "@/lib/system2-client";
import type { SellerOrder } from "@/lib/system2-domain";
import { useLoad } from "@/lib/use-load";

// 訂單審核頁：只負責接單、退回、取消與查詢，以及採購前的例外（缺貨取消、部分缺貨，docs/11 第 3 節）。
// 收錢（核對訂金、尾款、補款）在付款頁，出貨（物流、實際重量）在物流頁，三頁功能不重疊。
// 每筆訂單能按哪些按鈕仍由後端的 allowed_transitions 決定。
type Tab = "review" | "deposit" | "purchase" | "customer" | "done";

// 處理中的訂單由付款頁與物流頁處理，這頁不列出。
// 「待採購」讓管理者採購前發現缺貨時有地方按；開始採購（物流）仍在物流頁。
function tabOf(o: SellerOrder): Tab | null {
  if (o.status === "cancelled" || o.status === "completed") return "done";
  if (o.status === "pending_review") return "review";
  // 草稿（顧客還沒按確認下單）、退回的訂單、部分缺貨等顧客決定的訂單都在等顧客
  if (o.status === "draft" || o.status === "rejected") return "customer";
  if (o.adjustments.some((a) => a.status === "proposed")) return "customer";
  if (o.status === "confirmed" && o.payment_status !== "deposit_paid") return "deposit";
  if (o.status === "confirmed") return "purchase";
  return null;
}

const TABS: { key: Tab; label: string; empty: string }[] = [
  { key: "review", label: "待審核", empty: "沒有待審核的訂單。" },
  { key: "deposit", label: "待付訂金", empty: "沒有等待付訂金的訂單。" },
  { key: "purchase", label: "待採購", empty: "沒有已付訂金、等待採購的訂單。" },
  { key: "customer", label: "等顧客回覆", empty: "沒有等待顧客回覆的訂單。" },
  { key: "done", label: "已完成", empty: "還沒有完成的訂單。" },
];

const isTab = (value: string | null): value is Tab => TABS.some((t) => t.key === value);

const ACTIONS: SellerAction["kind"][] = [
  "accept",
  "reject",
  "cancel",
  "shortage_cancel",
  "adjust",
  "withdraw_adjustment",
];

type DialogKind = "accept" | "reject" | "cancel" | "shortage_cancel" | "adjust" | "withdraw_adjustment";
type Dialog = { kind: DialogKind; order: SellerOrder } | null;
const DIALOG_KINDS = new Set<string>(ACTIONS);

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
  const [dialog, setDialog] = useState<Dialog>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const all = orders.data ?? [];
  const counts = Object.fromEntries(TABS.map((t) => [t.key, 0])) as Record<Tab, number>;
  for (const o of all) {
    const t = tabOf(o);
    if (t) counts[t] += 1;
  }
  const visible = all.filter((o) => tabOf(o) === tab);

  function switchTab(next: Tab) {
    setTab(next);
    router.replace(`${pathname}?tab=${next}`, { scroll: false });
  }

  function replace(updated: SellerOrder, message: string) {
    orders.setData((prev) => prev?.map((o) => (o.id === updated.id ? updated : o)) ?? prev);
    setDialog(null);
    setNotice(message);
  }

  function handleAction(order: SellerOrder, action: SellerAction) {
    setNotice(null);
    if (DIALOG_KINDS.has(action.kind)) setDialog({ kind: action.kind as DialogKind, order });
  }

  return (
    <div className="flex flex-col gap-4 pb-10">
      <PageHeader
        title="訂單審核"
        description={
          <>
            接單、退回與取消；採購前發現缺貨在「待採購」處理。已付訂金之後的收款在
            <Link href="/seller/payments" className="mx-1 font-medium text-primary underline-offset-4 hover:underline">
              付款
            </Link>
            頁，出貨與實際重量在
            <Link href="/seller/shipments" className="mx-1 font-medium text-primary underline-offset-4 hover:underline">
              物流
            </Link>
            頁。
          </>
        }
        uses={[
          "sellerOrders",
          "divisorStatus",
          "confirmDivisor",
          "reviewPreview",
          "reviewOrder",
          "sellerCancelOrder",
          "exceptionCancel",
          "previewAdjustment",
          "proposeAdjustment",
          "withdrawAdjustment",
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
        aria-label="訂單分類"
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
                selectable={false}
                selected={false}
                onToggleSelect={() => {}}
                actionKinds={ACTIONS}
                onAction={(action) => handleAction(order, action)}
              >
                {order.has_pending_proof && (
                  <p className="rounded-md bg-muted px-3 py-2 text-sm">
                    顧客已上傳匯款證明，請到
                    <Link
                      href="/seller/payments?tab=deposit"
                      className="mx-1 font-medium text-primary underline-offset-4 hover:underline"
                    >
                      付款頁
                    </Link>
                    核對。
                  </p>
                )}
              </SellerOrderCard>
            ))
          )}
        </div>
      )}

      <AcceptDialog
        order={dialog?.kind === "accept" ? dialog.order : null}
        onClose={() => setDialog(null)}
        onDone={(o) => replace(o, `已接單 #${o.id}，成交價已鎖定，已通知顧客付訂金。`)}
      />
      <RejectOrderDialog
        order={dialog?.kind === "reject" ? dialog.order : null}
        onClose={() => setDialog(null)}
        onDone={(o) => replace(o, `已退回 #${o.id}，已通知顧客。`)}
      />
      <CancelOrderDialog
        order={dialog?.kind === "cancel" ? dialog.order : null}
        onClose={() => setDialog(null)}
        onDone={(o) => replace(o, `已取消 #${o.id}，已通知顧客。`)}
      />
      <ShortageCancelDialog
        order={dialog?.kind === "shortage_cancel" ? dialog.order : null}
        onClose={() => setDialog(null)}
        onDone={(o) =>
          replace(
            o,
            o.refund_due_twd > 0
              ? `已取消 #${o.id}，待退款 ${formatTwd(o.refund_due_twd)}，已通知顧客。`
              : `已取消 #${o.id}，已通知顧客。`,
          )
        }
      />
      <AdjustmentDialog
        order={dialog?.kind === "adjust" ? dialog.order : null}
        onClose={() => setDialog(null)}
        onDone={(o) => replace(o, `已把 #${o.id} 的部分缺貨送給顧客決定。`)}
      />
      <WithdrawAdjustmentDialog
        order={dialog?.kind === "withdraw_adjustment" ? dialog.order : null}
        onClose={() => setDialog(null)}
        onDone={(o) => replace(o, `已撤回 #${o.id} 的部分缺貨修改，已通知顧客。`)}
      />
    </div>
  );
}
