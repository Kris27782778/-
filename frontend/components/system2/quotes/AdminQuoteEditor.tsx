"use client";

import { Ban, CircleAlert, CircleCheck, RefreshCw, TriangleAlert } from "pulsoicon-react";
import { useCallback, useId, useState } from "react";

import AdminQuoteItems, {
  Field,
  Labeled,
  percent,
  twd,
} from "@/components/system2/quotes/AdminQuoteItems";
import QuoteLinkPanel from "@/components/system2/quotes/QuoteLinkPanel";
import { INPUT } from "@/components/system2/seller/SellerDialogs";
import Badge from "@/components/ui/Badge";
import ConfirmDialog from "@/components/ui/ConfirmDialog";
import { ErrorBox } from "@/components/ui/PageHeader";
import { formatDateTime, formatTwd } from "@/lib/format";
import { adminQuoteLabel, adminQuoteTone } from "@/lib/labels";
import { client } from "@/lib/system2-client";
import type { AdminQuote, AdminQuoteUpdate, FreightCurrency } from "@/lib/system2-domain";
import { useLoad } from "@/lib/use-load";

// 可編輯的管理者報價卡：商品、成本、報價三區。
// 每次修改都送到後端重算並存成草稿；確認報價只能由管理者在這裡按按鈕（AI 不能確認）。
// 金額、毛利、能不能確認（confirm_blockers）全部以後端回傳為準（專案憲法第四條）。

const EDITABLE = new Set(["draft", "estimated"]); // 只決定要不要顯示編輯按鈕，後端會再檢查

export default function AdminQuoteEditor({
  quoteId,
  refreshKey = 0,
  onChanged,
}: {
  quoteId: number;
  refreshKey?: number; // AI 改了報價後加一，重新讀取
  onChanged?: (quote: AdminQuote) => void;
}) {
  // refreshKey 放進依賴：AI 在聊天裡改了報價，右邊要跟著更新
  const load = useCallback(() => client.adminQuote(quoteId), [quoteId, refreshKey]); // eslint-disable-line react-hooks/exhaustive-deps
  const { data: quote, error, reload, setData } = useLoad(load);
  const [confirming, setConfirming] = useState(false);
  const [cancelling, setCancelling] = useState(false);

  const apply = useCallback(
    async (call: () => Promise<AdminQuote>) => {
      const next = await call();
      setData(next);
      onChanged?.(next);
    },
    [setData, onChanged],
  );

  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!quote) return <p className="py-8 text-center text-sm text-muted-foreground">讀取報價中…</p>;

  const editable = EDITABLE.has(quote.status);
  const id = quote.id;

  return (
    <article className="flex flex-col gap-5 rounded-lg border border-border bg-card p-4 shadow-md">
      <header className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex flex-col gap-1">
          <h2 className="flex flex-wrap items-center gap-2 font-serif text-xl font-bold">
            報價 #{quote.id}
            <Badge tone={adminQuoteTone(quote.status)} withIcon>
              {adminQuoteLabel(quote.status)}
            </Badge>
          </h2>
          <p className="text-sm text-muted-foreground">
            {quote.customer_label || "未填顧客稱呼"}・更新於 {formatDateTime(quote.updated_at)}
            {quote.valid_until && <>・有效至 {formatDateTime(quote.valid_until)}</>}
          </p>
        </div>
        <button
          type="button"
          onClick={reload}
          className="press flex min-h-11 cursor-pointer items-center gap-1.5 rounded-md px-3 text-sm font-medium hover:bg-muted"
        >
          <RefreshCw size={16} strokeWidth={1.75} aria-hidden />
          重新讀取
        </button>
      </header>

      <Notes quote={quote} />

      <AdminQuoteItems
        items={quote.items}
        editable={editable}
        actions={{
          update: (itemId, body) => apply(() => client.updateAdminQuoteItem(id, itemId, body)),
          remove: (itemId) => apply(() => client.removeAdminQuoteItem(id, itemId)),
          setFinalPrice: (itemId, body) =>
            apply(() => client.setAdminQuoteFinalPrice(id, itemId, body)),
          saveAsProduct: (itemId, listed) =>
            apply(() => client.saveAdminQuoteItemAsProduct(id, itemId, listed)),
        }}
      />

      <CostSection
        key={quote.updated_at} // 後端更新後重設表單，顯示重算後的值
        quote={quote}
        editable={editable}
        onSave={(body) => apply(() => client.updateAdminQuote(id, body))}
      />

      <Totals quote={quote} />

      <QuoteLinkPanel quote={quote} apply={apply} />

      {editable && (
        <footer className="flex flex-wrap justify-end gap-2 border-t border-border pt-4">
          <button
            type="button"
            onClick={() => setCancelling(true)}
            className="press flex min-h-11 cursor-pointer items-center gap-1.5 rounded-md px-4 font-medium text-danger hover:bg-danger-soft"
          >
            <Ban size={18} strokeWidth={1.75} aria-hidden />
            取消報價
          </button>
          <button
            type="button"
            onClick={() => setConfirming(true)}
            disabled={quote.confirm_blockers.length > 0}
            title={quote.confirm_blockers.length > 0 ? "請先處理上方「確認前要處理」的項目" : undefined}
            className="press flex min-h-11 cursor-pointer items-center gap-1.5 rounded-md bg-primary px-4 font-medium text-on-primary hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-50"
          >
            <CircleCheck size={18} strokeWidth={1.75} aria-hidden />
            確認報價
          </button>
        </footer>
      )}

      <ConfirmDialog
        open={confirming}
        title="確認報價"
        confirmLabel="確認報價"
        onClose={() => setConfirming(false)}
        onConfirm={async () => {
          await apply(() => client.confirmAdminQuote(id));
          setConfirming(false);
        }}
      >
        <p>
          確認後報價金額固定為 <strong className="tabular-nums">{formatTwd(quote.price_twd)}</strong>
          （訂金 {formatTwd(quote.deposit_twd)}），之後改設定也不會變動；有效 {quote.valid_days} 天。
        </p>
      </ConfirmDialog>

      <ConfirmDialog
        open={cancelling}
        title="取消報價"
        confirmLabel="取消這張報價"
        tone="danger"
        onClose={() => setCancelling(false)}
        onConfirm={async () => {
          await apply(() => client.cancelAdminQuote(id));
          setCancelling(false);
        }}
      >
        <p>取消後不能再修改或確認。</p>
      </ConfirmDialog>
    </article>
  );
}

