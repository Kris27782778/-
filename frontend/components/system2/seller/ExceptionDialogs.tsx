"use client";

import { TriangleAlert } from "pulsoicon-react";
import { useEffect, useId, useState } from "react";

import AdjustmentCompare from "@/components/system2/cards/AdjustmentCompare";
import { INPUT, ReasonDialog } from "@/components/system2/seller/SellerDialogs";
import ConfirmDialog from "@/components/ui/ConfirmDialog";
import { formatTwd } from "@/lib/format";
import { client } from "@/lib/system2-client";
import type { OrderAdjustment, SellerOrder } from "@/lib/system2-domain";

// 例外處理（docs/11 第 3 節）的對話框：缺貨取消、部分缺貨、撤回修改、已退款、未取貨退回。
// 金額全部由後端算（部分缺貨的試算走 :preview），這裡只顯示，請求裡沒有金額欄位。

function OrderLine({ order }: { order: SellerOrder }) {
  return (
    <p className="rounded-md bg-background px-3 py-2">
      <span className="text-muted-foreground tabular-nums">#{order.id}</span>{" "}
      <span className="font-medium">{order.customer_name}</span>
    </p>
  );
}

function Warning({ children }: { children: React.ReactNode }) {
  return (
    <p className="flex items-start gap-2 rounded-md bg-warning-soft px-3 py-2 text-warning">
      <TriangleAlert size={16} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0" />
      <span>{children}</span>
    </p>
  );
}

// ─────────────────────────── 缺貨取消（整筆） ───────────────────────────

export function ShortageCancelDialog({
  order,
  onClose,
  onDone,
}: {
  order: SellerOrder | null;
  onClose: () => void;
  onDone: (order: SellerOrder) => void;
}) {
  return <ShortageCancelContent key={order?.id ?? "closed"} order={order} onClose={onClose} onDone={onDone} />;
}

function ShortageCancelContent({
  order,
  onClose,
  onDone,
}: {
  order: SellerOrder | null;
  onClose: () => void;
  onDone: (order: SellerOrder) => void;
}) {
  const reasonId = useId();
  const [reason, setReason] = useState("");
  const [shortage, setShortage] = useState<number[]>([]);
  const [markOut, setMarkOut] = useState(true);
  const paid = order !== null && order.payment_status !== "unpaid";

  function toggle(variantId: number) {
    setShortage((prev) => (prev.includes(variantId) ? prev.filter((v) => v !== variantId) : [...prev, variantId]));
  }

  return (
    <ConfirmDialog
      open={order !== null}
      title="缺貨或管理者取消"
      confirmLabel="取消訂單"
      tone="danger"
      confirmDisabled={reason.trim().length === 0}
      onClose={onClose}
      onConfirm={async () => {
        if (!order) return;
        onDone(
          await client.exceptionCancel(order.id, {
            reason: reason.trim(),
            shortage_variant_ids: shortage,
            mark_out_of_stock: shortage.length > 0 && markOut,
          }),
        );
      }}
    >
      {order && <OrderLine order={order} />}
      <fieldset className="flex flex-col gap-1.5">
        <legend className="mb-1 font-medium">缺貨的品項（不是缺貨就不用勾）</legend>
        {order?.items.map((item) => (
          <label key={item.id} className="flex min-h-11 cursor-pointer items-center gap-2">
            <input
              type="checkbox"
              checked={shortage.includes(item.variant_id)}
              onChange={() => toggle(item.variant_id)}
              className="size-5 accent-primary"
            />
            {item.name} × {item.qty}
          </label>
        ))}
      </fieldset>
      {shortage.length > 0 && (
        <label className="flex min-h-11 cursor-pointer items-center gap-2">
          <input
            type="checkbox"
            checked={markOut}
            onChange={(e) => setMarkOut(e.target.checked)}
            className="size-5 accent-primary"
          />
          同時把勾選的規格標成「缺貨」，之後的顧客不能下單
        </label>
      )}
      <label htmlFor={reasonId} className="font-medium">
        原因（必填，顧客會看到）
      </label>
      <textarea
        id={reasonId}
        rows={3}
        maxLength={300}
        value={reason}
        onChange={(e) => setReason(e.target.value)}
        placeholder="例如：韓國官網這個色號已停售。"
        className={`${INPUT} resize-y py-2.5`}
      />
      {paid ? (
        <Warning>已收的錢會全額列為待退款，退完款請到付款頁按「已退款」。取消後無法復原。</Warning>
      ) : (
        <p className="text-muted-foreground">這筆還沒收過錢，取消後無法復原，系統會通知顧客。</p>
      )}
    </ConfirmDialog>
  );
}

