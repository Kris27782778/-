"use client";

import Link from "next/link";
import { CircleAlert, LoaderCircle, Minus, Plus, ShoppingCart, Trash2, X } from "pulsoicon-react";
import { useEffect, useId, useState } from "react";

import OrderConfirmCard from "@/components/system2/cards/OrderConfirmCard";
import SurchargeTerms from "@/components/system2/cards/SurchargeTerms";
import ProductImage from "@/components/system2/shop/ProductImage";
import { formatTwd } from "@/lib/format";
import type { Cart } from "@/lib/system2-domain";
import { client } from "@/lib/system2-client";
import type { OrderConfirmCard as OrderConfirmCardData } from "@/lib/system2-types";

// 購物車：和 AI 對話共用同一台（後端 session_state）。結帳只建立草稿與確認卡，
// 顧客按「確認下單」後送出，之後要管理者確認報價才成立（憲法第一條第 2 款）。
// 關閉時元件會卸載，下次打開是乾淨的狀態（不留上一次的確認卡）
export default function CartDrawer({
  cart,
  onClose,
  onCartChange,
}: {
  cart: Cart | null;
  onClose: () => void;
  onCartChange: (cart: Cart) => void;
}) {
  const titleId = useId();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmCard, setConfirmCard] = useState<OrderConfirmCardData | null>(null);
  const [confirmed, setConfirmed] = useState(false);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function setQty(variantId: number, qty: number) {
    if (!cart) return;
    const items = cart.items
      .map((i) => ({ variant_id: i.variant_id, qty: i.variant_id === variantId ? qty : i.qty }))
      .filter((i) => i.qty > 0);
    run(async () => {
      onCartChange(await client.replaceCart(items));
      setConfirmCard(null);
    });
  }

  const items = cart?.items ?? [];
  const canCheckout = items.length > 0 && cart?.estimate_twd != null;

  return (
    <div className="fixed inset-0 z-40">
      <button
        type="button"
        aria-label="關閉購物車"
        className="absolute inset-0 cursor-default bg-ink/30"
        onClick={onClose}
      />
      <aside
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className="absolute top-0 right-0 flex h-full w-full max-w-md flex-col bg-background shadow-lg"
      >
        <header className="flex items-center justify-between border-b border-border bg-card px-4 py-3">
          <h2 id={titleId} className="flex items-center gap-2 font-serif text-lg font-bold">
            <ShoppingCart size={20} strokeWidth={1.75} aria-hidden />
            購物車
          </h2>
          <button
            type="button"
            onClick={onClose}
            aria-label="關閉"
            className="press grid size-11 cursor-pointer place-items-center rounded-md hover:bg-muted"
          >
            <X size={20} strokeWidth={1.75} aria-hidden />
          </button>
        </header>

        <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto p-4">
          <p className="rounded-md bg-secondary-soft px-3 py-2 text-xs text-secondary-text">
            購物車和 AI 客服共用：在對話裡說要買的商品也會出現在這裡。
          </p>
          {items.length === 0 && !confirmed && (
            <p className="py-10 text-center text-sm text-muted-foreground">購物車是空的</p>
          )}
          {items.map((item) => (
            <div key={item.variant_id} className="flex gap-3 rounded-lg border border-border bg-card p-3">
              <ProductImage
                src={item.image_src}
                alt={item.name}
                brand={item.brand}
                className="size-16 shrink-0 rounded-md"
              />
              <div className="flex min-w-0 flex-1 flex-col gap-1.5">
                <p className="line-clamp-2 text-sm font-medium">{item.name}</p>
                <p className="text-xs text-muted-foreground">{item.spec}</p>
                {item.surcharge && <SurchargeTerms terms={item.surcharge} compact />}
                {!item.orderable && (
                  <p className="flex items-start gap-1 text-xs text-warning">
                    <CircleAlert size={14} strokeWidth={2} aria-hidden className="mt-0.5 shrink-0" />
                    {item.reason}
                  </p>
                )}
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    aria-label={`減少 ${item.spec} 數量`}
                    disabled={busy || item.qty <= 1}
                    onClick={() => setQty(item.variant_id, item.qty - 1)}
                    className="press grid size-9 cursor-pointer place-items-center rounded-md border border-border-strong disabled:opacity-40"
                  >
                    <Minus size={14} strokeWidth={2} aria-hidden />
                  </button>
                  <span className="w-8 text-center text-sm tabular-nums">{item.qty}</span>
                  <button
                    type="button"
                    aria-label={`增加 ${item.spec} 數量`}
                    disabled={busy || !item.orderable || item.qty >= 99}
                    onClick={() => setQty(item.variant_id, item.qty + 1)}
                    className="press grid size-9 cursor-pointer place-items-center rounded-md border border-border-strong disabled:opacity-40"
                  >
                    <Plus size={14} strokeWidth={2} aria-hidden />
                  </button>
                  <button
                    type="button"
                    aria-label={`移除 ${item.spec}`}
                    disabled={busy}
                    onClick={() => setQty(item.variant_id, 0)}
                    className="press ml-auto grid size-9 cursor-pointer place-items-center rounded-md text-danger hover:bg-danger-soft disabled:opacity-40"
                  >
                    <Trash2 size={16} strokeWidth={1.75} aria-hidden />
                  </button>
                </div>
              </div>
            </div>
          ))}

          {confirmCard && (
            <OrderConfirmCard
              card={confirmCard}
              onConfirm={async (id) => {
                await client.confirmOrder(id);
                setConfirmed(true);
                onCartChange(await client.cart());
              }}
            />
          )}
          {confirmed && (
            <Link
              href="/orders"
              className="press flex min-h-11 items-center justify-center rounded-md border border-primary px-4 text-sm font-medium text-primary hover:bg-primary-soft"
            >
              到「我的訂單」查看
            </Link>
          )}
          {error && (
            <p role="alert" className="rounded-md bg-danger-soft px-3 py-2 text-sm text-danger">
              {error}
            </p>
          )}
        </div>

        {items.length > 0 && !confirmCard && (
          <footer className="flex flex-col gap-2 border-t border-border bg-card p-4">
            <div className="flex items-baseline justify-between">
              <span className="text-sm text-muted-foreground">預估總額</span>
              <span className="font-serif text-xl font-bold text-cherry">
                {cart?.estimate_twd != null ? formatTwd(cart.estimate_twd) : "—"}
              </span>
            </div>
            {cart?.message && <p className="text-xs text-muted-foreground">{cart.message}</p>}
            {cart?.weight_is_estimated && (
              <p className="text-xs text-muted-foreground">含估算重量的商品，運費以實際重量為準。</p>
            )}
            <button
              type="button"
              disabled={busy || !canCheckout}
              onClick={() => run(async () => setConfirmCard(await client.checkout()))}
              className="press flex min-h-11 cursor-pointer items-center justify-center gap-2 rounded-md bg-primary px-4 font-medium text-on-primary hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-50"
            >
              {busy && <LoaderCircle animated={false} size={18} strokeWidth={2} aria-hidden className="animate-spin" />}
              結帳：產生確認單
            </button>
          </footer>
        )}
      </aside>
    </div>
  );
}
