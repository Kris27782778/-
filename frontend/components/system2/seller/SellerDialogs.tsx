"use client";

import { TriangleAlert } from "pulsoicon-react";
import { useEffect, useId, useState } from "react";

import { formatMargin } from "@/components/system2/seller/SellerOrderCard";
import ConfirmDialog from "@/components/ui/ConfirmDialog";
import { formatDateTime, formatTwd } from "@/lib/format";
import { logisticsLabel } from "@/lib/labels";
import { client } from "@/lib/system2-client";
import type { ReviewPreview, SellerOrder } from "@/lib/system2-domain";
import { LOGISTICS_FLOW, logisticsIndex, type LogisticsStatus } from "@/lib/system2-types";

export const INPUT =
  "min-h-11 rounded-md border border-border-strong bg-card px-3.5 text-base focus:border-ring focus:shadow-[0_0_0_3px_rgba(79,115,129,0.2)] focus:outline-none";

function OrderSummary({ order }: { order: SellerOrder }) {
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

// ─────────────────────────── 接單 ───────────────────────────

// 確認報價並接單：接單就是鎖價。毛利率拉桿（10%～30%）每動一次就向後端試算，
// 金額全部來自 GET /api/orders/{id}/review-preview，前端不計算。
// 金額和顧客確認時不同、或今天的除數還沒確認時，後端會說不能接單（can_accept）。
type AcceptProps = {
  order: SellerOrder | null;
  onClose: () => void;
  onDone: (order: SellerOrder) => void;
};

export function AcceptDialog(props: AcceptProps) {
  return <AcceptDialogContent key={props.order?.id ?? "closed"} {...props} />;
}

const MARGIN_STEPS = [10, 12, 15, 18, 20, 25, 30];

function AcceptDialogContent({ order, onClose, onDone }: AcceptProps) {
  const sliderId = useId();
  const defaultMargin = order ? Math.round(Number(order.quote.target_margin) * 100) : 15;
  const [margin, setMargin] = useState(defaultMargin);
  // 記下這份試算是哪個毛利率算的，拉桿移動後舊的試算就不能拿來接單
  const [preview, setPreview] = useState<{ for: string | null; data: ReviewPreview } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const override = margin === defaultMargin ? null : (margin / 100).toFixed(2);

  // 拉桿停下來 300ms 後才試算，避免每移動一格就打一次 API
  useEffect(() => {
    if (!order) return;
    let cancelled = false;
    const timer = setTimeout(() => {
      client
        .reviewPreview(order.id, override)
        .then((p) => {
          if (cancelled) return;
          setPreview({ for: override, data: p });
          setError(null);
        })
        .catch((e: Error) => !cancelled && setError(e.message));
    }, 300);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [order, override]);

  const current = preview && preview.for === override ? preview.data : null;

  return (
    <ConfirmDialog
      open={order !== null}
      title="確認報價並接單"
      confirmLabel="確認並接單"
      confirmDisabled={!current?.can_accept}
      onClose={onClose}
      onConfirm={async () => {
        if (!order) return;
        onDone(await client.reviewOrder(order.id, { decision: "accept", margin_override: override }));
      }}
    >
      {order && (
        <>
          <OrderSummary order={order} />

          <div className="flex flex-col gap-2">
            <div className="flex items-baseline justify-between">
              <label htmlFor={sliderId} className="font-medium">
                這筆訂單的毛利率
              </label>
              <span className="font-bold tabular-nums">
                {margin}%
                {margin !== defaultMargin && (
                  <span className="ml-1 text-xs font-normal text-muted-foreground">（預設 {defaultMargin}%）</span>
                )}
              </span>
            </div>
            <input
              id={sliderId}
              type="range"
              min={10}
              max={30}
              step={1}
              list={`${sliderId}-marks`}
              value={margin}
              onChange={(e) => setMargin(Number(e.target.value))}
              className="w-full cursor-pointer accent-primary"
            />
            <datalist id={`${sliderId}-marks`}>
              {MARGIN_STEPS.map((m) => (
                <option key={m} value={m} />
              ))}
            </datalist>
          </div>

          {error && <p className="rounded-md bg-danger-soft px-3 py-2 text-danger">試算失敗：{error}</p>}

          <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5" aria-live="polite" aria-busy={!current}>
            <dt className="text-muted-foreground">顧客確認的金額</dt>
            <dd className="text-right tabular-nums">{formatTwd(order.payment.price_twd)}</dd>
            <dt className="text-muted-foreground">接單成交價</dt>
            <dd className="text-right font-bold tabular-nums">{current ? formatTwd(current.price_twd) : "試算中…"}</dd>
            <dt className="text-muted-foreground">成本</dt>
            <dd className="text-right tabular-nums">{current ? formatTwd(current.cost_twd) : "—"}</dd>
            <dt className="text-muted-foreground">實際毛利</dt>
            <dd className="text-right tabular-nums">{current ? formatMargin(current.actual_margin) : "—"}</dd>
            <dt className="text-muted-foreground">採購除數</dt>
            <dd className="text-right tabular-nums">{current?.divisor ?? "—"}</dd>
            <dt className="text-muted-foreground">訂金</dt>
            <dd className="text-right tabular-nums">{current ? formatTwd(current.payment.deposit_twd) : "—"}</dd>
          </dl>

          {current && !current.divisor_is_today && (
            <Warning>今日採購除數還沒確認，不能接單。請先在後台上方確認今日除數。</Warning>
          )}
          {current?.price_changed && (
            <Warning>
              照今日除數重算後金額和顧客確認時不同（{formatTwd(current.confirmed_price_twd)} →{" "}
              {formatTwd(current.price_twd)}），只能退回，讓顧客看過後重新確認。
            </Warning>
          )}
          {current && current.terms_changed.length > 0 && (
            <Warning>
              {current.terms_changed.join("、")} 的超重補款條件和顧客確認時不同（商品管理改過），只能退回，讓顧客看過新條件後重新確認。
            </Warning>
          )}
          <p className="text-muted-foreground">接單後成交價會鎖定，系統會通知顧客付訂金。</p>
        </>
      )}
    </ConfirmDialog>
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

// ─────────────────────────── 需要填原因的動作 ───────────────────────────

// 退回訂單、取消訂單、退回匯款證明都要寫原因，顧客會看到
type ReasonProps = {
  open: boolean;
  title: string;
  confirmLabel: string;
  required: boolean;
  placeholder: string;
  help: string;
  summary?: React.ReactNode;
  onClose: () => void;
  onConfirm: (reason: string) => Promise<void>;
};

export function ReasonDialog(props: ReasonProps) {
  return <ReasonDialogContent key={props.open ? props.title : "closed"} {...props} />;
}

function ReasonDialogContent({
  open,
  title,
  confirmLabel,
  required,
  placeholder,
  help,
  summary,
  onClose,
  onConfirm,
}: ReasonProps) {
  const inputId = useId();
  const helpId = useId();
  const [reason, setReason] = useState("");
  return (
    <ConfirmDialog
      open={open}
      title={title}
      confirmLabel={confirmLabel}
      tone="danger"
      confirmDisabled={required && reason.trim().length === 0}
      onClose={onClose}
      onConfirm={() => onConfirm(reason.trim())}
    >
      {summary}
      <label htmlFor={inputId} className="font-medium">
        原因{required ? "（必填）" : "（選填）"}
      </label>
      <textarea
        id={inputId}
        rows={3}
        maxLength={500}
        aria-describedby={helpId}
        value={reason}
        onChange={(e) => setReason(e.target.value)}
        placeholder={placeholder}
        className={`${INPUT} resize-y py-2.5`}
      />
      <p id={helpId} className="text-muted-foreground">
        {help}
      </p>
    </ConfirmDialog>
  );
}

export function RejectOrderDialog({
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
      title="退回訂單"
      confirmLabel="退回訂單"
      required
      placeholder="例如：這個色號目前缺貨，可改 05 Jujube（₩13,000）。"
      help="顧客會在「我的訂單」看到這段原因，可以重新確認或取消。"
      summary={order && <OrderSummary order={order} />}
      onClose={onClose}
      onConfirm={async (reason) => {
        if (order) onDone(await client.reviewOrder(order.id, { decision: "reject", reason }));
      }}
    />
  );
}

export function CancelOrderDialog({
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
      title="取消訂單"
      confirmLabel="取消訂單"
      required={false}
      placeholder="例如：顧客來訊表示不需要了。"
      help="取消後無法復原，系統會通知顧客。"
      summary={order && <OrderSummary order={order} />}
      onClose={onClose}
      onConfirm={async (reason) => {
        if (order) onDone(await client.sellerCancelOrder(order.id, reason));
      }}
    />
  );
}

// ─────────────────────────── 核對匯款證明 ───────────────────────────

export function ProofReviewDialog({
  order,
  onClose,
  onDone,
}: {
  order: SellerOrder | null;
  onClose: () => void;
  onDone: () => void;
}) {
  const proof = order?.latest_proof?.status === "pending" ? order.latest_proof : null;
  const [rejecting, setRejecting] = useState(false);
  const matches = proof && order ? proof.amount_twd === order.payment.deposit_twd : false;

  return (
    <>
      <ConfirmDialog
        open={order !== null && !rejecting}
        title="核對匯款證明"
        confirmLabel="確認收款"
        onClose={onClose}
        onConfirm={async () => {
          if (!proof) return;
          await client.approveProof(proof.id);
          onDone();
        }}
      >
        {order && proof && (
          <>
            <OrderSummary order={order} />
            {/* eslint-disable-next-line @next/next/no-img-element -- 截圖要經後端權限檢查，不能用 next/image 代理 */}
            <img
              src={client.proofImageUrl(proof.id)}
              alt={`訂單 ${order.id} 的匯款截圖`}
              className="max-h-72 w-full rounded-md border border-border bg-background object-contain"
            />
            <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5">
              <dt className="text-muted-foreground">應付訂金</dt>
              <dd className="text-right tabular-nums">{formatTwd(order.payment.deposit_twd)}</dd>
              <dt className="text-muted-foreground">顧客填的金額</dt>
              <dd className={`text-right font-bold tabular-nums ${matches ? "" : "text-danger"}`}>
                {formatTwd(proof.amount_twd)}
              </dd>
              <dt className="text-muted-foreground">帳號末五碼</dt>
              <dd className="text-right tabular-nums">{proof.account_last5}</dd>
              <dt className="text-muted-foreground">上傳時間</dt>
              <dd className="text-right tabular-nums">{formatDateTime(proof.created_at)}</dd>
            </dl>
            {!matches && <Warning>金額和應付訂金不同，請對照截圖再決定。</Warning>}
            <p className="text-muted-foreground">
              這是模擬收款，不會動到真實金流。確認後付款狀態變成「已付訂金」，才能開始採購。
            </p>
            <button
              type="button"
              onClick={() => setRejecting(true)}
              className="press min-h-11 cursor-pointer self-start rounded-md px-2 font-medium text-danger underline-offset-2 hover:underline"
            >
              對不上，退回這筆匯款證明
            </button>
          </>
        )}
      </ConfirmDialog>

      <ReasonDialog
        open={order !== null && rejecting}
        title="退回匯款證明"
        confirmLabel="退回"
        required
        placeholder={`例如：金額和應付訂金 ${order ? formatTwd(order.payment.deposit_twd) : ""} 不符。`}
        help="顧客會看到原因並重新上傳。"
        onClose={() => setRejecting(false)}
        onConfirm={async (reason) => {
          if (!proof) return;
          await client.rejectProof(proof.id, reason);
          setRejecting(false);
          onDone();
        }}
      />
    </>
  );
}

// ─────────────────────────── 物流與尾款 ───────────────────────────

// 更新物流狀態（可多筆一起）、登記尾款。不能倒退，所以一定先確認。
export function ProgressDialog({
  orders,
  kind,
  to,
  onClose,
  onDone,
}: {
  orders: SellerOrder[];
  kind: "advance" | "record_balance" | "complete" | null;
  to: LogisticsStatus | null;
  onClose: () => void;
  onDone: (updated: SellerOrder[]) => void;
}) {
  const open = kind !== null && orders.length > 0;
  // 單筆從「尚未採購」往後改：可以填實際採購價（docs/11 第 7 節第 7 項），預設是報價時的價格
  const purchasing =
    kind === "advance" && orders.length === 1 && orders[0].logistics_status === "not_purchased";
  return (
    <ProgressDialogContent
      key={open ? `${kind}-${orders.map((o) => o.id).join(",")}-${to}` : "closed"}
      orders={orders}
      kind={kind}
      to={to}
      open={open}
      purchasing={purchasing}
      onClose={onClose}
      onDone={onDone}
    />
  );
}

function ProgressDialogContent({
  orders,
  kind,
  to,
  open,
  purchasing,
  onClose,
  onDone,
}: {
  orders: SellerOrder[];
  kind: "advance" | "record_balance" | "complete" | null;
  to: LogisticsStatus | null;
  open: boolean;
  purchasing: boolean;
  onClose: () => void;
  onDone: (updated: SellerOrder[]) => void;
}) {
  const [prices, setPrices] = useState<Record<number, string>>(() =>
    purchasing
      ? Object.fromEntries(orders[0].items.map((i) => [i.id, String(i.quoted_unit_price_krw)]))
      : {},
  );
  // 和報價不同的才送出；沒改的品項當成和報價一樣
  const changed = purchasing
    ? orders[0].items
        .filter((i) => Number(prices[i.id]) > 0 && Number(prices[i.id]) !== i.quoted_unit_price_krw)
        .map((i) => ({ item_id: i.id, unit_price_krw: Math.round(Number(prices[i.id])) }))
    : [];
  const invalid = purchasing && orders[0].items.some((i) => !(Number(prices[i.id]) > 0));
  const title =
    kind === "record_balance"
      ? "登記尾款入帳"
      : kind === "complete"
        ? "標記訂單完成"
        : `物流更新為「${to ? logisticsLabel(to) : ""}」`;
  return (
    <ConfirmDialog
      open={open}
      title={title}
      confirmLabel="確認"
      confirmDisabled={invalid}
      onClose={onClose}
      onConfirm={async () => {
        // 多筆物流用批次 API：任何一筆不能改就整批不改，不會只改到一半
        const updated =
          kind === "advance" && orders.length > 1
            ? await client.batchUpdateLogistics(
                orders.map((o) => o.id),
                to!,
              )
            : await Promise.all(
                orders.map((o) =>
                  kind === "record_balance"
                    ? client.recordBalance(o.id)
                    : kind === "complete"
                      ? client.completeOrder(o.id)
                      : client.updateLogistics(o.id, to!, "", changed),
                ),
              );
        onDone(updated);
      }}
    >
      {kind === "record_balance" && orders[0] && (
        <p>
          確認賣貨便已撥款{" "}
          <span className="font-bold tabular-nums">{formatTwd(orders[0].payment.cod_twd)}</span>
          （尾款＋運費{orders[0].payment.surcharge_twd ? "＋超重補款" : ""}）入帳。登記後付款狀態改為已付清；顧客已取貨不代表已入帳。
        </p>
      )}
      {kind === "complete" && <p>顧客已取貨、尾款已入帳。標記完成後這筆訂單就結案。</p>}
      {kind === "advance" && to && (
        <p>
          將 {orders.length} 筆訂單的物流更新為「{logisticsLabel(to)}」。物流只能往後，跳過的步驟也會記錄。
          {orders.length > 1 && " 任何一筆不能更新時整批都不會改。"}
          {logisticsIndex(to) >= LOGISTICS_FLOW.indexOf("shipped_711") &&
            orders.some((o) => o.payment_status === "deposit_paid") &&
            " 寄出 7-ELEVEN 後付款狀態會改成「尾款待收」，並通知顧客取貨付款金額。"}
        </p>
      )}
      {purchasing && (
        <fieldset className="flex flex-col gap-1.5">
          <legend className="mb-1 font-medium">實際採購價（韓幣單價，預設是報價時的價格）</legend>
          {orders[0].items.map((item) => (
            <label key={item.id} className="flex min-h-11 items-center justify-between gap-3">
              <span className="min-w-0">
                {item.name} <span className="whitespace-nowrap">× {item.qty}</span>
              </span>
              <span className="flex shrink-0 items-center gap-1">
                ₩
                <input
                  type="number"
                  min={1}
                  inputMode="numeric"
                  value={prices[item.id] ?? ""}
                  onChange={(e) => setPrices((prev) => ({ ...prev, [item.id]: e.target.value }))}
                  aria-label={`${item.name} 實際採購單價（韓幣）`}
                  className={`${INPUT} w-32 text-right tabular-nums`}
                />
              </span>
            </label>
          ))}
          <p className="text-muted-foreground">只影響後台的實際毛利，不會改顧客的金額。</p>
        </fieldset>
      )}
      <ul className="flex max-h-48 flex-col gap-1.5 overflow-y-auto">
        {orders.map((o) => (
          <li key={o.id}>
            <OrderSummary order={o} />
          </li>
        ))}
      </ul>
      <p className="font-medium text-warning">這個動作無法復原，系統會自動通知顧客。</p>
    </ConfirmDialog>
  );
}

