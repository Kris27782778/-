"use client";

import { useId, useState } from "react";

import { SHIPPING_LABEL } from "@/components/system2/products/ProductForm";
import { Field, Labeled, percent } from "@/components/system2/quotes/AdminQuoteItems";
import DivisorBanner from "@/components/system2/seller/DivisorBanner";
import { INPUT } from "@/components/system2/seller/SellerDialogs";
import PageHeader, { ErrorBox } from "@/components/ui/PageHeader";
import { formatDateTime, formatKrw, formatTwd } from "@/lib/format";
import { client } from "@/lib/system2-client";
import type { PricingSettings, PricingSettingsUpdate, ShippingRate } from "@/lib/system2-domain";
import { useLoad } from "@/lib/use-load";

// 計價設定：毛利率、包裝成本、報價有效天數、國際運費。
// 改設定不影響已確認的報價（確認時已存成快照）；範圍檢查在後端（專案憲法第四條）。
export default function PricingSettingsPanel() {
  const settings = useLoad(client.pricingSettings);
  const divisor = useLoad(client.divisorStatus);
  const history = useLoad(client.divisorHistory);

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="設定"
        description="這裡的設定只影響之後建立或重算的報價；已確認的報價金額不會改變。"
        uses={["pricingSettings", "divisorStatus", "divisorHistory"]}
      />

      {settings.error ? (
        <ErrorBox message={settings.error} onRetry={settings.reload} />
      ) : settings.data === null ? (
        <p className="text-sm text-muted-foreground">讀取中…</p>
      ) : (
        <>
          {/* 不用 key 重設表單：存完後欄位值就等於新設定，才看得到「已儲存」 */}
          <GeneralForm settings={settings.data} onSaved={settings.setData} />
          <ShippingRates rates={settings.data.shipping_rates} onSaved={settings.setData} />
        </>
      )}

      <section aria-labelledby="divisor-title" className={SECTION}>
        <h2 id="divisor-title" className="font-serif text-xl font-bold">
          採購除數
        </h2>
        {divisor.data && (
          <DivisorBanner
            status={divisor.data}
            onConfirm={async (body) => {
              await client.confirmDivisor(body);
              divisor.reload();
              history.reload();
            }}
          />
        )}
        {history.error ? (
          <ErrorBox message={history.error} onRetry={history.reload} />
        ) : history.data && history.data.length > 0 ? (
          <div className="relative overflow-x-auto">
            <table className="w-full min-w-[28rem] text-sm">
              <caption className="sr-only">除數確認紀錄</caption>
              <thead className="bg-muted text-left">
                <tr>
                  <th scope="col" className="px-3 py-2 font-medium">確認時間</th>
                  <th scope="col" className="px-3 py-2 text-right font-medium">除數</th>
                  <th scope="col" className="px-3 py-2 font-medium">來源</th>
                  <th scope="col" className="px-3 py-2 text-right font-medium">來源匯率</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {history.data.map((d) => (
                  <tr key={d.id}>
                    <td className="px-3 py-2 tabular-nums">{formatDateTime(d.confirmed_at)}</td>
                    <td className="px-3 py-2 text-right font-medium tabular-nums">{d.value}</td>
                    <td className="px-3 py-2">{d.source}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{d.source_rate ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          history.data && <p className="text-sm text-muted-foreground">還沒有除數紀錄。</p>
        )}
      </section>
    </div>
  );
}

const SECTION = "flex flex-col gap-3 rounded-lg border border-border bg-card p-4 shadow-sm";

const toPercent = (v: string) => String(Number((Number(v) * 100).toFixed(2)));

function GeneralForm({
  settings,
  onSaved,
}: {
  settings: PricingSettings;
  onSaved: (s: PricingSettings) => void;
}) {
  const id = useId();
  const [margin, setMargin] = useState(toPercent(settings.target_margin));
  const [highRisk, setHighRisk] = useState(toPercent(settings.high_risk_margin));
  const [packaging, setPackaging] = useState(String(settings.packaging_twd));
  const [validDays, setValidDays] = useState(String(settings.admin_quote_valid_days));
  const freightNow = settings.admin_freight_twd_per_kg;
  const [useTwdFreight, setUseTwdFreight] = useState(freightNow !== null);
  const [twdFreight, setTwdFreight] = useState(freightNow === null ? "" : String(Number(freightNow)));
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  const body: PricingSettingsUpdate = {};
  if (margin !== toPercent(settings.target_margin)) body.target_margin = String(Number(margin) / 100);
  if (highRisk !== toPercent(settings.high_risk_margin)) {
    body.high_risk_margin = String(Number(highRisk) / 100);
  }
  if (packaging !== String(settings.packaging_twd)) body.packaging_twd = Number(packaging);
  if (validDays !== String(settings.admin_quote_valid_days)) {
    body.admin_quote_valid_days = Number(validDays);
  }
  if (!useTwdFreight && freightNow !== null) body.clear_admin_freight = true;
  if (useTwdFreight && twdFreight !== (freightNow === null ? "" : String(Number(freightNow)))) {
    body.admin_freight_twd_per_kg = twdFreight;
  }
  const dirty = Object.keys(body).length > 0;

  async function submit() {
    setSubmitting(true);
    setError(null);
    setSaved(false);
    try {
      onSaved(await client.updatePricingSettings(body));
      setSaved(true);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section aria-labelledby={`${id}-title`} className={SECTION}>
      <h2 id={`${id}-title`} className="font-serif text-xl font-bold">
        計價
      </h2>
      <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
        <Field label="訂金比例">{percent(settings.deposit_rate)}</Field>
        <Field label="賣貨便運費">{formatTwd(settings.tw_shipping_twd)}</Field>
        <Field label="最後更新">{formatDateTime(settings.updated_at)}</Field>
      </dl>
      <form
        className="flex flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (dirty) void submit();
        }}
      >
        <fieldset disabled={submitting} className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Labeled id={`${id}-margin`} label="預設毛利率 %（10～30）">
            <input id={`${id}-margin`} inputMode="decimal" value={margin} onChange={(e) => setMargin(e.target.value.trim())} className={`${INPUT} tabular-nums`} />
          </Labeled>
          <Labeled id={`${id}-high`} label="高風險／估算重量商品毛利率 %（10～30）">
            <input id={`${id}-high`} inputMode="decimal" value={highRisk} onChange={(e) => setHighRisk(e.target.value.trim())} className={`${INPUT} tabular-nums`} />
          </Labeled>
          <Labeled id={`${id}-packaging`} label="管理者報價預設包裝成本 NT$／張">
            <input id={`${id}-packaging`} inputMode="numeric" value={packaging} onChange={(e) => setPackaging(e.target.value.trim())} className={`${INPUT} tabular-nums`} />
          </Labeled>
          <Labeled id={`${id}-days`} label="報價有效天數（確認後起算）">
            <input id={`${id}-days`} inputMode="numeric" value={validDays} onChange={(e) => setValidDays(e.target.value.trim())} className={`${INPUT} tabular-nums`} />
          </Labeled>
          <div className="flex flex-col gap-1 sm:col-span-2">
            <span className="text-sm font-medium">管理者報價的國際運費預設</span>
            <div className="flex flex-wrap items-center gap-3">
              <label className="flex min-h-11 cursor-pointer items-center gap-2 text-sm">
                <input type="radio" name={`${id}-freight`} checked={!useTwdFreight} onChange={() => setUseTwdFreight(false)} className="size-4 accent-primary" />
                依分類的韓幣費率（下方表格）
              </label>
              <label className="flex min-h-11 cursor-pointer items-center gap-2 text-sm">
                <input type="radio" name={`${id}-freight`} checked={useTwdFreight} onChange={() => setUseTwdFreight(true)} className="size-4 accent-primary" />
                統一台幣費率
              </label>
              {useTwdFreight && (
                <input
                  aria-label="台幣運費每公斤"
                  inputMode="decimal"
                  value={twdFreight}
                  onChange={(e) => setTwdFreight(e.target.value.trim())}
                  placeholder="例如 230"
                  className={`${INPUT} w-32 tabular-nums`}
                />
              )}
            </div>
            <p className="text-xs text-muted-foreground">只影響管理者報價；顧客端估價仍用依分類的韓幣費率。</p>
          </div>
        </fieldset>
        {error && (
          <p role="alert" className="rounded-md bg-danger-soft px-3 py-2 text-sm text-danger">
            {error}
          </p>
        )}
        {saved && !dirty && <p role="status" className="text-sm text-success">已儲存。</p>}
        <div className="flex justify-end">
          <button
            type="submit"
            disabled={submitting || !dirty || (useTwdFreight && twdFreight === "")}
            className="press min-h-11 cursor-pointer rounded-md bg-primary px-4 font-medium text-on-primary hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-50"
          >
            {submitting ? "儲存中…" : "儲存設定"}
          </button>
        </div>
      </form>
    </section>
  );
}

function ShippingRates({
  rates,
  onSaved,
}: {
  rates: ShippingRate[];
  onSaved: (s: PricingSettings) => void;
}) {
  return (
    <section aria-labelledby="rates-title" className={SECTION}>
      <h2 id="rates-title" className="font-serif text-xl font-bold">
        國際運費（依分類，每公斤）
      </h2>
      <ul className="flex flex-col divide-y divide-border">
        {rates.map((r) => (
          <RateRow key={`${r.shipping_class}-${r.updated_at}`} rate={r} onSaved={onSaved} />
        ))}
      </ul>
    </section>
  );
}

function RateRow({ rate, onSaved }: { rate: ShippingRate; onSaved: (s: PricingSettings) => void }) {
  const id = useId();
  const [value, setValue] = useState(String(rate.krw_per_kg));
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const dirty = value !== String(rate.krw_per_kg) && value !== "";

  async function submit() {
    setSubmitting(true);
    setError(null);
    try {
      onSaved(await client.updateShippingRate(rate.shipping_class, Number(value)));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <li className="flex flex-col gap-1 py-2">
      <form
        className="flex flex-wrap items-center gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (dirty) void submit();
        }}
      >
        <label htmlFor={id} className="w-28 font-medium">
          {SHIPPING_LABEL[rate.shipping_class]}
        </label>
        <span className="text-sm text-muted-foreground">₩</span>
        <input id={id} inputMode="numeric" value={value} onChange={(e) => setValue(e.target.value.trim())} disabled={submitting} className={`${INPUT} w-32 tabular-nums`} />
        <span className="text-sm text-muted-foreground">
          目前 {formatKrw(rate.krw_per_kg)}・{formatDateTime(rate.updated_at)} 更新
        </span>
        <button
          type="submit"
          disabled={submitting || !dirty}
          className="press ml-auto min-h-11 cursor-pointer rounded-md border border-primary px-4 font-medium text-primary hover:bg-primary-soft disabled:cursor-not-allowed disabled:opacity-50"
        >
          {submitting ? "儲存中…" : "儲存"}
        </button>
      </form>
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
    </li>
  );
}
