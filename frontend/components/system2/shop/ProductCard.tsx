"use client";

import { CircleAlert, ExternalLink, LoaderCircle, Minus, Plus, ShoppingCart } from "pulsoicon-react";
import { useId, useState } from "react";

import SurchargeTerms from "@/components/system2/cards/SurchargeTerms";
import StockBadge from "@/components/system2/products/StockBadge";
import ProductImage from "@/components/system2/shop/ProductImage";
import { formatDateTime, formatKrw, formatTwd } from "@/lib/format";
import type { StorefrontProduct } from "@/lib/system2-domain";

const MAX_QTY = 99;

// 商品卡：選規格、數量，加入購物車。能不能下單、預估價都由後端決定（orderable、estimate_twd）。
export default function ProductCard({
  product,
  onAdd,
}: {
  product: StorefrontProduct;
  onAdd: (variantId: number, qty: number) => Promise<void>;
}) {
  const specId = useId();
  const firstOrderable = product.variants.find((v) => v.orderable) ?? product.variants[0];
  const [variantId, setVariantId] = useState(firstOrderable?.variant_id ?? 0);
  const [qty, setQty] = useState(1);
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const variant = product.variants.find((v) => v.variant_id === variantId) ?? firstOrderable;
  const prices = product.variants.flatMap((v) => (v.estimate_twd === null ? [] : [v.estimate_twd]));
  const lowest = prices.length ? Math.min(...prices) : null;

  async function add() {
    if (!variant || adding) return;
    setAdding(true);
    setError(null);
    try {
      await onAdd(variant.variant_id, qty);
      setQty(1);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setAdding(false);
    }
  }

  return (
    <article className="flex flex-col overflow-hidden rounded-lg border border-border bg-card shadow-sm">
      <ProductImage
        src={product.image_src}
        alt={product.name}
        brand={product.brand}
        className="aspect-square w-full"
      />
      <div className="flex flex-1 flex-col gap-3 p-4">
        <div className="flex flex-col gap-1">
          <p className="text-xs font-bold tracking-wide text-secondary-text uppercase">
            {product.brand} · {product.platform}
          </p>
          <h3 className="line-clamp-3 text-sm leading-snug font-medium text-foreground" title={product.name}>
            {product.name}
          </h3>
        </div>

        <div>
          {variant?.estimate_twd != null ? (
            <p className="flex items-baseline gap-1.5">
              <span className="text-xs text-muted-foreground">預估</span>
              <span className="font-serif text-xl font-bold text-cherry">{formatTwd(variant.estimate_twd)}</span>
            </p>
          ) : lowest !== null ? (
            <p className="text-sm text-muted-foreground">預估 {formatTwd(lowest)} 起</p>
          ) : (
            <p className="text-sm text-muted-foreground">價格確認中</p>
          )}
          {variant && (
            <p className="text-xs text-muted-foreground">
              官網參考價 {formatKrw(variant.price_krw)}
              {variant.weight_is_estimated && " · 重量為估算"}
            </p>
          )}
          {variant && (
            <div className="mt-1.5">
              <StockBadge status={variant.stock_status} checkedAt={variant.stock_checked_at} />
            </div>
          )}
          {variant?.surcharge && (
            <div className="mt-2">
              <SurchargeTerms terms={variant.surcharge} compact />
            </div>
          )}
        </div>

        <div className="mt-auto flex flex-col gap-2">
          <label htmlFor={specId} className="sr-only">
            規格
          </label>
          {product.variants.length > 1 ? (
            <select
              id={specId}
              value={variantId}
              onChange={(e) => {
                setVariantId(Number(e.target.value));
                setError(null);
              }}
              className="min-h-11 w-full rounded-md border border-border-strong bg-card px-2.5 text-sm"
            >
              {product.variants.map((v) => (
                <option key={v.variant_id} value={v.variant_id}>
                  {v.spec}
                  {v.orderable ? "" : "（暫不可下單）"}
                </option>
              ))}
            </select>
          ) : (
            <p id={specId} className="rounded-md bg-muted px-2.5 py-2 text-sm">
              {variant?.spec}
            </p>
          )}

          {variant && !variant.orderable ? (
            <p className="flex items-start gap-1.5 rounded-md bg-warning-soft px-2.5 py-2 text-xs text-warning">
              <CircleAlert size={14} strokeWidth={2} aria-hidden className="mt-0.5 shrink-0" />
              {variant.reason}
            </p>
          ) : (
            <div className="flex gap-2">
              <div className="flex items-center rounded-md border border-border-strong" role="group" aria-label="數量">
                <button
                  type="button"
                  aria-label="減少數量"
                  onClick={() => setQty((q) => Math.max(1, q - 1))}
                  disabled={qty <= 1}
                  className="press grid size-11 cursor-pointer place-items-center disabled:opacity-40"
                >
                  <Minus size={16} strokeWidth={2} aria-hidden />
                </button>
                <span className="w-6 text-center text-sm tabular-nums" aria-live="polite">
                  {qty}
                </span>
                <button
                  type="button"
                  aria-label="增加數量"
                  onClick={() => setQty((q) => Math.min(MAX_QTY, q + 1))}
                  disabled={qty >= MAX_QTY}
                  className="press grid size-11 cursor-pointer place-items-center disabled:opacity-40"
                >
                  <Plus size={16} strokeWidth={2} aria-hidden />
                </button>
              </div>
              <button
                type="button"
                onClick={add}
                disabled={adding}
                className="press flex min-h-11 flex-1 cursor-pointer items-center justify-center gap-1.5 rounded-md bg-primary px-3 text-sm font-medium text-on-primary hover:bg-primary-hover disabled:opacity-60"
              >
                {adding ? (
                  <LoaderCircle animated={false} size={16} strokeWidth={2} aria-hidden className="animate-spin" />
                ) : (
                  <ShoppingCart size={16} strokeWidth={2} aria-hidden />
                )}
                加入購物車
              </button>
            </div>
          )}
          {error && (
            <p role="alert" className="text-xs text-danger">
              {error}
            </p>
          )}
          <a
            href={product.source_url}
            target="_blank"
            rel="noopener noreferrer"
            className="flex items-center gap-1 text-xs text-muted-foreground underline-offset-2 hover:text-primary hover:underline"
          >
            <ExternalLink size={12} strokeWidth={2} aria-hidden />
            官網來源（查詢於 {formatDateTime(product.checked_at)}）
          </a>
        </div>
      </div>
    </article>
  );
}
