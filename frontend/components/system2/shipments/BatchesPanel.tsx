"use client";

import { Boxes, Inbox, TriangleAlert } from "pulsoicon-react";
import { useEffect, useId, useState } from "react";

import { formatGrams } from "@/components/system2/shipments/OrderWeights";
import { INPUT } from "@/components/system2/seller/SellerDialogs";
import Badge from "@/components/ui/Badge";
import ConfirmDialog from "@/components/ui/ConfirmDialog";
import { formatDateTime, formatTwd } from "@/lib/format";
import type { BadgeTone } from "@/lib/labels";
import { client } from "@/lib/system2-client";
import type {
  BatchSettlementPreview,
  SellerOrder,
  ShippingBatch,
} from "@/lib/system2-domain";

// 集運批次（docs/11 第 4 節）：建立、寄出、結算、分攤。
// 能不能寄出、結算由後端的 can_* 與 ship_blockers 決定；預期帳單與分攤都是後端算的。

const krw = new Intl.NumberFormat("zh-TW");
const formatKrw = (n: number) => `₩${krw.format(n)}`;

const STATUS: Record<
  ShippingBatch["status"],
  { label: string; tone: BadgeTone }
> = {
  open: { label: "收集中", tone: "warning" },
  shipped: { label: "已寄出，待結算", tone: "info" },
  settled: { label: "已結算", tone: "success" },
};

export default function BatchesPanel({
  batches,
  onChange,
  onNotice,
}: {
  batches: ShippingBatch[];
  onChange: () => void; // 批次或訂單變了：重新讀兩份
  onNotice: (message: string) => void;
}) {
  const [shipping, setShipping] = useState<ShippingBatch | null>(null);
  const [settling, setSettling] = useState<{
    batch: ShippingBatch;
    mode: "settle" | "correct";
  } | null>(null);
  const [removing, setRemoving] = useState<{
    batch: ShippingBatch;
    orderId: number;
  } | null>(null);

  if (batches.length === 0)
    return (
      <p className="flex flex-col items-center gap-2 rounded-lg border border-dashed border-border-strong px-4 py-12 text-center text-muted-foreground">
        <Inbox size={28} strokeWidth={1.5} aria-hidden />
        還沒有集運批次。到「韓國倉已收貨」或「等待集運」勾選訂單，按「加入集運批次」。
      </p>
    );

  return (
    <div className="flex flex-col gap-3">
      {batches.map((batch) => (
        <BatchCard
          key={batch.id}
          batch={batch}
          onShip={() => setShipping(batch)}
          onSettle={(mode) => setSettling({ batch, mode })}
          onRemove={(orderId) => setRemoving({ batch, orderId })}
          onDelete={async () => {
            await client.deleteBatch(batch.id);
            onNotice(`已刪除集運批次 #${batch.id}。`);
            onChange();
          }}
        />
      ))}

      <ConfirmDialog
        open={shipping !== null}
        title={`批次 #${shipping?.id ?? ""} 寄出`}
        confirmLabel="批次寄出"
        onClose={() => setShipping(null)}
        onConfirm={async () => {
          if (!shipping) return;
          const b = await client.shipBatch(shipping.id);
          setShipping(null);
          onNotice(
            `批次 #${b.id} 已寄出，${b.orders.length} 筆訂單改成「已寄往台灣」，已通知顧客。`,
          );
          onChange();
        }}
      >
        {shipping && (
          <p>
            {shipping.orders.length} 筆訂單、實際總重{" "}
            {formatGrams(shipping.total_weight_g)}
            一起改成「已寄往台灣」。任何一筆不能更新時整批都不改；寄出後不能再加減訂單。
          </p>
        )}
      </ConfirmDialog>

      <ConfirmDialog
        open={removing !== null}
        title="移出批次"
        confirmLabel="移出"
        onClose={() => setRemoving(null)}
        onConfirm={async () => {
          if (!removing) return;
          await client.removeFromBatch(removing.batch.id, removing.orderId);
          setRemoving(null);
          onNotice(
            `已把 #${removing.orderId} 移出批次 #${removing.batch.id}。`,
          );
          onChange();
        }}
      >
        <p>
          訂單 #{removing?.orderId}{" "}
          移出後物流維持「等待集運」，之後可以加進別的批次。
        </p>
      </ConfirmDialog>

      <SettleDialog
        target={settling}
        onClose={() => setSettling(null)}
        onDone={(b, mode) => {
          setSettling(null);
          onNotice(
            mode === "settle"
              ? `批次 #${b.id} 已結算，運費已分攤到 ${b.allocations.length} 個品項。`
              : `已修正批次 #${b.id} 的結算。`,
          );
          onChange();
        }}
      />
    </div>
  );
}

