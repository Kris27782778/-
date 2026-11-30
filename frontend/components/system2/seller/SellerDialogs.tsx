"use client";

import { Calculator } from "pulsoicon-react";
import { useId, useState } from "react";

import { formatMargin } from "@/components/system2/seller/SellerOrderCard";
import ConfirmDialog from "@/components/ui/ConfirmDialog";
import { formatTwd } from "@/lib/format";
import { statusLabel } from "@/lib/labels";
import type { PricePreview, SellerAction, SellerOrderRow } from "@/lib/system2-seller-types";

const INPUT =
  "min-h-11 rounded-md border border-border-strong bg-card px-3.5 text-base focus:border-ring focus:shadow-[0_0_0_3px_rgba(79,115,129,0.2)] focus:outline-none";

function OrderSummary({ order }: { order: SellerOrderRow }) {
  return (
    <p className="rounded-md bg-background px-3 py-2">
      <span className="text-muted-foreground tabular-nums">#{order.id}</span>{" "}
      <span className="font-medium">{order.customer_name}</span>
      <span className="text-muted-foreground">
        {" "}
        · {order.quote.items.map((i) => `${i.brand} ${i.product_name}`).join("、")}
      </span>
    </p>
  );
}

// 確認報價並接單：接單與鎖定成交價合成一步。
// 可以把售價調成整數或 NT$10 單位，但改了就必須先試算、看過新的毛利率才能接單（商業規則五）。
type AcceptDialogProps = {
  order: SellerOrderRow | null;
  onClose: () => void;
  onPreview: (order: SellerOrderRow, price: number) => Promise<PricePreview>;
  onConfirm: (order: SellerOrderRow, price: number) => Promise<void>;
};

// 每次打開不同訂單都重新建立內容，輸入框自動回到該訂單的預估售價
export function AcceptDialog(props: AcceptDialogProps) {
  return <AcceptDialogContent key={props.order?.id ?? "closed"} {...props} />;
}

function AcceptDialogContent({ order, onClose, onPreview, onConfirm }: AcceptDialogProps) {
  const inputId = useId();
  const helpId = useId();
  const original = order?.quote.payment.price_twd ?? 0;
  const [price, setPrice] = useState(String(original));
  const [preview, setPreview] = useState<PricePreview | null>(null);
  const [previewing, setPreviewing] = useState(false);

  const parsed = Number(price);
  const validPrice = /^\d+$/.test(price) && parsed > 0;
  const changed = validPrice && parsed !== original;
  const previewIsCurrent = preview?.price_twd === parsed;

  async function runPreview() {
    if (!order || !validPrice) return;
    setPreviewing(true);
    try {
      setPreview(await onPreview(order, parsed));
    } finally {
      setPreviewing(false);
    }
  }

  return (
    <ConfirmDialog
      open={order !== null}
      title="確認報價並接單"
      confirmLabel="確認並接單"
      confirmDisabled={!validPrice || (changed && !previewIsCurrent)}
      onClose={onClose}
      onConfirm={async () => {
        if (order) await onConfirm(order, parsed);
      }}
    >
      {order && (
        <>
          <OrderSummary order={order} />
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5">
            <dt className="text-muted-foreground">預估售價</dt>
            <dd className="text-right tabular-nums">{formatTwd(original)}</dd>
            <dt className="text-muted-foreground">成本</dt>
            <dd className="text-right tabular-nums">{formatTwd(order.quote.cost_twd)}</dd>
            <dt className="text-muted-foreground">目標毛利</dt>
            <dd className="text-right tabular-nums">{formatMargin(order.quote.target_margin)}</dd>
            <dt className="text-muted-foreground">實際毛利</dt>
            <dd className="text-right font-medium tabular-nums">
              {formatMargin(order.quote.actual_margin)}
            </dd>
          </dl>

          <label htmlFor={inputId} className="font-medium">
            成交價（NT$，可調整）
          </label>
          <div className="flex gap-2">
            <input
              id={inputId}
              inputMode="numeric"
              aria-describedby={helpId}
              value={price}
              onChange={(e) => setPrice(e.target.value.trim())}
              className={`${INPUT} min-w-0 flex-1 tabular-nums`}
            />
            <button
              type="button"
              onClick={runPreview}
              disabled={!changed || previewing || previewIsCurrent}
              className="press flex min-h-11 shrink-0 cursor-pointer items-center gap-1.5 rounded-md border border-border-strong bg-card px-3.5 font-medium hover:bg-muted disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Calculator size={18} strokeWidth={1.75} aria-hidden />
              {previewing ? "試算中…" : "試算毛利"}
            </button>
          </div>
          <p id={helpId} className="text-muted-foreground" aria-live="polite">
            {!validPrice
              ? "請輸入正整數金額。"
              : !changed
                ? "沿用預估售價。可以調成整數或 NT$10 單位，改了要先試算毛利。"
                : previewIsCurrent && preview
                  ? `調整後實際毛利 ${formatMargin(preview.actual_margin)}。`
                  : "售價已調整，請先按「試算毛利」確認新的毛利率。"}
          </p>
          <p className="text-muted-foreground">
            接單後成交價會鎖定，不會因匯率小幅變動而改變；系統會通知顧客付訂金。
          </p>
        </>
      )}
    </ConfirmDialog>
  );
}

