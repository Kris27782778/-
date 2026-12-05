"use client";

import { CircleAlert, LoaderCircle, Plus, Trash2, X } from "pulsoicon-react";
import { useEffect, useId, useRef, useState } from "react";

import { INPUT } from "@/components/system2/seller/SellerDialogs";
import type { ProductCreate, ShippingClass, VariantCreate, WeightEstimate } from "@/lib/system2-domain";
import type { WeightType } from "@/lib/system2-types";

export const SHIPPING_LABEL: Record<ShippingClass, string> = {
  apparel: "服飾／鞋包",
  beauty: "美妝／雜貨",
  food: "食品／保健",
};

export const WEIGHT_TYPE_LABEL: Record<WeightType, string> = {
  official: "官網標示",
  estimated: "估算",
  measured: "實測",
};

const PLATFORMS = ["Olive Young", "MUSINSA", "其他"];

// 重量三選一（對應後端 VariantCreate）：自己填、從備用重量表選、先不填（不能報價）
type WeightMode = "manual" | "estimate" | "none";

type VariantDraft = {
  key: number;
  spec: string;
  price: string;
  weightMode: WeightMode;
  weight: string;
  weightType: Exclude<WeightType, "estimated">;
  weightSource: string;
  estimateId: string;
  verified: boolean;
};

let draftKey = 0;
const emptyVariant = (): VariantDraft => ({
  key: draftKey++,
  spec: "",
  price: "",
  weightMode: "estimate",
  weight: "",
  weightType: "official",
  weightSource: "",
  estimateId: "",
  verified: false,
});

export type ProductPrefill = { name?: string; source_url?: string; note?: string };

const positiveInt = (s: string) => /^\d+$/.test(s) && Number(s) > 0;

