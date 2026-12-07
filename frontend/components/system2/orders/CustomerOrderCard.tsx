"use client";

import { ChevronDown, Hourglass, MessageSquareWarning, RotateCcw, Scale, X } from "pulsoicon-react";
import { useState } from "react";

import CardItems from "@/components/system2/cards/CardItems";
import OrderTimeline from "@/components/system2/cards/OrderTimeline";
import PaymentSummary from "@/components/system2/cards/PaymentSummary";
import PaymentProofForm from "@/components/system2/orders/PaymentProofForm";
import Badge from "@/components/ui/Badge";
import ConfirmDialog from "@/components/ui/ConfirmDialog";
import { formatDateTime, formatTwd } from "@/lib/format";
import { logisticsTone, paymentTone, statusTone } from "@/lib/labels";
import { client } from "@/lib/system2-client";
import type { CustomerOrder, PaymentInfo } from "@/lib/system2-domain";

const grams = new Intl.NumberFormat("zh-TW");

// 顧客的一筆訂單。按鈕只依後端給的 can_* 欄位顯示，前端不判斷流程。
export default function CustomerOrderCard({
  order,
  paymentInfo,
  onChange,
  onReload,
}: {
  order: CustomerOrder;
  paymentInfo: PaymentInfo | null;
  onChange: (order: CustomerOrder) => void;
  onReload: () => void;
}) {
  const { card } = order;
  const [dialog, setDialog] = useState<"reconfirm" | "cancel" | null>(null);
  const [showTimeline, setShowTimeline] = useState(false);
  const proof = order.latest_proof;

  return (
    <article
      aria-label={`訂單 ${order.id}`}
      className="flex flex-col overflow-hidden rounded-lg border border-border bg-card shadow-sm"
    >
      <header className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-border px-4 py-3">
        <h2 className="font-serif text-base font-bold tabular-nums">訂單 #{order.id}</h2>
        <span className="flex flex-wrap gap-1.5">
          <Badge tone={statusTone(order.status)} withIcon>
            {order.status_label}
          </Badge>
          <Badge tone={paymentTone(order.payment_status)}>{order.payment_label}</Badge>
          {order.status === "processing" && (
            <Badge tone={logisticsTone(order.logistics_status)}>{order.logistics_label}</Badge>
          )}
        </span>
        <span className="ml-auto text-xs text-muted-foreground tabular-nums">
          更新於 {formatDateTime(order.updated_at)}
        </span>
      </header>

      <div className="grid gap-5 px-4 py-4 md:grid-cols-[1fr_16rem]">
        <div className="flex flex-col gap-4">
          <CardItems items={card.items} />

          {order.charges.map((charge) => (
            <p
              key={charge.id}
              className={`flex items-start gap-2 rounded-md px-3 py-2.5 text-sm ${
                charge.status === "confirmed" ? "bg-warning-soft text-warning" : "bg-muted text-muted-foreground"
              }`}
            >
              <Scale size={18} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0" />
              <span>
                <span className="font-bold">{charge.item_name}</span> 韓國倉實際重量{" "}
                {grams.format(charge.actual_weight_g)} g，約定門檻 {grams.format(charge.threshold_g)} g（超出{" "}
                {grams.format(charge.excess_g)} g）。
                {charge.status === "confirmed"
                  ? `依下單時同意的條件補收運費 ${formatTwd(charge.amount_twd)}，取貨時和尾款一起付。`
                  : "這次不收超重補款。"}
              </span>
            </p>
          ))}

          {order.reject_reason && (
            <div className="flex flex-col gap-3 rounded-md border border-danger/25 bg-danger-soft px-3 py-3 text-sm">
              <p className="flex items-start gap-2 text-danger">
                <MessageSquareWarning size={18} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0" />
                <span>
                  <span className="font-bold">管理者退回：</span>
                  {order.reject_reason}
                </span>
              </p>
              {order.can_reconfirm && (
                <p className="text-foreground">上面是修正後的內容與金額，確認沒問題請按「重新確認」，不想買了可以取消。</p>
              )}
            </div>
          )}

          {proof?.status === "rejected" && order.can_upload_proof && (
            <p className="flex items-start gap-2 rounded-md bg-warning-soft px-3 py-2.5 text-sm text-warning">
              <MessageSquareWarning size={18} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0" />
              <span>
                上次的匯款證明（{formatTwd(proof.amount_twd)}）被退回：{proof.reject_reason}。請重新上傳。
              </span>
            </p>
          )}

          {order.has_pending_proof && proof && (
            <p className="flex items-start gap-2 rounded-md bg-info-soft px-3 py-2.5 text-sm text-info">
              <Hourglass size={18} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0" />
              已上傳匯款證明（{formatTwd(proof.amount_twd)}，帳號末五碼 {proof.account_last5}），等待管理者核對。
            </p>
          )}

          {order.can_upload_proof && (
            <PaymentProofForm
              orderId={order.id}
              depositTwd={card.payment.deposit_twd}
              paymentInfo={paymentInfo}
              onUploaded={onReload}
            />
          )}

          <button
            type="button"
            onClick={() => setShowTimeline((v) => !v)}
            aria-expanded={showTimeline}
            className="press flex min-h-11 w-fit cursor-pointer items-center gap-1.5 rounded-md px-2 text-sm font-medium text-secondary-text hover:bg-muted md:hidden"
          >
            <ChevronDown
              size={16}
              strokeWidth={1.75}
              aria-hidden
              className={`transition-transform duration-200 ${showTimeline ? "rotate-180" : ""}`}
            />
            {showTimeline ? "收起進度" : "查看進度"}
          </button>
        </div>

        <aside className="flex flex-col gap-4">
          <PaymentSummary payment={card.payment} />
          <div className={`${showTimeline ? "block" : "hidden"} border-t border-border pt-4 md:block`}>
            <OrderTimeline status={card.status} logisticsStatus={card.logistics_status} history={card.history} />
          </div>
        </aside>
      </div>

      {(order.can_reconfirm || order.can_cancel) && (
        <footer className="flex flex-wrap justify-end gap-2 border-t border-border bg-background/60 px-4 py-3">
          {order.can_cancel && (
            <button
              type="button"
              onClick={() => setDialog("cancel")}
              className="press flex min-h-11 cursor-pointer items-center gap-1.5 rounded-md border border-border-strong bg-card px-4 text-sm font-medium hover:bg-muted"
            >
              <X size={18} strokeWidth={1.75} aria-hidden />
              取消訂單
            </button>
          )}
          {order.can_reconfirm && (
            <button
              type="button"
              onClick={() => setDialog("reconfirm")}
              className="press flex min-h-11 cursor-pointer items-center gap-1.5 rounded-md bg-primary px-4 text-sm font-medium text-on-primary hover:bg-primary-hover"
            >
              <RotateCcw size={18} strokeWidth={1.75} aria-hidden />
              重新確認
            </button>
          )}
        </footer>
      )}

      <ConfirmDialog
        open={dialog === "reconfirm"}
        title={`重新確認訂單 #${order.id}`}
        confirmLabel="重新確認"
        onClose={() => setDialog(null)}
        onConfirm={async () => {
          onChange(await client.reconfirmOrder(order.id));
          setDialog(null);
        }}
      >
        <p>
          確認修正後的內容，預估金額 <span className="font-bold tabular-nums">{formatTwd(card.payment.price_twd)}</span>。
          送出後會再由管理者確認報價。
        </p>
      </ConfirmDialog>

      <ConfirmDialog
        open={dialog === "cancel"}
        title={`取消訂單 #${order.id}`}
        confirmLabel="取消訂單"
        tone="danger"
        onClose={() => setDialog(null)}
        onConfirm={async () => {
          onChange(await client.cancelOrder(order.id));
          setDialog(null);
        }}
      >
        <p>取消後這筆訂單就結束了，無法復原。確定要取消嗎？</p>
      </ConfirmDialog>
    </article>
  );
}