// 退回：一定要寫原因，顧客會在「我的訂單」看到並決定重新確認或取消。
type RejectDialogProps = {
  order: SellerOrderRow | null;
  onClose: () => void;
  onConfirm: (order: SellerOrderRow, reason: string) => Promise<void>;
};

export function RejectDialog(props: RejectDialogProps) {
  return <RejectDialogContent key={props.order?.id ?? "closed"} {...props} />;
}

function RejectDialogContent({ order, onClose, onConfirm }: RejectDialogProps) {
  const inputId = useId();
  const helpId = useId();
  const [reason, setReason] = useState("");

  return (
    <ConfirmDialog
      open={order !== null}
      title="退回訂單"
      confirmLabel="退回訂單"
      tone="danger"
      confirmDisabled={reason.trim().length === 0}
      onClose={onClose}
      onConfirm={async () => {
        if (order) await onConfirm(order, reason.trim());
      }}
    >
      {order && (
        <>
          <OrderSummary order={order} />
          <label htmlFor={inputId} className="font-medium">
            退回原因（必填）
          </label>
          <textarea
            id={inputId}
            rows={3}
            aria-describedby={helpId}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="例如：這個色號目前缺貨，可改 05 Jujube（₩13,000）。"
            className={`${INPUT} resize-y py-2.5`}
          />
          <p id={helpId} className="text-muted-foreground">
            顧客會看到這段原因，可以重新確認修正後的內容或取消訂單。
          </p>
        </>
      )}
    </ConfirmDialog>
  );
}

// 登記付款、更新物流狀態（可多筆一起）。狀態不能倒退，所以一定先確認。
export function ActionConfirmDialog({
  orders,
  action,
  onClose,
  onConfirm,
}: {
  orders: SellerOrderRow[];
  action: SellerAction | null;
  onClose: () => void;
  onConfirm: () => Promise<void>;
}) {
  const open = action !== null && orders.length > 0;
  const count = orders.length;

  let title = "";
  let description = "";
  if (action?.kind === "advance") {
    title = `更新為「${statusLabel(action.to)}」`;
    description = `將 ${count} 筆訂單更新為「${statusLabel(action.to)}」。`;
  } else if (action?.kind === "register_deposit") {
    title = "登記訂金";
    description = `確認已收到訂金 ${formatTwd(action.amount_twd)}。登記後才能開始採購。`;
  } else if (action?.kind === "register_balance") {
    title = "登記尾款";
    description = `確認已收到尾款與運費 ${formatTwd(action.amount_twd)}。登記後訂單即付清。`;
  }

  return (
    <ConfirmDialog
      open={open}
      title={title}
      confirmLabel="確認"
      onClose={onClose}
      onConfirm={onConfirm}
    >
      <p>{description}</p>
      <ul className="flex max-h-48 flex-col gap-1.5 overflow-y-auto">
        {orders.map((o) => (
          <li key={o.id}>
            <OrderSummary order={o} />
          </li>
        ))}
      </ul>
      <p className="font-medium text-warning">
        這個動作無法復原，系統會自動通知這 {count} 筆訂單的顧客。
      </p>
    </ConfirmDialog>
  );
}
