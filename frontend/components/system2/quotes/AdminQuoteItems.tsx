"use client";

import { ExternalLink, Pencil, Store, Tag, Trash2 } from "pulsoicon-react";
import { useId, useState } from "react";

import StockBadge from "@/components/system2/products/StockBadge";
import SurchargeTerms from "@/components/system2/cards/SurchargeTerms";
import { WEIGHT_TYPE_LABEL } from "@/components/system2/products/ProductForm";
import SurchargeTermsFields, {
  surchargeDraftOf,
  surchargeInput,
  surchargeProblem,
} from "@/components/system2/products/SurchargeTermsFields";
import { INPUT } from "@/components/system2/seller/SellerDialogs";
import ConfirmDialog from "@/components/ui/ConfirmDialog";
import { formatDateTime, formatKrw, formatTwd } from "@/lib/format";
import { isApiError } from "@/lib/system2-api";
import type { AdminFinalPrice, AdminQuoteItem, AdminQuoteItemUpdate } from "@/lib/system2-domain";
import type { WeightType } from "@/lib/system2-types";

// 管理者報價的品項清單。金額全部來自後端（成本、建議售價、毛利都是後端算的），
// 這裡只顯示與送出管理者輸入的值（專案憲法第四條）。

export type ItemActions = {
  update: (itemId: number, body: AdminQuoteItemUpdate) => Promise<void>;
  remove: (itemId: number) => Promise<void>;
  setFinalPrice: (itemId: number, body: AdminFinalPrice) => Promise<void>;
  saveAsProduct: (itemId: number, listed: boolean) => Promise<void>;
};

export const twd = (value: string | number) => formatTwd(Number(value));
export const percent = (value: string | null) =>
  value === null ? "—" : `${(Number(value) * 100).toFixed(1)}%`;

export default function AdminQuoteItems({
  items,
  editable,
  actions,
}: {
  items: AdminQuoteItem[];
  editable: boolean;
  actions: ItemActions;
}) {
  const [editing, setEditing] = useState<number | null>(null);
  const [pricing, setPricing] = useState<AdminQuoteItem | null>(null);
  const [removing, setRemoving] = useState<AdminQuoteItem | null>(null);
  const [saving, setSaving] = useState<AdminQuoteItem | null>(null);
  const [listed, setListed] = useState(false);

  return (
    <section aria-labelledby="aq-items" className="flex flex-col gap-2">
      <h3 id="aq-items" className="font-serif text-lg font-bold">
        商品
      </h3>
      <ul className="flex flex-col divide-y divide-border rounded-md border border-border">
        {items.map((item) => (
          <li key={item.id} className="flex flex-col gap-2 px-3 py-3">
            <ItemSummary item={item} />
            {editing === item.id ? (
              <ItemEditForm
                item={item}
                onCancel={() => setEditing(null)}
                onSave={async (body) => {
                  await actions.update(item.id, body);
                  setEditing(null);
                }}
              />
            ) : (
              <div className="flex flex-wrap gap-1">
                {editable && (
                  <>
                    <SmallButton onClick={() => setEditing(item.id)} icon={<Pencil size={16} />}>
                      修改
                    </SmallButton>
                    <SmallButton onClick={() => setPricing(item)} icon={<Tag size={16} />}>
                      自訂售價
                    </SmallButton>
                    {items.length > 1 && (
                      <SmallButton
                        onClick={() => setRemoving(item)}
                        icon={<Trash2 size={16} />}
                        danger
                      >
                        移除
                      </SmallButton>
                    )}
                  </>
                )}
                {item.variant_id === null && (
                  <SmallButton
                    onClick={() => {
                      setListed(false);
                      setSaving(item);
                    }}
                    icon={<Store size={16} />}
                  >
                    新增至商品資料庫
                  </SmallButton>
                )}
              </div>
            )}
          </li>
        ))}
      </ul>

      <FinalPriceDialog
        item={pricing}
        onClose={() => setPricing(null)}
        onSubmit={async (body) => {
          await actions.setFinalPrice(pricing!.id, body);
          setPricing(null);
        }}
      />

      <ConfirmDialog
        open={removing !== null}
        title="移除品項"
        confirmLabel="移除"
        tone="danger"
        onClose={() => setRemoving(null)}
        onConfirm={async () => {
          await actions.remove(removing!.id);
          setRemoving(null);
        }}
      >
        <p>確定要從這張報價移除「{removing?.product_name}」嗎？報價會重新計算。</p>
      </ConfirmDialog>

      <ConfirmDialog
        open={saving !== null}
        title="新增至商品資料庫"
        confirmLabel="存進商品資料庫"
        onClose={() => setSaving(null)}
        onConfirm={async () => {
          await actions.saveAsProduct(saving!.id, listed);
          setSaving(null);
        }}
      >
        <p>
          把「{saving?.product_name}」存成正式商品，韓幣價格標記為管理者已確認。報價金額不會改變。
        </p>
        <label className="flex min-h-11 cursor-pointer items-center gap-2">
          <input
            type="checkbox"
            checked={listed}
            onChange={(e) => setListed(e.target.checked)}
            className="size-4 accent-primary"
          />
          同時上架到商品牆（不勾選的話，之後可在「商品管理」上架）
        </label>
      </ConfirmDialog>
    </section>
  );
}