function BatchCard({
  batch,
  onShip,
  onSettle,
  onRemove,
  onDelete,
}: {
  batch: ShippingBatch;
  onShip: () => void;
  onSettle: (mode: "settle" | "correct") => void;
  onRemove: (orderId: number) => void;
  onDelete: () => Promise<void>;
}) {
  const status = STATUS[batch.status];
  const allocated = new Map(batch.allocations.map((a) => [a.order_item_id, a]));
  return (
    <article
      aria-label={`集運批次 ${batch.id}`}
      className="flex flex-col gap-3 rounded-lg border border-border bg-card p-4 shadow-sm"
    >
      <header className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <Boxes
          size={18}
          strokeWidth={1.75}
          aria-hidden
          className="text-secondary-text"
        />
        <span className="font-medium tabular-nums">批次 #{batch.id}</span>
        <Badge tone={status.tone}>{status.label}</Badge>
        {batch.note && (
          <span className="text-sm text-muted-foreground">{batch.note}</span>
        )}
        <span className="ml-auto text-xs text-muted-foreground tabular-nums">
          {batch.settled_at
            ? `結算 ${formatDateTime(batch.settled_at)}`
            : batch.shipped_at
              ? `寄出 ${formatDateTime(batch.shipped_at)}`
              : `建立 ${formatDateTime(batch.created_at)}`}
        </span>
      </header>

      <ul className="flex flex-col gap-2 text-sm">
        {batch.orders.map((o) => (
          <li
            key={o.id}
            className="flex flex-col gap-0.5 rounded-md bg-background px-3 py-2"
          >
            <span className="flex flex-wrap items-center gap-2">
              <span className="text-muted-foreground tabular-nums">
                #{o.id}
              </span>
              <span className="font-medium">{o.customer_name}</span>
              <span className="text-xs text-muted-foreground">
                {o.logistics_label}
              </span>
              {batch.can_edit && (
                <button
                  type="button"
                  onClick={() => onRemove(o.id)}
                  className="press ml-auto min-h-9 cursor-pointer rounded-md px-2 text-xs font-medium text-secondary-text hover:bg-muted"
                >
                  移出
                </button>
              )}
            </span>
            {o.items.map((i) => {
              const a = allocated.get(i.order_item_id);
              return (
                <span
                  key={i.order_item_id}
                  className="flex flex-wrap gap-x-2 text-muted-foreground"
                >
                  <span className="text-foreground">
                    {i.name} × {i.qty}
                  </span>
                  <span
                    className={
                      i.actual_weight_g === null
                        ? "text-warning"
                        : "tabular-nums"
                    }
                  >
                    {i.actual_weight_g === null
                      ? "未記錄重量"
                      : formatGrams(i.actual_weight_g)}
                  </span>
                  {a && (
                    <span className="tabular-nums">
                      分攤運費 {formatKrw(a.cost_krw)}（
                      {formatTwd(Math.round(Number(a.cost_twd)))}，除數{" "}
                      {a.divisor}）
                    </span>
                  )}
                </span>
              );
            })}
          </li>
        ))}
      </ul>

      <dl className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
        <div className="flex gap-1.5">
          <dt className="text-muted-foreground">實際總重</dt>
          <dd className="tabular-nums">{formatGrams(batch.total_weight_g)}</dd>
        </div>
        {batch.chargeable_kg !== null && (
          <div className="flex gap-1.5">
            <dt className="text-muted-foreground">計費重量（進位）</dt>
            <dd className="tabular-nums">{batch.chargeable_kg} kg</dd>
          </div>
        )}
        {batch.expected_cost_krw !== null && (
          <div className="flex gap-1.5">
            <dt className="text-muted-foreground">預期帳單</dt>
            <dd className="tabular-nums">
              {formatKrw(batch.expected_cost_krw)}
            </dd>
          </div>
        )}
        {batch.actual_cost_krw !== null && (
          <div className="flex gap-1.5">
            <dt className="text-muted-foreground">帳單</dt>
            <dd className="font-bold tabular-nums">
              {formatKrw(batch.actual_cost_krw)}（{batch.billed_kg} kg）
            </dd>
          </div>
        )}
      </dl>

      {batch.bill_reason && (
        <p className="rounded-md bg-muted px-3 py-2 text-sm">
          <span className="text-muted-foreground">帳單說明：</span>
          {batch.bill_reason}
        </p>
      )}

      {batch.status === "open" && batch.ship_blockers.length > 0 && (
        <ul className="flex flex-col gap-1 rounded-md bg-warning-soft px-3 py-2 text-sm text-warning">
          {batch.ship_blockers.map((b) => (
            <li key={b} className="flex items-start gap-2">
              <TriangleAlert
                size={16}
                strokeWidth={1.75}
                aria-hidden
                className="mt-0.5 shrink-0"
              />
              {b}
            </li>
          ))}
        </ul>
      )}

      {batch.settlements.length > 1 && (
        <details className="text-sm">
          <summary className="cursor-pointer text-muted-foreground">
            結算紀錄（{batch.settlements.length} 次）
          </summary>
          <ol className="mt-1 flex flex-col gap-0.5 tabular-nums">
            {batch.settlements.map((s) => (
              <li key={s.at}>
                {formatDateTime(s.at)}：{formatKrw(s.actual_cost_krw)}（
                {s.billed_kg} kg）{s.reason && `，${s.reason}`}
              </li>
            ))}
          </ol>
        </details>
      )}

      {(batch.can_ship ||
        batch.can_settle ||
        batch.can_correct ||
        (batch.can_edit && batch.orders.length === 0)) && (
        <div className="flex flex-wrap justify-end gap-2 border-t border-border pt-3">
          {batch.can_edit && batch.orders.length === 0 && (
            <button
              type="button"
              onClick={() => void onDelete()}
              className="press min-h-11 cursor-pointer rounded-md border border-border-strong bg-card px-4 text-sm font-medium hover:bg-muted"
            >
              刪除空批次
            </button>
          )}
          {batch.can_correct && (
            <button
              type="button"
              onClick={() => onSettle("correct")}
              className="press min-h-11 cursor-pointer rounded-md border border-border-strong bg-card px-4 text-sm font-medium hover:bg-muted"
            >
              修正結算
            </button>
          )}
          {batch.can_ship && (
            <button
              type="button"
              onClick={onShip}
              className="press min-h-11 cursor-pointer rounded-md bg-primary px-4 text-sm font-medium text-on-primary hover:bg-primary-hover"
            >
              批次寄出
            </button>
          )}
          {batch.can_settle && (
            <button
              type="button"
              onClick={() => onSettle("settle")}
              className="press min-h-11 cursor-pointer rounded-md bg-primary px-4 text-sm font-medium text-on-primary hover:bg-primary-hover"
            >
              結算
            </button>
          )}
        </div>
      )}
    </article>
  );
}

