"use client";

import { CircleCheck, Inbox } from "pulsoicon-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useState } from "react";

import { surchargeRateText } from "@/components/system2/cards/SurchargeTerms";
import {
  ProgressDialog,
  ProofReviewDialog,
  ReasonDialog,
} from "@/components/system2/seller/SellerDialogs";
import { RefundDialog } from "@/components/system2/seller/ExceptionDialogs";
import SellerOrderCard, {
  type SellerAction,
} from "@/components/system2/seller/SellerOrderCard";
import {
  CHARGE_TONES,
  formatGrams,
} from "@/components/system2/shipments/OrderWeights";
import { Loading } from "@/components/system/Guards";
import Badge from "@/components/ui/Badge";
import ConfirmDialog from "@/components/ui/ConfirmDialog";
import PageHeader, { ErrorBox } from "@/components/ui/PageHeader";
import { formatDateTime, formatTwd } from "@/lib/format";
import { client } from "@/lib/system2-client";
import type {
  PaymentKind,
  SellerCharge,
  SellerOrder,
} from "@/lib/system2-domain";
import { useLoad } from "@/lib/use-load";

// 付款頁（docs/10 第 4.1 節）：把訂金、尾款、補款集中在一頁。
// 不新增商業規則：按鈕走同一批 API，金額、能不能按都由後端決定。
type Tab = "deposit" | "balance" | "charges" | "refunds" | "records";

const TABS: { key: Tab; label: string; empty: string }[] = [
  { key: "deposit", label: "待核對訂金", empty: "沒有待核對的匯款證明。" },
  { key: "balance", label: "待收尾款", empty: "沒有等待尾款入帳的訂單。" },
  { key: "charges", label: "待確認補款", empty: "沒有待確認的超重補款。" },
  { key: "refunds", label: "待退款", empty: "沒有待退款的訂單。" },
  { key: "records", label: "付款紀錄", empty: "這個條件下沒有付款紀錄。" },
];

const isTab = (value: string | null): value is Tab =>
  TABS.some((t) => t.key === value);

const KIND_LABELS: Record<PaymentKind, string> = {
  deposit: "訂金",
  balance: "尾款",
  surcharge: "超重補款",
  refund: "退款",
};

const isDeposit = (o: SellerOrder) => o.has_pending_proof;
const isBalance = (o: SellerOrder) =>
  o.payment_status === "balance_pending" || o.can_complete;
// 缺貨取消、部分缺貨退差額（docs/11 第 3 節）：金額由後端算好放在 refund_due_twd
const isRefund = (o: SellerOrder) => o.can_record_refund;

const loadOrders = () => client.sellerOrders();
const loadCharges = () => client.orderCharges("proposed");

