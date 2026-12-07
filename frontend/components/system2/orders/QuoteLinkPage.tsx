"use client";

import { CircleCheck, Clock, FileText, ShieldAlert } from "pulsoicon-react";
import Link from "next/link";
import { useParams, usePathname, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import PaymentSummary from "@/components/system2/cards/PaymentSummary";
import SurchargeTerms from "@/components/system2/cards/SurchargeTerms";
import { Loading, Notice } from "@/components/system/Guards";
import { useSession } from "@/components/system/SessionProvider";
import ConfirmDialog from "@/components/ui/ConfirmDialog";
import { ErrorBox } from "@/components/ui/PageHeader";
import { formatDateTime, formatTwd } from "@/lib/format";
import { client } from "@/lib/system2-client";
import { useLoad } from "@/lib/use-load";

// 顧客打開管理者給的確認連結（docs/09 第 2 節）。
// 沒登入先去登入或註冊，完成後帶著 next 回到這裡；按「確認訂單」後訂單才成立。
// 能不能確認（can_confirm）、金額、過期與否全部以後端為準，前端不判斷。
export default function QuoteLinkPage() {
  const { user, signedOut } = useSession();
  const router = useRouter();
  const pathname = usePathname();
  const { token } = useParams<{ token: string }>();

  useEffect(() => {
    if (user !== null) return;
    router.replace(signedOut ? "/login" : `/login?next=${encodeURIComponent(pathname)}`);
  }, [user, signedOut, router, pathname]);

  if (!user) return <Loading />;
  return <LinkContent token={token} />;
}

function LinkContent({ token }: { token: string }) {
  const router = useRouter();
  const load = useCallback(() => client.quoteLink(token), [token]);
  const { data: view, error, reload } = useLoad(load);
  const [confirming, setConfirming] = useState(false);

  if (error) {
    return (
      <div className="mx-auto mt-6 w-full max-w-lg">
        <ErrorBox message={error} onRetry={reload} />
      </div>
    );
  }
  if (!view) return <Loading />;

  if (view.state !== "open" || !view.quote) {
    const Icon = view.state === "confirmed" ? CircleCheck : Clock;
    return (
      <Notice title={view.state === "confirmed" ? "報價已確認" : "這個連結不能使用"}>
        <span className="flex items-start gap-2">
          <Icon size={18} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0" />
          {view.message}
        </span>
        {view.order_id !== null && (
          <Link href="/orders" className="mt-3 block font-medium text-primary underline">
            到我的訂單查看訂單 #{view.order_id}
          </Link>
        )}
      </Notice>
    );
  }

  const { quote } = view;
  return (
    <div className="mx-auto mt-4 flex w-full max-w-lg flex-col gap-4 sm:mt-8">
      <section className="animate-enter flex flex-col overflow-hidden rounded-lg border border-border bg-card shadow-sm">
        <header className="flex flex-col gap-1 border-b border-border px-4 py-3">
          <h1 className="flex items-center gap-2 font-serif text-xl font-bold">
            <FileText size={20} strokeWidth={1.75} aria-hidden className="text-primary" />
            確認代購報價
          </h1>
          <p className="text-sm text-muted-foreground">{view.message}</p>
        </header>

        <ul className="flex flex-col divide-y divide-border px-4">
          {quote.items.map((item, i) => (
            <li key={i} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 py-3 text-sm">
              <span className="min-w-0">
                <span className="mr-1 text-secondary-text">{item.brand}</span>
                {item.product_name}
                <span className="block text-muted-foreground">
                  {item.spec} × {item.qty}
                  {item.weight_type === "estimated" && <span className="ml-1.5 text-xs text-warning">重量估算</span>}
                </span>
              </span>
              <span className="text-right tabular-nums">
                {formatTwd(item.line_price_twd)}
                {item.qty > 1 && (
                  <span className="block text-xs text-muted-foreground">每件 {formatTwd(item.unit_price_twd)}</span>
                )}
              </span>
              {item.surcharge && (
                <div className="basis-full">
                  <SurchargeTerms terms={item.surcharge} compact />
                </div>
              )}
            </li>
          ))}
        </ul>

        <div className="border-t border-border px-4 py-3">
          <PaymentSummary
            payment={{
              price_twd: quote.price_twd,
              deposit_twd: quote.deposit_twd,
              balance_twd: quote.balance_twd,
              tw_shipping_twd: quote.tw_shipping_twd,
              cod_twd: quote.cod_twd,
            }}
          />
        </div>

        <footer className="flex flex-col gap-3 border-t border-border bg-background/60 px-4 py-3 text-sm">
          {quote.valid_until && (
            <p className="flex items-center gap-1.5 text-muted-foreground">
              <Clock size={16} strokeWidth={1.75} aria-hidden />
              報價有效至 {formatDateTime(quote.valid_until)}
            </p>
          )}
          {quote.items.some((item) => item.surcharge) && (
            <p className="text-warning">
              有特殊商品：按「確認訂單」也代表同意上面的超重補款條件；韓國倉秤重超過門檻時，補款和尾款一起在取貨時付款。
            </p>
          )}
          <p className="text-muted-foreground">
            確認後訂單立即成立，金額不再變動。請先支付訂金 {formatTwd(quote.deposit_twd)} 並在「我的訂單」上傳匯款證明；尾款與運費在 7-ELEVEN 取貨時付款。
          </p>
          {view.can_confirm ? (
            <button
              type="button"
              onClick={() => setConfirming(true)}
              className="press flex min-h-11 cursor-pointer items-center justify-center gap-1.5 rounded-md bg-primary px-4 font-medium text-on-primary hover:bg-primary-hover"
            >
              <CircleCheck size={18} strokeWidth={1.75} aria-hidden />
              確認訂單
            </button>
          ) : (
            <p className="flex items-center gap-1.5 rounded-md bg-muted px-3 py-2">
              <ShieldAlert size={16} strokeWidth={1.75} aria-hidden />
              管理者只能預覽，要由顧客登入自己的帳號確認。
            </p>
          )}
        </footer>
      </section>

      <ConfirmDialog
        open={confirming}
        title="確認訂單"
        confirmLabel="確認訂單"
        onClose={() => setConfirming(false)}
        onConfirm={async () => {
          await client.confirmQuoteLink(token);
          setConfirming(false);
          router.push("/orders");
        }}
      >
        <p>
          確認後訂單成立，商品金額 <strong className="tabular-nums">{formatTwd(quote.price_twd)}</strong>，訂金{" "}
          <strong className="tabular-nums">{formatTwd(quote.deposit_twd)}</strong>。這筆訂單會屬於你目前登入的帳號。
        </p>
      </ConfirmDialog>
    </div>
  );
}
