"use client";

import {
  Archive,
  ArchiveRestore,
  BadgeCheck,
  CircleAlert,
  ExternalLink,
  ImagePlus,
  PackagePlus,
  Pencil,
  Search,
  Store,
} from "pulsoicon-react";
import { useCallback, useId, useState } from "react";

import ProductForm, {
  FormDialog,
  SHIPPING_LABEL,
  WEIGHT_TYPE_LABEL,
} from "@/components/system2/products/ProductForm";
import SurchargeTerms from "@/components/system2/cards/SurchargeTerms";
import SurchargeTermsFields, {
  surchargeDraftOf,
  surchargeInput,
  surchargeProblem,
} from "@/components/system2/products/SurchargeTermsFields";
import { INPUT } from "@/components/system2/seller/SellerDialogs";
import StockBadge, { STOCK_LABEL } from "@/components/system2/products/StockBadge";
import ProductImage from "@/components/system2/shop/ProductImage";
import { Loading } from "@/components/system/Guards";
import Badge from "@/components/ui/Badge";
import ConfirmDialog from "@/components/ui/ConfirmDialog";
import PageHeader, { EmptyState, ErrorBox } from "@/components/ui/PageHeader";
import { formatDateTime, formatKrw } from "@/lib/format";
import { client } from "@/lib/system2-client";
import type { Product, Variant, VariantUpdate, WeightEstimate } from "@/lib/system2-domain";
import type { StockStatus } from "@/lib/system2-types";
import { useLoad } from "@/lib/use-load";

const loadEstimates = () => client.weightEstimates();

