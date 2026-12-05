"use client";

import { MessageCircle, ShoppingBag, ShoppingCart, X } from "pulsoicon-react";
import { useEffect, useMemo, useState } from "react";

import Chat2Window from "@/components/system2/chat/Chat2Window";
import CartDrawer from "@/components/system2/shop/CartDrawer";
import ProductCard from "@/components/system2/shop/ProductCard";
import { Loading } from "@/components/system/Guards";
import PageHeader, { EmptyState, ErrorBox } from "@/components/ui/PageHeader";
import type { Cart } from "@/lib/system2-domain";
import { client } from "@/lib/system2-client";
import { useLoad } from "@/lib/use-load";

const loadStorefront = () => client.storefront();
const loadCart = () => client.cart();

// 顧客首頁：已開放代購的商品牆。分類篩選只是畫面上的分組，不影響能不能下單。
const FILTERS = [
  { key: "all", label: "全部" },
  { key: "美妝", label: "韓國美妝" },
  { key: "服飾", label: "韓國服飾" },
] as const;

export default function Storefront() {
  const storefront = useLoad(loadStorefront);
  // 購物車讀不到時不擋商品牆；加入購物車時會顯示錯誤
  const { data: cart, setData: setCart, reload: refreshCart } = useLoad<Cart>(loadCart);
  const [cartOpen, setCartOpen] = useState(false);
  const [chatOpen, setChatOpen] = useState(false);
  const [filter, setFilter] = useState<(typeof FILTERS)[number]["key"]>("all");
  const [toast, setToast] = useState<string | null>(null);

  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(null), 2500);
    return () => clearTimeout(timer);
  }, [toast]);

  const products = useMemo(
    () =>
      (storefront.data?.products ?? []).filter((p) => filter === "all" || p.category.includes(filter)),
    [storefront.data, filter],
  );
  const cartCount = cart?.items.reduce((sum, i) => sum + i.qty, 0) ?? 0;

  async function add(variantId: number, qty: number) {
    const next = await client.addToCart(variantId, qty);
    setCart(next);
    setToast("已加入購物車");
  }

  return (
    <div className="flex flex-col gap-5 pb-24">
      <PageHeader
        title="開放代購商品"
        description="Olive Young、MUSINSA 精選商品，加入購物車後產生確認單；管理者確認報價後訂單才成立。"
        uses={["storefront", "cart", "addToCart", "replaceCart", "checkout"]}
        actions={
          <button
            type="button"
            onClick={() => setCartOpen(true)}
            className="press relative flex min-h-11 cursor-pointer items-center gap-1.5 rounded-md bg-primary px-4 text-sm font-medium text-on-primary hover:bg-primary-hover"
          >
            <ShoppingCart size={18} strokeWidth={1.75} aria-hidden />
            購物車
            {cartCount > 0 && (
              <span className="ml-1 rounded-full bg-cherry px-2 py-0.5 text-xs font-bold text-white tabular-nums">
                {cartCount}
              </span>
            )}
          </button>
        }
      />

      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="商品分類">
        {FILTERS.map((f) => (
          <button
            key={f.key}
            type="button"
            aria-pressed={filter === f.key}
            onClick={() => setFilter(f.key)}
            className={`press min-h-9 cursor-pointer rounded-full border px-4 text-sm ${
              filter === f.key
                ? "border-primary bg-primary text-on-primary"
                : "border-border-strong bg-card text-foreground hover:bg-muted"
            }`}
          >
            {f.label}
          </button>
        ))}
        {storefront.data && (
          <p className="ml-auto text-xs text-muted-foreground">{storefront.data.estimate_note}</p>
        )}
      </div>

      {storefront.error ? (
        <ErrorBox message={storefront.error} onRetry={storefront.reload} />
      ) : !storefront.data ? (
        <Loading />
      ) : products.length === 0 ? (
        <EmptyState icon={<ShoppingBag size={28} strokeWidth={1.5} aria-hidden />}>
          目前沒有開放代購的商品。找不到想要的商品，可以問 AI 客服送出詢價。
        </EmptyState>
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {products.map((p) => (
            <ProductCard key={p.product_id} product={p} onAdd={add} />
          ))}
        </div>
      )}

      {toast && (
        <p
          role="status"
          className="fixed bottom-24 left-1/2 z-30 -translate-x-1/2 rounded-full bg-ink px-4 py-2 text-sm text-white shadow-lg"
        >
          {toast}
        </p>
      )}

      {/* AI 客服：預設收起，展開後保留對話（元件不卸載），購物車和商品牆共用 */}
      <section
        aria-label="AI 客服"
        className={
          chatOpen
            ? "fixed right-4 bottom-4 z-30 flex h-[min(680px,calc(100dvh-6rem))] w-[min(440px,calc(100vw-2rem))] flex-col gap-2"
            : "hidden"
        }
      >
        <div className="flex justify-end">
          <button
            type="button"
            onClick={() => setChatOpen(false)}
            className="press flex min-h-9 cursor-pointer items-center gap-1 rounded-full bg-card px-3 text-sm shadow-md hover:bg-muted"
          >
            <X size={16} strokeWidth={1.75} aria-hidden />
            收起
          </button>
        </div>
        <div className="min-h-0 flex-1">
          <Chat2Window onTurnDone={refreshCart} />
        </div>
      </section>
      {!chatOpen && (
        <button
          type="button"
          onClick={() => setChatOpen(true)}
          aria-expanded={chatOpen}
          className="press fixed right-4 bottom-4 z-30 flex min-h-12 cursor-pointer items-center gap-2 rounded-full bg-cherry px-5 font-medium text-white shadow-lg hover:opacity-90"
        >
          <MessageCircle size={20} strokeWidth={1.75} aria-hidden />
          問 AI 客服
        </button>
      )}

      {cartOpen && (
        <CartDrawer cart={cart} onClose={() => setCartOpen(false)} onCartChange={setCart} />
      )}
    </div>
  );
}