function Notes({ quote }: { quote: AdminQuote }) {
  const blockers = EDITABLE.has(quote.status) ? quote.confirm_blockers : [];
  if (blockers.length === 0 && quote.warnings.length === 0) return null;
  return (
    <div className="flex flex-col gap-2 text-sm">
      {blockers.length > 0 && (
        <div className="rounded-md border border-warning/30 bg-warning-soft px-3 py-2 text-warning">
          <p className="flex items-center gap-1.5 font-bold">
            <TriangleAlert size={16} strokeWidth={1.75} aria-hidden />
            確認前要處理
          </p>
          <ul className="mt-1 list-disc pl-6">
            {blockers.map((b) => (
              <li key={b}>{b}</li>
            ))}
          </ul>
        </div>
      )}
      {quote.warnings.length > 0 && (
        <div className="rounded-md bg-secondary-soft px-3 py-2 text-foreground">
          <p className="flex items-center gap-1.5 font-bold">
            <CircleAlert size={16} strokeWidth={1.75} aria-hidden />
            提醒
          </p>
          <ul className="mt-1 list-disc pl-6">
            {quote.warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

// ── 成本與參數 ──

type FreightMode = "default" | FreightCurrency;

const toPercent = (v: string | null) => (v === null ? "" : String(Number((Number(v) * 100).toFixed(2))));
const intOrNull = (s: string) => (s.trim() === "" ? null : Number(s));
const text = (v: number | string | null) => (v === null ? "" : String(v));

function CostSection({
  quote,
  editable,
  onSave,
}: {
  quote: AdminQuote;
  editable: boolean;
  onSave: (body: AdminQuoteUpdate) => Promise<void>;
}) {
  const id = useId();
  const [label, setLabel] = useState(quote.customer_label);
  const [freightMode, setFreightMode] = useState<FreightMode>(quote.freight_currency ?? "default");
  const [freightRate, setFreightRate] = useState(
    quote.freight_rate === null ? "" : String(Number(quote.freight_rate)),
  );
  const [domestic, setDomestic] = useState(text(quote.domestic_shipping_krw));
  const [packaging, setPackaging] = useState(text(quote.packaging_twd));
  const [other, setOther] = useState(text(quote.other_cost_twd));
  const [otherNote, setOtherNote] = useState(quote.other_cost_note);
  const [margin, setMargin] = useState(toPercent(quote.margin_override));
  const [note, setNote] = useState(quote.internal_note);
  const [trialDivisor, setTrialDivisor] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // 只送有改的欄位；空白代表清空（額外成本回到「尚未確認」，毛利率回到預設）
  const body: AdminQuoteUpdate = {};
  if (label.trim() !== quote.customer_label) body.customer_label = label.trim();
  const freightNow = quote.freight_currency ?? "default";
  const rateNow = quote.freight_rate === null ? "" : String(Number(quote.freight_rate));
  if (freightMode !== freightNow || (freightMode !== "default" && freightRate !== rateNow)) {
    body.freight_currency = freightMode === "default" ? null : freightMode;
    body.freight_rate = freightMode === "default" ? null : freightRate;
  }
  if (domestic !== text(quote.domestic_shipping_krw)) body.domestic_shipping_krw = intOrNull(domestic);
  if (packaging !== text(quote.packaging_twd)) body.packaging_twd = intOrNull(packaging);
  if (other !== text(quote.other_cost_twd)) body.other_cost_twd = intOrNull(other);
  if (otherNote.trim() !== quote.other_cost_note) body.other_cost_note = otherNote.trim();
  if (margin !== toPercent(quote.margin_override)) {
    body.margin = margin === "" ? null : String(Number(margin) / 100);
  }
  if (note.trim() !== quote.internal_note) body.internal_note = note.trim();
  const dirty = Object.keys(body).length > 0;

  async function save(payload: AdminQuoteUpdate) {
    setSubmitting(true);
    setError(null);
    try {
      await onSave(payload);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  const disabled = !editable || submitting;

  return (
    <section aria-labelledby={`${id}-title`} className="flex flex-col gap-3">
      <h3 id={`${id}-title`} className="font-serif text-lg font-bold">
        成本
      </h3>

      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-md bg-muted px-3 py-2 text-sm">
        <span>
          採購除數 <strong className="tabular-nums">{Number(quote.divisor_value)}</strong>
          {quote.divisor_is_trial ? (
            <span className="ml-1.5 rounded-sm bg-warning-soft px-1.5 py-0.5 text-xs font-bold text-warning">
              試算
            </span>
          ) : (
            <span className="text-muted-foreground">
              （{quote.divisor_source}
              {quote.divisor_confirmed_at && `，${formatDateTime(quote.divisor_confirmed_at)} 確認`}）
            </span>
          )}
        </span>
        {editable && (
          <span className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={disabled}
              onClick={() => save({ use_latest_divisor: true })}
              className="press min-h-9 cursor-pointer rounded-md border border-border-strong bg-card px-3 font-medium hover:bg-background disabled:opacity-50"
            >
              套用最新確認的除數
            </button>
            <label htmlFor={`${id}-trial`} className="sr-only">
              試算除數
            </label>
            <input
              id={`${id}-trial`}
              inputMode="decimal"
              placeholder="試算除數"
              value={trialDivisor}
              onChange={(e) => setTrialDivisor(e.target.value.trim())}
              className={`${INPUT} min-h-9 w-28 tabular-nums`}
            />
            <button
              type="button"
              disabled={disabled || trialDivisor === ""}
              onClick={() => save({ divisor_value: trialDivisor })}
              className="press min-h-9 cursor-pointer rounded-md border border-border-strong bg-card px-3 font-medium hover:bg-background disabled:opacity-50"
            >
              用這個除數試算
            </button>
          </span>
        )}
      </div>

      <form
        className="flex flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (dirty) void save(body);
        }}
      >
        <fieldset disabled={disabled} className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Labeled id={`${id}-label`} label="顧客稱呼">
            <input id={`${id}-label`} value={label} maxLength={80} onChange={(e) => setLabel(e.target.value)} placeholder="例如 小美（LINE）" className={INPUT} />
          </Labeled>
          <Labeled id={`${id}-margin`} label={`目標毛利率 %（空白＝預設 ${percent(quote.default_margin)}）`}>
            <input id={`${id}-margin`} inputMode="decimal" value={margin} onChange={(e) => setMargin(e.target.value.trim())} placeholder="10～30" className={`${INPUT} tabular-nums`} />
          </Labeled>
          <Labeled id={`${id}-freight`} label="國際運費（每公斤）">
            <div className="flex gap-2">
              <select
                id={`${id}-freight`}
                value={freightMode}
                onChange={(e) => setFreightMode(e.target.value as FreightMode)}
                className={`${INPUT} min-w-0 flex-1 cursor-pointer`}
              >
                <option value="default">依分類預設</option>
                <option value="KRW">韓幣 ₩</option>
                <option value="TWD">台幣 NT$</option>
              </select>
              {freightMode !== "default" && (
                <input
                  aria-label="國際運費費率"
                  inputMode="decimal"
                  value={freightRate}
                  onChange={(e) => setFreightRate(e.target.value.trim())}
                  placeholder="費率"
                  className={`${INPUT} w-28 tabular-nums`}
                />
              )}
            </div>
          </Labeled>
          <Labeled id={`${id}-domestic`} label="韓國境內運費 ₩（沒有填 0）">
            <CostInput id={`${id}-domestic`} value={domestic} onChange={setDomestic} />
          </Labeled>
          <Labeled id={`${id}-packaging`} label="包裝成本 NT$（沒有填 0）">
            <CostInput id={`${id}-packaging`} value={packaging} onChange={setPackaging} />
          </Labeled>
          <Labeled id={`${id}-other`} label="其他成本 NT$（沒有填 0）">
            <CostInput id={`${id}-other`} value={other} onChange={setOther} />
          </Labeled>
          <Labeled id={`${id}-other-note`} label="其他成本說明">
            <input id={`${id}-other-note`} value={otherNote} maxLength={200} onChange={(e) => setOtherNote(e.target.value)} className={INPUT} />
          </Labeled>
          <Labeled id={`${id}-note`} label="內部備註（不會給顧客）">
            <input id={`${id}-note`} value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} className={INPUT} />
          </Labeled>
        </fieldset>
        {error && (
          <p role="alert" className="rounded-md bg-danger-soft px-3 py-2 text-sm text-danger">
            {error}
          </p>
        )}
        {editable && (
          <div className="flex justify-end">
            <button
              type="submit"
              disabled={disabled || !dirty}
              className="press min-h-11 cursor-pointer rounded-md border border-primary px-4 font-medium text-primary hover:bg-primary-soft disabled:cursor-not-allowed disabled:opacity-50"
            >
              {submitting ? "計算中…" : "儲存草稿並重新計算"}
            </button>
          </div>
        )}
      </form>
    </section>
  );
}

function CostInput({ id, value, onChange }: { id: string; value: string; onChange: (v: string) => void }) {
  return (
    <input
      id={id}
      inputMode="numeric"
      value={value}
      onChange={(e) => onChange(e.target.value.trim())}
      placeholder="尚未確認"
      className={`${INPUT} tabular-nums placeholder:text-warning`}
    />
  );
}

// ── 報價合計（全部是後端算好的數字）──

function Totals({ quote }: { quote: AdminQuote }) {
  return (
    <section aria-label="報價" className="flex flex-col gap-2">
      <h3 className="font-serif text-lg font-bold">報價</h3>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-2 rounded-md border border-border px-3 py-3 text-sm sm:grid-cols-4">
        <Field label="售價合計">
          <span className="text-lg font-bold text-primary">{formatTwd(quote.price_twd)}</span>
        </Field>
        <Field label="總成本">{twd(quote.total_cost_twd)}</Field>
        <Field label="毛利">{twd(quote.gross_profit_twd)}</Field>
        <Field label="實際毛利率">{percent(quote.actual_margin)}</Field>
        <Field label={`訂金（${percent(quote.deposit_rate)}）`}>{formatTwd(quote.deposit_twd)}</Field>
        <Field label="尾款">{formatTwd(quote.balance_twd)}</Field>
        <Field label="賣貨便運費">{formatTwd(quote.tw_shipping_twd)}</Field>
        <Field label="取貨時付款">{formatTwd(quote.cod_twd)}</Field>
      </dl>
    </section>
  );
}