function ItemSummary({ item }: { item: AdminQuoteItem }) {
  const complete = item.unit_price_krw !== null && item.unit_weight_g !== null;
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <p className="font-medium">
          {item.brand && <span className="text-muted-foreground">{item.brand} </span>}
          {item.product_name}
          <span className="text-muted-foreground"> · {item.spec}</span>
          {item.variant_id === null && (
            <span className="ml-1.5 rounded-sm bg-secondary-soft px-1.5 py-0.5 text-xs text-secondary-text">
              暫存商品
            </span>
          )}
          {item.high_risk && (
            <span className="ml-1.5 rounded-sm bg-warning-soft px-1.5 py-0.5 text-xs text-warning">
              高風險
            </span>
          )}
        </p>
        <p className="text-sm tabular-nums">
          × {item.qty}
          <span className="ml-2 font-bold">{complete ? formatTwd(item.line_price_twd) : "—"}</span>
        </p>
      </div>

      <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-sm sm:grid-cols-4">
        <Field label="韓幣單價">
          {item.unit_price_krw === null ? (
            <span className="text-danger">未填</span>
          ) : (
            <>
              {formatKrw(item.unit_price_krw)}
              {!item.price_confirmed && <span className="ml-1 text-xs text-warning">未確認</span>}
            </>
          )}
        </Field>
        <Field label="單件重量">
          {item.unit_weight_g === null ? (
            <span className="text-danger">未填</span>
          ) : (
            `${item.unit_weight_g} g（${WEIGHT_TYPE_LABEL[item.weight_type]}）`
          )}
        </Field>
        <Field label="建議售價／件">{complete ? formatTwd(item.suggested_unit_price_twd) : "—"}</Field>
        <Field label="報價／件">
          {complete ? (
            <>
              {formatTwd(item.final_unit_price_twd)}
              {item.final_price_override_twd !== null && (
                <span className="ml-1 text-xs text-primary">自訂</span>
              )}
            </>
          ) : (
            "—"
          )}
        </Field>
      </dl>

      {item.stock_status && (
        <StockBadge status={item.stock_status} checkedAt={item.stock_checked_at} />
      )}
      {item.surcharge && <SurchargeTerms terms={item.surcharge} compact />}

      {complete && (
        <details className="text-sm">
          <summary className="w-fit cursor-pointer text-secondary-text select-none">
            成本 {twd(item.total_cost_twd)}・毛利 {twd(item.gross_profit_twd)}（
            {percent(item.actual_margin)}，目標 {percent(item.target_margin)}）
          </summary>
          <dl className="mt-1.5 grid grid-cols-2 gap-x-4 gap-y-1 rounded-md bg-muted px-3 py-2 sm:grid-cols-3">
            <Field label="採購成本">{twd(item.purchase_cost_twd)}</Field>
            <Field label="國際運費">
              {twd(item.intl_freight_twd)}
              <span className="text-xs text-muted-foreground">
                {" "}
                （{item.freight_currency === "KRW" ? "₩" : "NT$"}
                {Number(item.freight_rate)}/kg）
              </span>
            </Field>
            <Field label="境內運費分攤">{twd(item.domestic_share_twd)}</Field>
            <Field label="包裝分攤">{twd(item.packaging_share_twd)}</Field>
            <Field label="其他成本分攤">{twd(item.other_share_twd)}</Field>
          </dl>
        </details>
      )}

      {item.price_changes.length > 0 && (
        <details className="text-sm">
          <summary className="w-fit cursor-pointer text-secondary-text select-none">
            改價紀錄（{item.price_changes.length}）
          </summary>
          <ul className="mt-1.5 flex flex-col gap-1">
            {item.price_changes.map((c) => (
              <li key={c.id} className="tabular-nums">
                {formatDateTime(c.changed_at)}：{formatTwd(c.old_price_twd)} →{" "}
                {c.new_price_twd === null ? "改回建議售價" : formatTwd(c.new_price_twd)}
                <span className="text-muted-foreground">（{c.reason}）</span>
              </li>
            ))}
          </ul>
        </details>
      )}

      {item.source_url && (
        <a
          href={item.source_url}
          target="_blank"
          rel="noopener noreferrer"
          className="flex w-fit items-center gap-1 text-sm text-secondary-text hover:underline"
        >
          <ExternalLink size={14} strokeWidth={1.75} aria-hidden />
          商品頁（{formatDateTime(item.checked_at)} 查詢）
        </a>
      )}
    </div>
  );
}