export default function PaymentsBoard() {
  const orders = useLoad(loadOrders);
  const charges = useLoad(loadCharges);
  const router = useRouter();
  const pathname = usePathname();
  const requested = useSearchParams().get("tab");
  const [tab, setTab] = useState<Tab>(isTab(requested) ? requested : "deposit");
  const [proofOrder, setProofOrder] = useState<SellerOrder | null>(null);
  const [progress, setProgress] = useState<{
    kind: "record_balance" | "complete";
    order: SellerOrder;
  } | null>(null);
  const [deciding, setDeciding] = useState<{
    kind: "confirm" | "waive";
    charge: SellerCharge;
  } | null>(null);
  const [refundOrder, setRefundOrder] = useState<SellerOrder | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const all = orders.data ?? [];
  const names = new Map(all.map((o) => [o.id, o.customer_name]));
  const counts: Record<Tab, number> = {
    deposit: all.filter(isDeposit).length,
    balance: all.filter(isBalance).length,
    charges: charges.data?.length ?? 0,
    refunds: all.filter(isRefund).length,
    records: 0,
  };

  function switchTab(next: Tab) {
    setTab(next);
    setNotice(null);
    router.replace(`${pathname}?tab=${next}`, { scroll: false });
  }

  function replaceOrder(updated: SellerOrder, message: string) {
    orders.setData(
      (prev) => prev?.map((o) => (o.id === updated.id ? updated : o)) ?? prev,
    );
    setProgress(null);
    setNotice(message);
  }

  function chargeDone(message: string) {
    setDeciding(null);
    setNotice(message);
    // 補款決定後訂單的取貨付款金額也會變，兩份都重新讀
    charges.reload();
    orders.reload();
  }

  function onAction(order: SellerOrder, action: SellerAction) {
    setNotice(null);
    if (action.kind === "review_proof") setProofOrder(order);
    else if (action.kind === "record_refund") setRefundOrder(order);
    else if (action.kind === "record_balance" || action.kind === "complete")
      setProgress({ kind: action.kind, order });
  }

  const empty = (text: string) => (
    <p className="flex flex-col items-center gap-2 rounded-lg border border-dashed border-border-strong px-4 py-12 text-muted-foreground">
      <Inbox size={28} strokeWidth={1.5} aria-hidden />
      {text}
    </p>
  );
  const current = TABS.find((t) => t.key === tab)!;

  return (
    <div className="flex flex-col gap-4 pb-10">
      <PageHeader
        title="付款"
        description="訂金核對、尾款入帳、超重補款、退款與付款紀錄。這是模擬收款，不會動到真實金流。"
        uses={[
          "sellerOrders",
          "approveProof",
          "rejectProof",
          "recordBalance",
          "completeOrder",
          "orderCharges",
          "confirmCharge",
          "waiveCharge",
          "paymentRecords",
          "recordRefund",
        ]}
      />

      <div
        role="tablist"
        aria-label="付款分類"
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
                active
                  ? "bg-primary-soft text-primary"
                  : "text-foreground hover:bg-muted"
              }`}
            >
              {t.label}
              {count > 0 && (
                <span
                  className={`min-w-5 rounded-full px-1.5 text-center text-xs tabular-nums ${
                    active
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

      <div
        role="tabpanel"
        aria-label={current.label}
        className="flex flex-col gap-3"
      >
        {(tab === "deposit" || tab === "balance" || tab === "refunds") && (
          <>
            {orders.error && (
              <ErrorBox message={orders.error} onRetry={orders.reload} />
            )}
            {orders.loading && <Loading />}
            {orders.data &&
              (() => {
                const list = all.filter(
                  tab === "deposit"
                    ? isDeposit
                    : tab === "refunds"
                      ? isRefund
                      : isBalance,
                );
                if (list.length === 0) return empty(current.empty);
                return list.map((order) => (
                  <SellerOrderCard
                    key={order.id}
                    order={order}
                    selectable={false}
                    selected={false}
                    onToggleSelect={() => {}}
                    actionKinds={
                      tab === "deposit"
                        ? ["review_proof"]
                        : tab === "refunds"
                          ? ["record_refund"]
                          : ["record_balance", "complete"]
                    }
                    onAction={(action) => onAction(order, action)}
                  >
                    {tab === "balance" && <CodBreakdown order={order} />}
                  </SellerOrderCard>
                ));
              })()}
          </>
        )}

        {tab === "charges" && (
          <>
            {charges.error && (
              <ErrorBox message={charges.error} onRetry={charges.reload} />
            )}
            {charges.loading && <Loading />}
            {charges.data &&
              (charges.data.length === 0
                ? empty(current.empty)
                : charges.data.map((c) => (
                    <ChargeCard
                      key={c.id}
                      charge={c}
                      customerName={names.get(c.order_id) ?? ""}
                      onDecide={(kind) => {
                        setNotice(null);
                        setDeciding({ kind, charge: c });
                      }}
                    />
                  )))}
          </>
        )}

        {tab === "records" && <PaymentRecords emptyText={current.empty} />}
      </div>

      <ProofReviewDialog
        key={proofOrder?.id ?? "closed"}
        order={proofOrder}
        onClose={() => setProofOrder(null)}
        onDone={() => {
          setProofOrder(null);
          setNotice("已處理匯款證明，已通知顧客。");
          orders.reload();
        }}
      />
      <RefundDialog
        order={refundOrder}
        onClose={() => setRefundOrder(null)}
        onDone={(o) => {
          setRefundOrder(null);
          replaceOrder(o, `已登記 #${o.id} 的退款，已通知顧客。`);
        }}
      />
      <ProgressDialog
        orders={progress ? [progress.order] : []}
        kind={progress?.kind ?? null}
        to={null}
        onClose={() => setProgress(null)}
        onDone={([o]) =>
          replaceOrder(
            o,
            progress?.kind === "complete"
              ? `訂單 #${o.id} 已完成，已通知顧客。`
              : `已登記 #${o.id} 的尾款入帳，已通知顧客。`,
          )
        }
      />
      <ConfirmDialog
        open={deciding?.kind === "confirm"}
        title="確認補款"
        confirmLabel="確認補款"
        onClose={() => setDeciding(null)}
        onConfirm={async () => {
          if (!deciding) return;
          const c = await client.confirmCharge(deciding.charge.id);
          chargeDone(
            `已確認 #${c.order_id} 的補款 ${formatTwd(c.amount_twd)}，已通知顧客。`,
          );
        }}
      >
        {deciding && (
          <>
            <p>
              #{deciding.charge.order_id} {deciding.charge.item_name}：補收{" "}
              <span className="font-bold tabular-nums">
                {formatTwd(deciding.charge.amount_twd)}
              </span>
            </p>
            <p className="text-muted-foreground">
              金額是程式依顧客同意的條件算的，不能修改。確認後加進取貨付款金額，和尾款一起由賣貨便代收，並通知顧客。
            </p>
          </>
        )}
      </ConfirmDialog>
      <ReasonDialog
        open={deciding?.kind === "waive"}
        title="不收補款"
        confirmLabel="不收補款"
        required
        placeholder="例如：熟客，這次不另外補收。"
        help="原因只有管理者看得到。補款改成不收後，這個品項的重量才能再修改。"
        summary={
          deciding && (
            <p>
              #{deciding.charge.order_id} {deciding.charge.item_name}：建議補款{" "}
              {formatTwd(deciding.charge.amount_twd)}
            </p>
          )
        }
        onClose={() => setDeciding(null)}
        onConfirm={async (reason) => {
          if (!deciding) return;
          const c = await client.waiveCharge(deciding.charge.id, reason);
          chargeDone(`#${c.order_id} 的補款改成不收。`);
        }}
      />
    </div>
  );
}