export default function ProductManager() {
  const [query, setQuery] = useState("");
  const [submittedQuery, setSubmittedQuery] = useState("");
  const loadProducts = useCallback(() => client.products(submittedQuery || undefined), [submittedQuery]);
  const products = useLoad(loadProducts);
  const estimates = useLoad(loadEstimates);
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<{ product: Product; variant: Variant } | null>(null);
  const [imageEditing, setImageEditing] = useState<Product | null>(null);
  const [listingTarget, setListingTarget] = useState<Product | null>(null);

  function replaceProduct(product: Product) {
    products.setData((prev) => prev?.map((p) => (p.id === product.id ? product : p)) ?? prev);
  }
  const [notice, setNotice] = useState<string | null>(null);

  function replaceVariant(productId: number, variant: Variant) {
    products.setData(
      (prev) =>
        prev?.map((p) =>
          p.id === productId ? { ...p, variants: p.variants.map((v) => (v.id === variant.id ? variant : v)) } : p,
        ) ?? prev,
    );
  }

  return (
    <div className="flex flex-col gap-5 pb-10">
      <PageHeader
        title="商品管理"
        description="新增商品與規格，確認價格後顧客才能拿到正式報價。每個商品都要記錄官網來源網址。下架的商品不會出現在顧客的商品牆，AI 也查不到；已送出的訂單不受影響。"
        uses={["products", "createProduct", "parseProductUrl", "parseProductText", "updateProduct", "uploadProductImage", "updateVariant", "weightEstimates"]}
        actions={
          <button
            type="button"
            onClick={() => {
              setNotice(null);
              setCreating(true);
            }}
            className="press flex min-h-11 cursor-pointer items-center gap-1.5 rounded-md bg-primary px-4 text-sm font-medium text-on-primary hover:bg-primary-hover"
          >
            <PackagePlus size={18} strokeWidth={1.75} aria-hidden />
            新增商品
          </button>
        }
      />

      <form
        role="search"
        onSubmit={(e) => {
          e.preventDefault();
          setSubmittedQuery(query.trim());
        }}
        className="flex gap-2"
      >
        <label htmlFor="product-search" className="sr-only">
          搜尋商品名稱或品牌
        </label>
        <input
          id="product-search"
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="搜尋商品名稱或品牌"
          className={`${INPUT} min-w-0 flex-1`}
        />
        <button type="submit" className="press flex min-h-11 cursor-pointer items-center gap-1.5 rounded-md border border-border-strong bg-card px-4 font-medium hover:bg-muted">
          <Search size={18} strokeWidth={1.75} aria-hidden />
          搜尋
        </button>
      </form>

      {notice && (
        <p role="status" className="animate-enter rounded-md bg-success-soft px-4 py-2.5 text-sm text-success">
          {notice}
        </p>
      )}
      {products.error && <ErrorBox message={products.error} onRetry={products.reload} />}
      {products.loading && <Loading />}
      {products.data && products.data.length === 0 && (
        <EmptyState icon={<Store size={28} strokeWidth={1.5} aria-hidden />}>
          <p>{submittedQuery ? `找不到「${submittedQuery}」。` : "還沒有商品。"}</p>
        </EmptyState>
      )}

      <div className="flex flex-col gap-4">
        {products.data?.map((p) => (
          <ProductCard
            key={p.id}
            product={p}
            onEdit={(variant) => setEditing({ product: p, variant })}
            onEditImage={() => setImageEditing(p)}
            onToggleListing={() => setListingTarget(p)}
          />
        ))}
      </div>

      <FormDialog open={creating} title="新增商品" onClose={() => setCreating(false)}>
        <ProductForm
          estimates={estimates.data ?? []}
          submitLabel="新增商品"
          onCancel={() => setCreating(false)}
          onSubmit={async (body, imageFile) => {
            let created = await client.createProduct(body);
            if (imageFile) created = await client.uploadProductImage(created.id, imageFile);
            products.setData((prev) => (prev ? [created, ...prev] : [created]));
            setCreating(false);
            setNotice(`已新增「${created.brand} ${created.name}」，共 ${created.variants.length} 個規格。`);
          }}
        />
      </FormDialog>

      <ConfirmDialog
        open={listingTarget !== null}
        title={listingTarget?.listed ? "下架這個商品？" : "重新上架這個商品？"}
        confirmLabel={listingTarget?.listed ? "下架" : "上架"}
        tone={listingTarget?.listed ? "danger" : "primary"}
        onClose={() => setListingTarget(null)}
        onConfirm={async () => {
          if (!listingTarget) return;
          const updated = await client.updateProduct(listingTarget.id, { listed: !listingTarget.listed });
          replaceProduct(updated);
          setListingTarget(null);
          setNotice(`「${updated.brand} ${updated.name}」已${updated.listed ? "上架" : "下架"}。`);
        }}
      >
        {listingTarget && (
          <>
            <p className="font-medium">
              {listingTarget.brand} {listingTarget.name}
            </p>
            <p className="text-muted-foreground">
              {listingTarget.listed
                ? "下架後顧客的商品牆看不到這個商品，AI 也查不到、不能報價或下單。已送出、待審核的訂單仍由你決定接單或退回；已接單的訂單不受影響。"
                : "上架後顧客的商品牆與 AI 都查得到這個商品。價格未確認的規格仍不能下單。"}
            </p>
          </>
        )}
      </ConfirmDialog>

      <ImageEditDialog
        key={imageEditing ? `img-${imageEditing.id}` : "img-closed"}
        product={imageEditing}
        onClose={() => setImageEditing(null)}
        onSaved={(p) => {
          replaceProduct(p);
          setImageEditing(null);
          setNotice(`已更新「${p.brand} ${p.name}」的圖片。`);
        }}
      />

      <VariantEditDialog
        key={editing?.variant.id ?? "closed"}
        editing={editing}
        estimates={estimates.data ?? []}
        onClose={() => setEditing(null)}
        onSaved={(productId, v) => {
          replaceVariant(productId, v);
          setEditing(null);
        }}
      />
    </div>
  );
}