// 新增商品與規格。只檢查欄位有沒有填、格式對不對；
// 來源網址必填、新規格預設價格未確認等規則由後端 product_service 決定。
export default function ProductForm({
  estimates,
  prefill,
  submitLabel,
  onSubmit,
  onCancel,
}: {
  estimates: WeightEstimate[];
  prefill?: ProductPrefill;
  submitLabel: string;
  // imageFile：選了要上傳的商品圖片時，建檔後由呼叫端上傳（POST /api/products/{id}/image）
  onSubmit: (body: ProductCreate, imageFile: File | null) => Promise<void>;
  onCancel: () => void;
}) {
  const id = useId();
  const [brand, setBrand] = useState("");
  const [name, setName] = useState(prefill?.name ?? "");
  const [platform, setPlatform] = useState(PLATFORMS[0]);
  const [otherPlatform, setOtherPlatform] = useState("");
  const [category, setCategory] = useState("");
  const [shippingClass, setShippingClass] = useState<ShippingClass>("beauty");
  const [sourceUrl, setSourceUrl] = useState(prefill?.source_url ?? "");
  const [note, setNote] = useState(prefill?.note ?? "");
  const [highRisk, setHighRisk] = useState(false);
  const [imageUrl, setImageUrl] = useState("");
  const [imageFile, setImageFile] = useState<File | null>(null);
  const [listed, setListed] = useState(true);
  const [variants, setVariants] = useState<VariantDraft[]>(() => [emptyVariant()]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const platformValue = platform === "其他" ? otherPlatform.trim() : platform;
  const variantProblems = variants.map((v) => {
    if (!v.spec.trim()) return "請填規格";
    if (!positiveInt(v.price)) return "韓幣價格要是正整數";
    if (v.weightMode === "manual" && !positiveInt(v.weight)) return "重量要是正整數（公克）";
    if (v.weightMode === "estimate" && !v.estimateId) return "請從備用重量表選品項";
    return null;
  });
  const valid =
    brand.trim() &&
    name.trim() &&
    platformValue &&
    category.trim() &&
    /^https?:\/\/\S+$/.test(sourceUrl.trim()) &&
    (imageUrl.trim() === "" || /^https?:\/\/\S+$/.test(imageUrl.trim())) &&
    variantProblems.every((p) => p === null);

  function updateVariant(key: number, patch: Partial<VariantDraft>) {
    setVariants((prev) => prev.map((v) => (v.key === key ? { ...v, ...patch } : v)));
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!valid || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      await onSubmit({
        name: name.trim(),
        brand: brand.trim(),
        platform: platformValue,
        category: category.trim(),
        shipping_class: shippingClass,
        source_url: sourceUrl.trim(),
        note: note.trim(),
        high_risk: highRisk,
        image_url: imageUrl.trim() || null,
        listed,
        variants: variants.map((v): VariantCreate => {
          const base = { spec: v.spec.trim(), price_krw: Number(v.price), price_verified: v.verified };
          if (v.weightMode === "manual") {
            return { ...base, weight_g: Number(v.weight), weight_type: v.weightType, weight_source: v.weightSource.trim() };
          }
          if (v.weightMode === "estimate") return { ...base, weight_estimate_id: Number(v.estimateId) };
          return base;
        }),
      }, imageFile);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  const estimateGroups = [...new Set(estimates.map((e) => e.category))];

  return (
    <form onSubmit={submit} className="flex flex-col gap-5 text-sm">
      <fieldset className="grid gap-3 sm:grid-cols-2">
        <legend className="mb-2 font-serif text-base font-bold">商品資料</legend>
        <Field label="品牌" htmlFor={`${id}-brand`}>
          <input id={`${id}-brand`} value={brand} onChange={(e) => setBrand(e.target.value)} placeholder="例如 rom&nd" className={INPUT} />
        </Field>
        <Field label="商品名稱" htmlFor={`${id}-name`}>
          <input id={`${id}-name`} value={name} onChange={(e) => setName(e.target.value)} className={INPUT} />
        </Field>
        <Field label="平台" htmlFor={`${id}-platform`}>
          <div className="flex gap-2">
            <select id={`${id}-platform`} value={platform} onChange={(e) => setPlatform(e.target.value)} className={`${INPUT} min-w-0 flex-1 cursor-pointer`}>
              {PLATFORMS.map((p) => (
                <option key={p}>{p}</option>
              ))}
            </select>
            {platform === "其他" && (
              <input aria-label="其他平台名稱" value={otherPlatform} onChange={(e) => setOtherPlatform(e.target.value)} placeholder="平台名稱" className={`${INPUT} min-w-0 flex-1`} />
            )}
          </div>
        </Field>
        <Field label="分類" htmlFor={`${id}-category`}>
          <input id={`${id}-category`} value={category} onChange={(e) => setCategory(e.target.value)} placeholder="例如 韓國美妝／唇彩" className={INPUT} />
        </Field>
        <Field label="國際運費分類" htmlFor={`${id}-shipping`}>
          <select id={`${id}-shipping`} value={shippingClass} onChange={(e) => setShippingClass(e.target.value as ShippingClass)} className={`${INPUT} cursor-pointer`}>
            {(Object.keys(SHIPPING_LABEL) as ShippingClass[]).map((c) => (
              <option key={c} value={c}>
                {SHIPPING_LABEL[c]}
              </option>
            ))}
          </select>
        </Field>
        <Field label="官網來源網址（必填）" htmlFor={`${id}-url`}>
          <input id={`${id}-url`} type="url" value={sourceUrl} onChange={(e) => setSourceUrl(e.target.value)} placeholder="https://" className={INPUT} />
        </Field>
        <Field label="備註（選填）" htmlFor={`${id}-note`} wide>
          <textarea id={`${id}-note`} rows={2} value={note} onChange={(e) => setNote(e.target.value)} placeholder="例如：頁面顯示的最低價要套用優惠券" className={`${INPUT} resize-y py-2.5`} />
        </Field>
        <Field label="官網圖片網址（選填）" htmlFor={`${id}-image-url`}>
          <input id={`${id}-image-url`} type="url" value={imageUrl} onChange={(e) => setImageUrl(e.target.value)} placeholder="商品頁的主圖網址，只存網址不下載" className={INPUT} />
        </Field>
        <Field label="或上傳圖片（JPG／PNG，優先顯示）" htmlFor={`${id}-image-file`}>
          <input id={`${id}-image-file`} type="file" accept="image/png,image/jpeg" onChange={(e) => setImageFile(e.target.files?.[0] ?? null)} className={`${INPUT} py-2`} />
        </Field>
        <label className="flex min-h-11 cursor-pointer items-center gap-2 sm:col-span-2">
          <input type="checkbox" checked={listed} onChange={(e) => setListed(e.target.checked)} className="size-5 cursor-pointer accent-primary" />
          建檔後立刻上架（顧客的商品牆與 AI 都查得到）
        </label>
        <label className="flex min-h-11 cursor-pointer items-center gap-2 sm:col-span-2">
          <input type="checkbox" checked={highRisk} onChange={(e) => setHighRisk(e.target.checked)} className="size-5 cursor-pointer accent-primary" />
          高風險商品（容易缺貨或價格變動大，報價改用較高的毛利率）
        </label>
      </fieldset>

      <fieldset className="flex flex-col gap-3">
        <legend className="mb-2 font-serif text-base font-bold">規格（色號、尺寸、容量）</legend>
        {variants.map((v, i) => (
          <div key={v.key} className="flex flex-col gap-3 rounded-md border border-border bg-background px-3 py-3">
            <div className="flex items-center justify-between">
              <span className="font-medium">規格 {i + 1}</span>
              {variants.length > 1 && (
                <button
                  type="button"
                  onClick={() => setVariants((prev) => prev.filter((x) => x.key !== v.key))}
                  className="press flex min-h-9 cursor-pointer items-center gap-1 rounded-md px-2 text-danger hover:bg-danger-soft"
                >
                  <Trash2 size={16} strokeWidth={1.75} aria-hidden />
                  移除
                </button>
              )}
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="規格名稱" htmlFor={`${id}-spec-${v.key}`}>
                <input id={`${id}-spec-${v.key}`} value={v.spec} onChange={(e) => updateVariant(v.key, { spec: e.target.value })} placeholder="例如 05 Jujube、Black / FREE" className={INPUT} />
              </Field>
              <Field label="韓幣價格（₩）" htmlFor={`${id}-price-${v.key}`}>
                <input id={`${id}-price-${v.key}`} inputMode="numeric" value={v.price} onChange={(e) => updateVariant(v.key, { price: e.target.value.trim() })} className={`${INPUT} tabular-nums`} />
              </Field>
            </div>

            <div className="flex flex-col gap-2">
              <span className="font-medium">重量</span>
              <div role="radiogroup" aria-label={`規格 ${i + 1} 的重量來源`} className="flex flex-wrap gap-x-4 gap-y-1">
                {(
                  [
                    ["estimate", "從備用重量表選"],
                    ["manual", "自己填（官網或實測）"],
                    ["none", "先不填"],
                  ] as const
                ).map(([mode, label]) => (
                  <label key={mode} className="flex min-h-9 cursor-pointer items-center gap-1.5">
                    <input type="radio" name={`${id}-wm-${v.key}`} checked={v.weightMode === mode} onChange={() => updateVariant(v.key, { weightMode: mode })} className="size-4 cursor-pointer accent-primary" />
                    {label}
                  </label>
                ))}
              </div>
              {v.weightMode === "estimate" && (
                <select aria-label="備用重量表品項" value={v.estimateId} onChange={(e) => updateVariant(v.key, { estimateId: e.target.value })} className={`${INPUT} cursor-pointer`}>
                  <option value="">請選擇品項…</option>
                  {estimateGroups.map((g) => (
                    <optgroup key={g} label={g}>
                      {estimates
                        .filter((e) => e.category === g)
                        .map((e) => (
                          <option key={e.id} value={e.id}>
                            {e.item_type}（{e.weight_g} g）
                          </option>
                        ))}
                    </optgroup>
                  ))}
                </select>
              )}
              {v.weightMode === "manual" && (
                <div className="grid gap-2 sm:grid-cols-[8rem_9rem_1fr]">
                  <input aria-label="重量（公克）" inputMode="numeric" value={v.weight} onChange={(e) => updateVariant(v.key, { weight: e.target.value.trim() })} placeholder="公克" className={`${INPUT} tabular-nums`} />
                  <select aria-label="重量類型" value={v.weightType} onChange={(e) => updateVariant(v.key, { weightType: e.target.value as VariantDraft["weightType"] })} className={`${INPUT} cursor-pointer`}>
                    <option value="official">官網標示</option>
                    <option value="measured">實際秤重</option>
                  </select>
                  <input aria-label="重量來源說明" value={v.weightSource} onChange={(e) => updateVariant(v.key, { weightSource: e.target.value })} placeholder="來源說明，例如 官網商品資訊" className={INPUT} />
                </div>
              )}
              {v.weightMode === "estimate" && (
                <p className="text-xs text-warning">會標示為「估算」重量，報價卡上也會提醒顧客。</p>
              )}
              {v.weightMode === "none" && (
                <p className="text-xs text-warning">沒有重量的規格不能報價，之後要在商品管理補上。</p>
              )}
            </div>

            <label className="flex min-h-11 cursor-pointer items-center gap-2">
              <input type="checkbox" checked={v.verified} onChange={(e) => updateVariant(v.key, { verified: e.target.checked })} className="size-5 cursor-pointer accent-primary" />
              已確認價格（勾選後才能正式報價）
            </label>
            {variantProblems[i] && <p className="text-xs text-muted-foreground">尚未完成：{variantProblems[i]}</p>}
          </div>
        ))}
        <button
          type="button"
          onClick={() => setVariants((prev) => [...prev, emptyVariant()])}
          className="press flex min-h-11 w-fit cursor-pointer items-center gap-1.5 rounded-md border border-dashed border-border-strong px-3 font-medium hover:bg-muted"
        >
          <Plus size={18} strokeWidth={1.75} aria-hidden />
          再加一個規格
        </button>
      </fieldset>

      {error && (
        <p role="alert" className="flex items-start gap-2 rounded-md bg-danger-soft px-3 py-2.5 text-danger">
          <CircleAlert size={18} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0" />
          {error}
        </p>
      )}

      <div className="flex flex-wrap justify-end gap-2 border-t border-border pt-4">
        <button type="button" onClick={onCancel} disabled={submitting} className="press min-h-11 cursor-pointer rounded-md border border-border-strong bg-card px-4 font-medium hover:bg-muted disabled:opacity-50">
          取消
        </button>
        <button
          type="submit"
          disabled={!valid || submitting}
          className="press flex min-h-11 cursor-pointer items-center gap-2 rounded-md bg-primary px-5 font-medium text-on-primary hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-50"
        >
          {submitting && <LoaderCircle animated={false} size={18} strokeWidth={1.75} aria-hidden className="animate-spin motion-reduce:animate-none" />}
          {submitting ? "儲存中…" : submitLabel}
        </button>
      </div>
    </form>
  );
}

function Field({
  label,
  htmlFor,
  wide = false,
  children,
}: {
  label: string;
  htmlFor: string;
  wide?: boolean;
  children: React.ReactNode;
}) {
  return (
    <div className={`flex flex-col gap-1.5 ${wide ? "sm:col-span-2" : ""}`}>
      <label htmlFor={htmlFor} className="font-medium">
        {label}
      </label>
      {children}
    </div>
  );
}

// 寬版的表單視窗（ConfirmDialog 太窄，放不下商品表單）
export function FormDialog({
  open,
  title,
  onClose,
  children,
}: {
  open: boolean;
  title: string;
  onClose: () => void;
  children: React.ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    else if (!open && dialog.open) dialog.close();
  }, [open]);

  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      className="m-auto max-h-[90vh] w-[min(94vw,44rem)] rounded-lg border border-border bg-card p-0 text-card-foreground shadow-lg animate-enter backdrop:bg-ink/40"
    >
      <div className="sticky top-0 z-10 flex items-center justify-between border-b border-border bg-card px-5 py-3">
        <h2 id={titleId} className="font-serif text-lg font-bold">
          {title}
        </h2>
        <button type="button" onClick={onClose} aria-label="關閉" className="press grid size-11 cursor-pointer place-items-center rounded-md hover:bg-muted">
          <X size={20} strokeWidth={1.75} aria-hidden />
        </button>
      </div>
      <div className="px-5 py-4">{open && children}</div>
    </dialog>
  );
}