// ─────────────────────────── 部分缺貨 ───────────────────────────

export function AdjustmentDialog({
  order,
  onClose,
  onDone,
}: {
  order: SellerOrder | null;
  onClose: () => void;
  onDone: (order: SellerOrder) => void;
}) {
  return <AdjustmentContent key={order?.id ?? "closed"} order={order} onClose={onClose} onDone={onDone} />;
}

function AdjustmentContent({
  order,
  onClose,
  onDone,
}: {
  order: SellerOrder | null;
  onClose: () => void;
  onDone: (order: SellerOrder) => void;
}) {
  const reasonId = useId();
  const [qty, setQty] = useState<Record<number, number>>({});
  const [reason, setReason] = useState("");
  const [markOut, setMarkOut] = useState(true);
  const [preview, setPreview] = useState<OrderAdjustment | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);

  const removals = Object.entries(qty)
    .filter(([, n]) => n > 0)
    .map(([variantId, n]) => ({ variant_id: Number(variantId), qty: n }));
  const key = JSON.stringify(removals);

  // 缺貨數量一改就向後端試算（金額不在前端算）
  useEffect(() => {
    if (!order || removals.length === 0) return;
    let cancelled = false;
    const timer = setTimeout(() => {
      client
        .previewAdjustment(order.id, { removals })
        .then((p) => {
          if (cancelled) return;
          setPreview(p);
          setPreviewError(null);
        })
        .catch((e: Error) => {
          if (cancelled) return;
          setPreview(null);
          setPreviewError(e.message);
        });
    }, 250);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
    // removals 由 key 代表
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [order, key]);

  const ready = removals.length > 0 && preview !== null && reason.trim().length > 0;

  return (
    <ConfirmDialog
      open={order !== null}
      title="部分缺貨"
      confirmLabel="送給顧客決定"
      confirmDisabled={!ready}
      onClose={onClose}
      onConfirm={async () => {
        if (!order) return;
        onDone(
          await client.proposeAdjustment(order.id, {
            removals,
            reason: reason.trim(),
            mark_out_of_stock: markOut,
          }),
        );
      }}
    >
      {order && <OrderLine order={order} />}
      <fieldset className="flex flex-col gap-1.5">
        <legend className="mb-1 font-medium">缺貨的數量</legend>
        {order?.items.map((item) => (
          <label key={item.id} className="flex min-h-11 items-center justify-between gap-3">
            <span>
              {item.name}
              <span className="text-muted-foreground">（訂 {item.qty} 件）</span>
            </span>
            <input
              type="number"
              min={0}
              max={item.qty}
              inputMode="numeric"
              value={qty[item.variant_id] ?? 0}
              onChange={(e) => {
                const n = Math.max(0, Math.min(item.qty, Math.floor(Number(e.target.value) || 0)));
                setQty((prev) => ({ ...prev, [item.variant_id]: n }));
              }}
              aria-label={`${item.name} 缺貨數量`}
              className={`${INPUT} w-20 text-right tabular-nums`}
            />
          </label>
        ))}
      </fieldset>
      {removals.length > 0 && previewError && <Warning>{previewError}</Warning>}
      {removals.length > 0 && preview && !previewError && (
        <div className="rounded-md border border-border p-3">
          <AdjustmentCompare adjustment={preview} />
          <p className="mt-2 text-xs text-muted-foreground">
            新金額用接單鎖價時的除數、毛利率與運費費率計算，沒缺貨的品項價格不變。
          </p>
        </div>
      )}
      <label className="flex min-h-11 cursor-pointer items-center gap-2">
        <input
          type="checkbox"
          checked={markOut}
          onChange={(e) => setMarkOut(e.target.checked)}
          className="size-5 accent-primary"
        />
        同時把缺貨的規格標成「缺貨」
      </label>
      <label htmlFor={reasonId} className="font-medium">
        原因（必填，顧客會看到）
      </label>
      <textarea
        id={reasonId}
        rows={2}
        maxLength={300}
        value={reason}
        onChange={(e) => setReason(e.target.value)}
        placeholder="例如：02 Rose 韓國官網斷貨，其他品項照常採購。"
        className={`${INPUT} resize-y py-2.5`}
      />
      <p className="text-muted-foreground">
        顧客會在「我的訂單」選擇接受或整筆取消；決定之前這筆訂單不能改成已採購。
      </p>
    </ConfirmDialog>
  );
}