function ProductCard({
  product: p,
  onEdit,
  onEditImage,
  onToggleListing,
}: {
  product: Product;
  onEdit: (v: Variant) => void;
  onEditImage: () => void;
  onToggleListing: () => void;
}) {
  const unverified = p.variants.filter((v) => !v.price_verified).length;
  return (
    <article
      aria-label={`${p.brand} ${p.name}`}
      className={`flex flex-col gap-3 rounded-lg border bg-card p-4 shadow-sm ${p.listed ? "border-border" : "border-dashed border-border-strong opacity-80"}`}
    >
      <header className="flex flex-wrap items-start justify-between gap-3">
        <button
          type="button"
          onClick={onEditImage}
          aria-label={`修改 ${p.name} 的圖片`}
          className="press group relative size-20 shrink-0 cursor-pointer overflow-hidden rounded-md border border-border"
        >
          <ProductImage src={p.image_src} alt={p.name} brand={p.brand} className="size-full" />
          <span className="absolute inset-x-0 bottom-0 flex items-center justify-center gap-1 bg-ink/70 py-0.5 text-[11px] text-white opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100">
            <ImagePlus size={12} strokeWidth={2} aria-hidden />
            圖片
          </span>
        </button>
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <p className="text-sm text-secondary-text">{p.brand}</p>
          <h2 className="font-medium">{p.name}</h2>
          <p className="text-xs text-muted-foreground">
            {p.platform} · {p.category} · 運費分類：{SHIPPING_LABEL[p.shipping_class]}
          </p>
        </div>
        <span className="flex flex-wrap items-center gap-1.5">
          {p.listed ? <Badge tone="success">已上架</Badge> : <Badge tone="neutral">已下架</Badge>}
          {p.high_risk && <Badge tone="warning">高風險</Badge>}
          {unverified > 0 && (
            <Badge tone="warning" withIcon>
              {unverified} 個規格價格未確認
            </Badge>
          )}
          <button
            type="button"
            onClick={onToggleListing}
            className={`press inline-flex min-h-11 cursor-pointer items-center gap-1 rounded-md px-2.5 text-sm font-medium ${p.listed ? "text-danger hover:bg-danger-soft" : "text-primary hover:bg-primary-soft"}`}
          >
            {/* 按下後圖示會換成另一個；滑鼠還停在按鈕上時新圖示會播放動畫而報錯，所以不播動畫 */}
            {p.listed ? (
              <Archive size={16} strokeWidth={1.75} aria-hidden animated={false} />
            ) : (
              <ArchiveRestore size={16} strokeWidth={1.75} aria-hidden animated={false} />
            )}
            {p.listed ? "下架" : "重新上架"}
          </button>
        </span>
      </header>

      <div className="relative overflow-x-auto">
        <table className="w-full min-w-[34rem] text-sm">
          <thead>
            <tr className="border-b border-border text-left text-xs text-muted-foreground">
              <th className="py-2 pr-3 font-medium">規格</th>
              <th className="py-2 pr-3 text-right font-medium">韓幣價格</th>
              <th className="py-2 pr-3 font-medium">價格</th>
              <th className="py-2 pr-3 font-medium">重量</th>
              <th className="py-2 pr-3 font-medium">庫存</th>
              <th className="py-2 font-medium">
                <span className="sr-only">操作</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {p.variants.map((v) => (
              <tr key={v.id} className="border-b border-border last:border-b-0">
                <td className="py-2 pr-3">{v.spec}</td>
                <td className="py-2 pr-3 text-right tabular-nums">{formatKrw(v.price_krw)}</td>
                <td className="py-2 pr-3">
                  {v.price_verified ? (
                    <span className="inline-flex items-center gap-1 text-success">
                      <BadgeCheck size={16} strokeWidth={1.75} aria-hidden />
                      已確認
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 text-warning">
                      <CircleAlert size={16} strokeWidth={1.75} aria-hidden />
                      未確認
                    </span>
                  )}
                </td>
                <td className="py-2 pr-3">
                  {v.weight_g === null ? (
                    <span className="text-danger">未填，不能報價</span>
                  ) : (
                    <span className={v.weight_type === "estimated" ? "text-warning" : ""}>
                      <span className="tabular-nums">{v.weight_g} g</span>（{WEIGHT_TYPE_LABEL[v.weight_type]}）
                      {v.weight_source && <span className="block text-xs text-muted-foreground">{v.weight_source}</span>}
                    </span>
                  )}
                  {v.surcharge && (
                    <div className="mt-1.5 max-w-xs">
                      <SurchargeTerms terms={v.surcharge} compact />
                    </div>
                  )}
                </td>
                <td className="py-2 pr-3">
                  <StockBadge status={v.stock_status} checkedAt={v.stock_checked_at} />
                </td>
                <td className="py-2 text-right">
                  <button
                    type="button"
                    onClick={() => onEdit(v)}
                    aria-label={`修改規格 ${v.spec}`}
                    className="press inline-flex min-h-11 cursor-pointer items-center gap-1 rounded-md px-2.5 font-medium text-secondary-text hover:bg-muted"
                  >
                    <Pencil size={16} strokeWidth={1.75} aria-hidden />
                    {v.price_verified ? "修改" : "確認"}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <footer className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
        <a href={p.source_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-secondary-text underline">
          官網來源
          <ExternalLink size={12} strokeWidth={1.75} aria-hidden />
        </a>
        <span className="tabular-nums">查詢時間 {formatDateTime(p.checked_at)}</span>
        {p.note && <p className="w-full">備註：{p.note}</p>}
      </footer>
    </article>
  );
}

// 修改或確認單一規格。改了價格但沒勾「已確認」，價格會變回未確認（後端規則）。
function VariantEditDialog({
  editing,
  estimates,
  onClose,
  onSaved,
}: {
  editing: { product: Product; variant: Variant } | null;
  estimates: WeightEstimate[];
  onClose: () => void;
  onSaved: (productId: number, v: Variant) => void;
}) {
  const id = useId();
  const v = editing?.variant;
  const [price, setPrice] = useState(v ? String(v.price_krw) : "");
  // 照目前狀態：沒確認過的價格要管理者自己勾，不會因為改庫存就順便變成已確認
  const [verified, setVerified] = useState(v ? v.price_verified : true);
  // 估算的重量不放進「實際秤重」欄，否則看起來像秤過（儲存時沒改也不會送出）
  const [weight, setWeight] = useState(v?.weight_g && v.weight_type !== "estimated" ? String(v.weight_g) : "");
  const [estimateId, setEstimateId] = useState("");
  const [surcharge, setSurcharge] = useState(() => surchargeDraftOf(v?.surcharge));
  const [stock, setStock] = useState<StockStatus>(v?.stock_status ?? "unknown");
  const [stockRechecked, setStockRechecked] = useState(false);
  const validPrice = /^\d+$/.test(price) && Number(price) > 0;
  const validWeight = weight === "" || (/^\d+$/.test(weight) && Number(weight) > 0);
  const surchargeError = surchargeProblem(surcharge);

  return (
    <ConfirmDialog
      open={editing !== null}
      title={editing ? `${editing.variant.spec}` : ""}
      confirmLabel="儲存"
      confirmDisabled={!validPrice || !validWeight || surchargeError !== null}
      onClose={onClose}
      onConfirm={async () => {
        if (!editing || !v) return;
        const body: VariantUpdate = { price_verified: verified };
        if (Number(price) !== v.price_krw) body.price_krw = Number(price);
        if (estimateId) body.weight_estimate_id = Number(estimateId);
        else if (weight && Number(weight) !== v.weight_g) {
          body.weight_g = Number(weight);
          body.weight_type = "measured";
          body.weight_source = "管理者實際秤重";
        }
        // 條件有改才送：null＝取消特殊商品（後端檢查門檻不能低於重量）
        const terms = surchargeInput(surcharge);
        if (JSON.stringify(terms) !== JSON.stringify(surchargeInput(surchargeDraftOf(v.surcharge)))) {
          body.surcharge = terms;
        }
        // 庫存有改、或勾了「剛確認過」才送：後端每次收到都更新確認時間
        if (stock !== v.stock_status || stockRechecked) body.stock_status = stock;
        onSaved(editing.product.id, await client.updateVariant(v.id, body));
      }}
    >
      {editing && (
        <>
          <p className="text-muted-foreground">
            {editing.product.brand} {editing.product.name}
          </p>
          <label htmlFor={`${id}-price`} className="font-medium">
            韓幣價格（₩）
          </label>
          <input id={`${id}-price`} inputMode="numeric" value={price} onChange={(e) => setPrice(e.target.value.trim())} className={`${INPUT} tabular-nums`} />
          <label htmlFor={`${id}-weight`} className="font-medium">
            實際秤重（公克，選填）
          </label>
          <input id={`${id}-weight`} inputMode="numeric" value={weight} onChange={(e) => setWeight(e.target.value.trim())} disabled={estimateId !== ""} className={`${INPUT} tabular-nums disabled:bg-muted`} />
          {v?.weight_type === "estimated" && v.weight_g !== null && (
            <p className="text-xs text-warning">
              目前是估算重量 {v.weight_g} g{v.weight_source ? `（${v.weight_source}）` : ""}；秤過再填實際重量。
            </p>
          )}
          <label htmlFor={`${id}-est`} className="font-medium">
            或改用備用重量表
          </label>
          <select id={`${id}-est`} value={estimateId} onChange={(e) => setEstimateId(e.target.value)} className={`${INPUT} cursor-pointer`}>
            <option value="">不使用</option>
            {estimates.map((e) => (
              <option key={e.id} value={e.id}>
                {e.category}：{e.item_type}（{e.weight_g} g）
              </option>
            ))}
          </select>
          <label className="flex min-h-11 cursor-pointer items-center gap-2 font-medium">
            <input type="checkbox" checked={verified} onChange={(e) => setVerified(e.target.checked)} className="size-5 cursor-pointer accent-primary" />
            已確認價格（勾選後才能正式報價）
          </label>
          <SurchargeTermsFields value={surcharge} onChange={setSurcharge} />
          {surchargeError && <p className="text-xs text-danger">{surchargeError}</p>}
          <label htmlFor={`${id}-stock`} className="font-medium">
            庫存（到韓國網站確認後填）
          </label>
          <select id={`${id}-stock`} value={stock} onChange={(e) => setStock(e.target.value as StockStatus)} className={`${INPUT} cursor-pointer`}>
            {(Object.keys(STOCK_LABEL) as StockStatus[]).map((s) => (
              <option key={s} value={s}>
                {STOCK_LABEL[s]}
              </option>
            ))}
          </select>
          {stock !== "unknown" && stock === v?.stock_status && (
            <label className="flex min-h-11 cursor-pointer items-center gap-2">
              <input type="checkbox" checked={stockRechecked} onChange={(e) => setStockRechecked(e.target.checked)} className="size-5 cursor-pointer accent-primary" />
              剛確認過，更新確認時間
            </label>
          )}
          <p className="text-xs text-muted-foreground">缺貨的規格顧客不能下單；已成立的訂單不受影響。</p>
        </>
      )}
    </ConfirmDialog>
  );
}

// 商品圖片：官網圖片網址（只存網址）或上傳 JPG／PNG（優先顯示）。都沒有時商品牆顯示佔位圖。
function ImageEditDialog({
  product,
  onClose,
  onSaved,
}: {
  product: Product | null;
  onClose: () => void;
  onSaved: (p: Product) => void;
}) {
  const id = useId();
  const [url, setUrl] = useState(product?.image_url ?? "");
  const [file, setFile] = useState<File | null>(null);
  const [removeUpload, setRemoveUpload] = useState(false);
  const validUrl = url.trim() === "" || /^https?:\/\/\S+$/.test(url.trim());

  return (
    <ConfirmDialog
      open={product !== null}
      title={product ? `${product.brand} 商品圖片` : ""}
      confirmLabel="儲存"
      confirmDisabled={!validUrl}
      onClose={onClose}
      onConfirm={async () => {
        if (!product) return;
        let updated = product;
        if (url.trim() !== (product.image_url ?? "")) {
          updated = await client.updateProduct(product.id, { image_url: url.trim() });
        }
        if (file) updated = await client.uploadProductImage(product.id, file);
        else if (removeUpload && product.has_uploaded_image) {
          updated = await client.deleteProductImage(product.id);
        }
        onSaved(updated);
      }}
    >
      {product && (
        <>
          <ProductImage
            src={product.image_src}
            alt={product.name}
            brand={product.brand}
            className="aspect-square w-40 self-center rounded-md border border-border"
          />
          <label htmlFor={`${id}-url`} className="font-medium">
            官網圖片網址
          </label>
          <input
            id={`${id}-url`}
            type="url"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="https://（留白＝不使用官網圖片）"
            className={INPUT}
          />
          <p className="text-xs text-muted-foreground">只存網址、不下載圖片；來源與查詢時間沿用商品的官網來源。</p>
          <label htmlFor={`${id}-file`} className="font-medium">
            上傳圖片（JPG／PNG，優先顯示）
          </label>
          <input
            id={`${id}-file`}
            type="file"
            accept="image/png,image/jpeg"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className={`${INPUT} py-2`}
          />
          {product.has_uploaded_image && !file && (
            <label className="flex min-h-11 cursor-pointer items-center gap-2">
              <input
                type="checkbox"
                checked={removeUpload}
                onChange={(e) => setRemoveUpload(e.target.checked)}
                className="size-5 cursor-pointer accent-primary"
              />
              移除已上傳的圖片（改回官網圖片網址）
            </label>
          )}
        </>
      )}
    </ConfirmDialog>
  );
}