// ─────────────────────────── 結算／修正結算 ───────────────────────────

function SettleDialog({
  target,
  onClose,
  onDone,
}: {
  target: { batch: ShippingBatch; mode: "settle" | "correct" } | null;
  onClose: () => void;
  onDone: (batch: ShippingBatch, mode: "settle" | "correct") => void;
}) {
  return (
    <SettleContent
      key={target ? `${target.batch.id}-${target.mode}` : "closed"}
      target={target}
      onClose={onClose}
      onDone={onDone}
    />
  );
}

function SettleContent({
  target,
  onClose,
  onDone,
}: {
  target: { batch: ShippingBatch; mode: "settle" | "correct" } | null;
  onClose: () => void;
  onDone: (batch: ShippingBatch, mode: "settle" | "correct") => void;
}) {
  const kgId = useId();
  const costId = useId();
  const reasonId = useId();
  const batch = target?.batch ?? null;
  const correcting = target?.mode === "correct";
  const [kg, setKg] = useState(
    String(batch?.billed_kg ?? batch?.chargeable_kg ?? ""),
  );
  const [cost, setCost] = useState(
    String(batch?.actual_cost_krw ?? batch?.expected_cost_krw ?? ""),
  );
  const [accept, setAccept] = useState(false);
  const [reason, setReason] = useState("");
  const [preview, setPreview] = useState<BatchSettlementPreview | null>(null);
  const [error, setError] = useState<string | null>(null);

  const kgNum = Math.floor(Number(kg));
  const costNum = Math.floor(Number(cost));
  const valid =
    kgNum >= 1 && Number.isFinite(costNum) && costNum >= 0 && cost !== "";

  // 填的數字一變就向後端試算預期帳單與分攤（金額不在前端算）
  useEffect(() => {
    if (!batch || !valid) return;
    let cancelled = false;
    const timer = setTimeout(() => {
      client
        .settlementPreview(batch.id, kgNum, costNum)
        .then((p) => {
          if (cancelled) return;
          setPreview(p);
          setError(null);
        })
        .catch((e: Error) => {
          if (!cancelled) setError(e.message);
        });
    }, 250);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [batch, kgNum, costNum, valid]);

  const differs =
    preview !== null &&
    (preview.difference_krw !== 0 ||
      preview.billed_kg !== preview.chargeable_kg);
  const needReason = correcting || differs;
  const ready =
    valid &&
    preview !== null &&
    (!differs || correcting || accept) &&
    (!needReason || reason.trim().length > 0);

  return (
    <ConfirmDialog
      open={target !== null}
      title={
        correcting
          ? `修正批次 #${batch?.id ?? ""} 的結算`
          : `結算批次 #${batch?.id ?? ""}`
      }
      confirmLabel={correcting ? "修正結算" : "結算"}
      confirmDisabled={!ready}
      onClose={onClose}
      onConfirm={async () => {
        if (!batch) return;
        const body = {
          billed_kg: kgNum,
          actual_cost_krw: costNum,
          reason: reason.trim(),
        };
        const b = correcting
          ? await client.correctSettlement(batch.id, body)
          : await client.settleBatch(batch.id, {
              ...body,
              accept_difference: accept,
            });
        onDone(b, correcting ? "correct" : "settle");
      }}
    >
      <p className="text-muted-foreground">
        填集運帳單上的計費公斤數與金額（韓幣）。運費照實際重量分攤到每個品項，換台幣用各訂單接單鎖價時的除數。
      </p>
      <div className="flex flex-wrap gap-3">
        <label htmlFor={kgId} className="flex flex-col gap-1 font-medium">
          計費公斤數
          <input
            id={kgId}
            type="number"
            min={1}
            inputMode="numeric"
            value={kg}
            onChange={(e) => setKg(e.target.value)}
            className={`${INPUT} w-28 text-right tabular-nums`}
          />
        </label>
        <label htmlFor={costId} className="flex flex-col gap-1 font-medium">
          帳單金額（₩）
          <input
            id={costId}
            type="number"
            min={0}
            inputMode="numeric"
            value={cost}
            onChange={(e) => setCost(e.target.value)}
            className={`${INPUT} w-40 text-right tabular-nums`}
          />
        </label>
      </div>
      {error && <p className="text-danger">{error}</p>}
      {preview && (
        <div className="flex flex-col gap-2 rounded-md border border-border p-3 text-sm">
          <p>
            程式算的預期帳單：實際總重 {formatGrams(preview.total_weight_g)}
            ，進位為 {preview.chargeable_kg} kg，
            <span className="font-medium tabular-nums">
              {formatKrw(preview.expected_cost_krw)}
            </span>
          </p>
          {differs && (
            <p className="flex items-start gap-2 text-warning">
              <TriangleAlert
                size={16}
                strokeWidth={1.75}
                aria-hidden
                className="mt-0.5 shrink-0"
              />
              帳單和預期不同（差 {formatKrw(preview.difference_krw)}
              {preview.billed_kg !== preview.chargeable_kg &&
                `，計費 ${preview.billed_kg} kg`}
              ）。帳單才是事實，請確認後寫原因。
            </p>
          )}
          <table className="w-full text-left tabular-nums">
            <thead className="text-muted-foreground">
              <tr>
                <th scope="col" className="py-1 font-normal">
                  品項
                </th>
                <th scope="col" className="py-1 pl-3 text-right font-normal">
                  重量
                </th>
                <th scope="col" className="py-1 pl-3 text-right font-normal">
                  分攤
                </th>
              </tr>
            </thead>
            <tbody>
              {preview.allocations.map((a) => (
                <tr key={a.order_item_id} className="border-t border-border">
                  <td className="py-1">
                    #{a.order_id} {a.name}
                  </td>
                  <td className="py-1 pl-3 text-right align-top whitespace-nowrap">
                    {formatGrams(a.weight_g)}
                  </td>
                  <td className="py-1 pl-3 text-right align-top whitespace-nowrap">
                    {formatKrw(a.cost_krw)}
                    <span className="block text-xs text-muted-foreground">
                      {formatTwd(Math.round(Number(a.cost_twd)))}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {differs && !correcting && (
        <label className="flex min-h-11 cursor-pointer items-center gap-2">
          <input
            type="checkbox"
            checked={accept}
            onChange={(e) => setAccept(e.target.checked)}
            className="size-5 accent-primary"
          />
          以帳單為準
        </label>
      )}
      {needReason && (
        <>
          <label htmlFor={reasonId} className="font-medium">
            {correcting ? "修正原因（必填）" : "和預期不同的原因（必填）"}
          </label>
          <textarea
            id={reasonId}
            rows={2}
            maxLength={300}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder={
              correcting
                ? "例如：帳單金額輸入錯誤。"
                : "例如：集運商加收燃油附加費。"
            }
            className={`${INPUT} resize-y py-2.5`}
          />
        </>
      )}
      <p className="text-muted-foreground">
        結算後數字鎖住，批次裡的品項不能再改重量；顧客的金額不受影響。
      </p>
    </ConfirmDialog>
  );
}

// ─────────────────────────── 加入集運批次 ───────────────────────────

export function JoinBatchDialog({
  orders,
  openBatches,
  onClose,
  onDone,
}: {
  orders: SellerOrder[];
  openBatches: ShippingBatch[];
  onClose: () => void;
  onDone: (batch: ShippingBatch) => void;
}) {
  return (
    <JoinBatchContent
      key={orders.map((o) => o.id).join(",") || "closed"}
      orders={orders}
      openBatches={openBatches}
      onClose={onClose}
      onDone={onDone}
    />
  );
}

function JoinBatchContent({
  orders,
  openBatches,
  onClose,
  onDone,
}: {
  orders: SellerOrder[];
  openBatches: ShippingBatch[];
  onClose: () => void;
  onDone: (batch: ShippingBatch) => void;
}) {
  const noteId = useId();
  const [target, setTarget] = useState<string>("new");
  const [note, setNote] = useState("");
  return (
    <ConfirmDialog
      open={orders.length > 0}
      title="加入集運批次"
      confirmLabel={target === "new" ? "建立批次" : "加入批次"}
      onClose={onClose}
      onConfirm={async () => {
        const ids = orders.map((o) => o.id);
        onDone(
          target === "new"
            ? await client.createBatch(ids, note.trim())
            : await client.addToBatch(Number(target), ids),
        );
      }}
    >
      <p>
        {orders.length} 筆訂單（{orders.map((o) => `#${o.id}`).join("、")}
        ）加入批次後物流改成「等待集運」，
        之後用「批次寄出」一起改成已寄往台灣。任何一筆不能加入時整批都不改。
      </p>
      <fieldset className="flex flex-col gap-1.5">
        <legend className="mb-1 font-medium">加到</legend>
        <label className="flex min-h-11 cursor-pointer items-center gap-2">
          <input
            type="radio"
            name="batch-target"
            checked={target === "new"}
            onChange={() => setTarget("new")}
            className="size-5 accent-primary"
          />
          建立新批次
        </label>
        {openBatches.map((b) => (
          <label
            key={b.id}
            className="flex min-h-11 cursor-pointer items-center gap-2"
          >
            <input
              type="radio"
              name="batch-target"
              checked={target === String(b.id)}
              onChange={() => setTarget(String(b.id))}
              className="size-5 accent-primary"
            />
            批次 #{b.id}（{b.orders.length} 筆{b.note && `，${b.note}`}）
          </label>
        ))}
      </fieldset>
      {target === "new" && (
        <>
          <label htmlFor={noteId} className="font-medium">
            備註（選填）
          </label>
          <input
            id={noteId}
            maxLength={300}
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="例如：12 月第一批、EMS"
            className={INPUT}
          />
        </>
      )}
    </ConfirmDialog>
  );
}