function ItemEditForm({
  item,
  onSave,
  onCancel,
}: {
  item: AdminQuoteItem;
  onSave: (body: AdminQuoteItemUpdate) => Promise<void>;
  onCancel: () => void;
}) {
  const id = useId();
  const [qty, setQty] = useState(String(item.qty));
  const [price, setPrice] = useState(item.unit_price_krw === null ? "" : String(item.unit_price_krw));
  const [weight, setWeight] = useState(item.unit_weight_g === null ? "" : String(item.unit_weight_g));
  const [weightType, setWeightType] = useState<WeightType>(item.weight_type);
  const [highRisk, setHighRisk] = useState(item.high_risk);
  const [spec, setSpec] = useState(item.spec);
  const [surcharge, setSurcharge] = useState(() => surchargeDraftOf(item.surcharge));
  const surchargeError = surchargeProblem(surcharge);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // 只送有改的欄位；格式不對的數字交給後端回錯誤
  function changes(): AdminQuoteItemUpdate {
    const body: AdminQuoteItemUpdate = {};
    if (qty !== String(item.qty)) body.qty = Number(qty);
    if (price !== "" && price !== String(item.unit_price_krw)) body.price_krw = Number(price);
    // 價格還沒確認時，原值再送一次就是「管理者確認這個價格」
    if (price !== "" && !item.price_confirmed) body.price_krw = Number(price);
    if (
      weight !== "" &&
      (weight !== String(item.unit_weight_g) || weightType !== item.weight_type)
    ) {
      body.weight = { weight_g: Number(weight), weight_type: weightType, weight_source: "管理者輸入" };
    }
    if (highRisk !== item.high_risk) body.high_risk = highRisk;
    if (spec.trim() !== item.spec) body.spec = spec.trim();
    // 超重補款條件有改才送；null＝拿掉這張報價的條件（只改這張，不改商品規格）
    const terms = surchargeInput(surcharge);
    if (JSON.stringify(terms) !== JSON.stringify(surchargeInput(surchargeDraftOf(item.surcharge)))) {
      body.surcharge = terms;
    }
    return body;
  }
  const body = changes();
  const dirty = Object.keys(body).length > 0;

  async function submit() {
    setSubmitting(true);
    setError(null);
    try {
      await onSave(body);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form
      className="flex flex-col gap-3 rounded-md border border-border bg-background p-3"
      onSubmit={(e) => {
        e.preventDefault();
        if (dirty && !surchargeError) void submit();
      }}
    >
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        <Labeled id={`${id}-qty`} label="數量">
          <input id={`${id}-qty`} inputMode="numeric" value={qty} onChange={(e) => setQty(e.target.value.trim())} className={`${INPUT} tabular-nums`} />
        </Labeled>
        <Labeled id={`${id}-price`} label="韓幣單價（₩）">
          <input id={`${id}-price`} inputMode="numeric" value={price} onChange={(e) => setPrice(e.target.value.trim())} className={`${INPUT} tabular-nums`} />
        </Labeled>
        <Labeled id={`${id}-spec`} label="規格">
          <input id={`${id}-spec`} value={spec} onChange={(e) => setSpec(e.target.value)} className={INPUT} />
        </Labeled>
        <Labeled id={`${id}-weight`} label="單件重量（g）">
          <input id={`${id}-weight`} inputMode="numeric" value={weight} onChange={(e) => setWeight(e.target.value.trim())} className={`${INPUT} tabular-nums`} />
        </Labeled>
        <Labeled id={`${id}-wtype`} label="重量類型">
          <select id={`${id}-wtype`} value={weightType} onChange={(e) => setWeightType(e.target.value as WeightType)} className={`${INPUT} cursor-pointer`}>
            {(Object.keys(WEIGHT_TYPE_LABEL) as WeightType[]).map((t) => (
              <option key={t} value={t}>
                {WEIGHT_TYPE_LABEL[t]}
              </option>
            ))}
          </select>
        </Labeled>
        <label className="flex min-h-11 cursor-pointer items-center gap-2 self-end text-sm">
          <input type="checkbox" checked={highRisk} onChange={(e) => setHighRisk(e.target.checked)} className="size-4 accent-primary" />
          高風險商品（用高風險毛利率）
        </label>
      </div>
      <SurchargeTermsFields
        value={surcharge}
        onChange={setSurcharge}
        hint={
          item.variant_id === null
            ? "存進商品資料庫時，這個條件也會成為規格的預設條件。"
            : "只改這張報價；商品規格上的條件要到商品管理修改。"
        }
      />
      {surchargeError && <p className="text-sm text-danger">{surchargeError}</p>}
      {!item.price_confirmed && item.unit_price_krw !== null && (
        <p className="text-sm text-warning">韓幣價格尚未確認：核對官網後按「儲存」即視為管理者確認。</p>
      )}
      {error && (
        <p role="alert" className="rounded-md bg-danger-soft px-3 py-2 text-sm text-danger">
          {error}
        </p>
      )}
      <div className="flex justify-end gap-2">
        <button type="button" onClick={onCancel} disabled={submitting} className="press min-h-11 cursor-pointer rounded-md border border-border-strong bg-card px-4 font-medium hover:bg-muted disabled:opacity-50">
          取消
        </button>
        <button type="submit" disabled={submitting || !dirty || surchargeError !== null} className="press min-h-11 cursor-pointer rounded-md bg-primary px-4 font-medium text-on-primary hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-50">
          {submitting ? "儲存中…" : "儲存並重新計算"}
        </button>
      </div>
    </form>
  );
}

function FinalPriceDialog({
  item,
  onClose,
  onSubmit,
}: {
  item: AdminQuoteItem | null;
  onClose: () => void;
  onSubmit: (body: AdminFinalPrice) => Promise<void>;
}) {
  const id = useId();
  const [price, setPrice] = useState("");
  const [reason, setReason] = useState("");
  const [belowCost, setBelowCost] = useState(false); // 後端回「低於成本」後才出現的再確認
  const [allowBelowCost, setAllowBelowCost] = useState(false);
  const [lastItem, setLastItem] = useState<AdminQuoteItem | null>(null);

  // 換一個品項打開時清空欄位（在 render 時比對，避免 effect 裡 setState）
  if (item !== lastItem) {
    setLastItem(item);
    if (item) {
      setPrice(item.final_price_override_twd === null ? "" : String(item.final_price_override_twd));
      setReason("");
      setBelowCost(false);
      setAllowBelowCost(false);
    }
  }

  const reverting = price === "";
  const canRevert = item?.final_price_override_twd !== null;

  return (
    <ConfirmDialog
      open={item !== null}
      title="自訂售價"
      confirmLabel={reverting ? "改回建議售價" : "儲存售價"}
      confirmDisabled={!reason.trim() || (reverting && !canRevert) || (belowCost && !allowBelowCost)}
      onClose={onClose}
      onConfirm={async () => {
        try {
          await onSubmit({
            unit_price_twd: reverting ? null : Number(price),
            reason: reason.trim(),
            allow_below_cost: allowBelowCost,
          });
        } catch (e) {
          if (isApiError(e) && e.code === "below_cost") setBelowCost(true);
          throw e;
        }
      }}
    >
      {item && (
        <>
          <p>
            {item.product_name}・{item.spec}：建議售價 {formatTwd(item.suggested_unit_price_twd)}／件，
            目前 {formatTwd(item.final_unit_price_twd)}／件。
          </p>
          <Labeled id={`${id}-price`} label="每件售價（NT$，留空＝改回建議售價）">
            <input
              id={`${id}-price`}
              inputMode="numeric"
              value={price}
              onChange={(e) => {
                setPrice(e.target.value.trim());
                // 換了價格就要重新由後端判斷是否低於成本
                setBelowCost(false);
                setAllowBelowCost(false);
              }}
              className={`${INPUT} tabular-nums`}
            />
          </Labeled>
          <Labeled id={`${id}-reason`} label="修改原因（必填，會留紀錄）">
            <input id={`${id}-reason`} value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} placeholder="例如 熱門款、老客戶優惠" className={INPUT} />
          </Labeled>
          {belowCost && (
            <label className="flex min-h-11 cursor-pointer items-center gap-2 rounded-md bg-warning-soft px-3 text-warning">
              <input type="checkbox" checked={allowBelowCost} onChange={(e) => setAllowBelowCost(e.target.checked)} className="size-4 accent-primary" />
              我知道這個售價低於成本，仍要這樣報價
            </label>
          )}
        </>
      )}
    </ConfirmDialog>
  );
}

export function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="tabular-nums">{children}</dd>
    </div>
  );
}

export function Labeled({ id, label, children }: { id: string; label: string; children: React.ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <label htmlFor={id} className="text-sm font-medium">
        {label}
      </label>
      {children}
    </div>
  );
}

function SmallButton({
  onClick,
  icon,
  danger = false,
  children,
}: {
  onClick: () => void;
  icon: React.ReactNode;
  danger?: boolean;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`press flex min-h-9 cursor-pointer items-center gap-1 rounded-md px-2.5 text-sm font-medium ${
        danger ? "text-danger hover:bg-danger-soft" : "text-secondary-text hover:bg-muted"
      }`}
    >
      <span aria-hidden className="[&_svg]:stroke-[1.75]">
        {icon}
      </span>
      {children}
    </button>
  );
}