export function WithdrawAdjustmentDialog({
  order,
  onClose,
  onDone,
}: {
  order: SellerOrder | null;
  onClose: () => void;
  onDone: (order: SellerOrder) => void;
}) {
  const adjustment = order?.adjustments.find((a) => a.status === "proposed") ?? null;
  return (
    <ConfirmDialog
      open={order !== null}
      title="撤回部分缺貨修改"
      confirmLabel="撤回"
      onClose={onClose}
      onConfirm={async () => {
        if (order && adjustment) onDone(await client.withdrawAdjustment(order.id, adjustment.id));
      }}
    >
      {order && <OrderLine order={order} />}
      {adjustment && <AdjustmentCompare adjustment={adjustment} />}
      <p className="text-muted-foreground">撤回後訂單照原本的內容與金額，系統會通知顧客。</p>
    </ConfirmDialog>
  );
}

// ─────────────────────────── 已退款 ───────────────────────────

export function RefundDialog({
  order,
  onClose,
  onDone,
}: {
  order: SellerOrder | null;
  onClose: () => void;
  onDone: (order: SellerOrder) => void;
}) {
  return <RefundContent key={order?.id ?? "closed"} order={order} onClose={onClose} onDone={onDone} />;
}

function RefundContent({
  order,
  onClose,
  onDone,
}: {
  order: SellerOrder | null;
  onClose: () => void;
  onDone: (order: SellerOrder) => void;
}) {
  const last5Id = useId();
  const noteId = useId();
  const [last5, setLast5] = useState("");
  const [note, setNote] = useState("");
  return (
    <ConfirmDialog
      open={order !== null}
      title="已退款"
      confirmLabel="登記已退款"
      confirmDisabled={!/^\d{5}$/.test(last5)}
      onClose={onClose}
      onConfirm={async () => {
        if (!order) return;
        await client.recordRefund(order.id, last5, note.trim());
        const [updated] = (await client.sellerOrders()).filter((o) => o.id === order.id);
        onDone(updated ?? order);
      }}
    >
      {order && <OrderLine order={order} />}
      <p>
        退款金額{" "}
        <span className="text-lg font-bold tabular-nums">{formatTwd(order?.refund_due_twd ?? 0)}</span>
      </p>
      <p className="text-muted-foreground">金額是系統依已收的錢算的，不能修改。這是模擬資料，不會真的轉帳。</p>
      <label htmlFor={last5Id} className="font-medium">
        退款帳號末五碼
      </label>
      <input
        id={last5Id}
        inputMode="numeric"
        maxLength={5}
        value={last5}
        onChange={(e) => setLast5(e.target.value.replace(/\D/g, ""))}
        className={`${INPUT} w-32 tabular-nums`}
      />
      <label htmlFor={noteId} className="font-medium">
        備註（選填）
      </label>
      <input
        id={noteId}
        maxLength={300}
        value={note}
        onChange={(e) => setNote(e.target.value)}
        className={INPUT}
      />
    </ConfirmDialog>
  );
}

// ─────────────────────────── 未取貨退回 ───────────────────────────

export function UnclaimedDialog({
  order,
  onClose,
  onDone,
}: {
  order: SellerOrder | null;
  onClose: () => void;
  onDone: (order: SellerOrder) => void;
}) {
  return (
    <ReasonDialog
      open={order !== null}
      title="未取貨退回"
      confirmLabel="標記未取貨退回"
      required
      placeholder="例如：超過 7 天未取貨，包裹已退回。"
      help="訂單會取消，訂金不退，尾款與超重補款不收，系統會通知顧客。"
      summary={order && <OrderLine order={order} />}
      onClose={onClose}
      onConfirm={async (note) => {
        if (order) onDone(await client.markUnclaimed(order.id, note));
      }}
    />
  );
}