// 取貨付款明細：金額都是後端算好的 payment 欄位
function CodBreakdown({ order }: { order: SellerOrder }) {
  const p = order.payment;
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 rounded-md bg-background px-3 py-2.5 text-sm sm:max-w-sm">
      <dt className="text-muted-foreground">尾款</dt>
      <dd className="text-right tabular-nums">{formatTwd(p.balance_twd)}</dd>
      <dt className="text-muted-foreground">台灣運費</dt>
      <dd className="text-right tabular-nums">
        {formatTwd(p.tw_shipping_twd)}
      </dd>
      {!!p.surcharge_twd && (
        <>
          <dt className="text-muted-foreground">超重補款</dt>
          <dd className="text-right tabular-nums">
            {formatTwd(p.surcharge_twd)}
          </dd>
        </>
      )}
      <dt className="border-t border-border pt-1 font-bold">取貨付款</dt>
      <dd className="border-t border-border pt-1 text-right font-bold tabular-nums">
        {formatTwd(p.cod_twd)}
      </dd>
    </dl>
  );
}

function ChargeCard({
  charge,
  customerName,
  onDecide,
}: {
  charge: SellerCharge;
  customerName: string;
  onDecide: (kind: "confirm" | "waive") => void;
}) {
  const b = charge.basis;
  const currency = b.currency === "KRW" ? "KRW" : "TWD";
  return (
    <article
      aria-label={`訂單 ${charge.order_id} 的補款`}
      className="flex flex-col gap-3 rounded-lg border border-border bg-card p-4 shadow-sm"
    >
      <header className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="text-sm text-muted-foreground tabular-nums">
          #{charge.order_id}
        </span>
        <span className="font-medium">{customerName}</span>
        <Badge tone={CHARGE_TONES[charge.status]}>{charge.status_label}</Badge>
        <span className="ml-auto text-xs text-muted-foreground">
          {formatDateTime(charge.created_at)}
        </span>
      </header>
      <p className="text-sm">{charge.item_name}</p>
      {/* 計算過程：門檻、實際重量、超出、費率都來自後端存的 basis */}
      <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-sm sm:grid-cols-4">
        <div>
          <dt className="text-muted-foreground">門檻</dt>
          <dd className="tabular-nums">{formatGrams(Number(b.threshold_g))}</dd>
        </div>
        <div>
          <dt className="text-muted-foreground">實際重量</dt>
          <dd className="tabular-nums">
            {formatGrams(Number(b.actual_weight_g))}
          </dd>
        </div>
        <div>
          <dt className="text-muted-foreground">超出</dt>
          <dd className="tabular-nums">{formatGrams(Number(b.excess_g))}</dd>
        </div>
        <div>
          <dt className="text-muted-foreground">每公斤</dt>
          <dd className="tabular-nums">
            {surchargeRateText({ currency, rate: String(b.rate) })}
            {currency === "KRW" && (
              <span className="text-xs text-muted-foreground">
                （除數 {String(b.divisor)}）
              </span>
            )}
          </dd>
        </div>
      </dl>
      <div className="flex flex-wrap items-center justify-end gap-2 border-t border-border pt-3">
        <span className="mr-auto text-sm">
          建議補款{" "}
          <span className="font-bold tabular-nums">
            {formatTwd(charge.amount_twd)}
          </span>
        </span>
        {charge.can_decide ? (
          <>
            <button
              type="button"
              onClick={() => onDecide("waive")}
              className="press min-h-11 cursor-pointer rounded-md border border-border-strong bg-card px-4 text-sm font-medium whitespace-nowrap hover:bg-muted"
            >
              不收
            </button>
            <button
              type="button"
              onClick={() => onDecide("confirm")}
              className="press min-h-11 cursor-pointer rounded-md bg-primary px-4 text-sm font-medium whitespace-nowrap text-on-primary hover:bg-primary-hover"
            >
              確認補款
            </button>
          </>
        ) : (
          <span className="text-sm text-muted-foreground">
            已經寄出 7-ELEVEN，不能再決定
          </span>
        )}
      </div>
    </article>
  );
}

function PaymentRecords({ emptyText }: { emptyText: string }) {
  const [kind, setKind] = useState<PaymentKind | "">("");
  const [month, setMonth] = useState("");
  const load = useCallback(
    () => client.paymentRecords(kind || undefined, month || undefined),
    [kind, month],
  );
  const records = useLoad(load);
  const total = (records.data ?? []).reduce((sum, r) => sum + r.amount_twd, 0);

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-end gap-3 text-sm">
        <label className="flex flex-col gap-1">
          <span className="text-muted-foreground">種類</span>
          <select
            value={kind}
            onChange={(e) => setKind(e.target.value as PaymentKind | "")}
            className="min-h-11 cursor-pointer rounded-md border border-border-strong bg-card px-2"
          >
            <option value="">全部</option>
            {(Object.keys(KIND_LABELS) as PaymentKind[]).map((k) => (
              <option key={k} value={k}>
                {KIND_LABELS[k]}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-muted-foreground">月份（臺灣時間）</span>
          <input
            type="month"
            value={month}
            onChange={(e) => setMonth(e.target.value)}
            className="min-h-11 rounded-md border border-border-strong bg-card px-2"
          />
        </label>
        {month && (
          <button
            type="button"
            onClick={() => setMonth("")}
            className="press min-h-11 cursor-pointer rounded-md px-3 font-medium text-primary hover:bg-primary-soft"
          >
            全部月份
          </button>
        )}
        {records.data && records.data.length > 0 && (
          <span className="ml-auto text-muted-foreground">
            共 {records.data.length} 筆，合計{" "}
            <span className="font-bold text-foreground tabular-nums">
              {formatTwd(total)}
            </span>
          </span>
        )}
      </div>

      {records.error && (
        <ErrorBox message={records.error} onRetry={records.reload} />
      )}
      {records.loading && <Loading />}
      {records.data &&
        (records.data.length === 0 ? (
          <p className="flex flex-col items-center gap-2 rounded-lg border border-dashed border-border-strong px-4 py-12 text-muted-foreground">
            <Inbox size={28} strokeWidth={1.5} aria-hidden />
            {emptyText}
          </p>
        ) : (
          <div className="relative overflow-x-auto rounded-lg border border-border bg-card">
            <table className="w-full min-w-[36rem] text-sm">
              <caption className="sr-only">付款紀錄</caption>
              <thead className="bg-muted/60 text-left text-muted-foreground">
                <tr>
                  <th scope="col" className="px-3 py-2 font-medium">
                    登記時間
                  </th>
                  <th scope="col" className="px-3 py-2 font-medium">
                    訂單
                  </th>
                  <th scope="col" className="px-3 py-2 font-medium">
                    顧客
                  </th>
                  <th scope="col" className="px-3 py-2 font-medium">
                    種類
                  </th>
                  <th scope="col" className="px-3 py-2 text-right font-medium">
                    金額
                  </th>
                  <th scope="col" className="px-3 py-2 font-medium">
                    備註
                  </th>
                </tr>
              </thead>
              <tbody>
                {records.data.map((r) => (
                  <tr key={r.id} className="border-t border-border">
                    <td className="px-3 py-2 whitespace-nowrap tabular-nums">
                      {formatDateTime(r.recorded_at)}
                    </td>
                    <td className="px-3 py-2 tabular-nums">#{r.order_id}</td>
                    <td className="px-3 py-2">{r.customer_name}</td>
                    <td className="px-3 py-2">{KIND_LABELS[r.kind]}</td>
                    <td className="px-3 py-2 text-right font-medium tabular-nums">
                      {formatTwd(r.amount_twd)}
                    </td>
                    <td className="px-3 py-2 text-muted-foreground">
                      {r.account_last5 && `退至帳號末五碼 ${r.account_last5}　`}
                      {r.note}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
    </div>
  );
}
