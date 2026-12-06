"use client";

import { Check, Copy, Link2, Link2Off, RefreshCw, ShieldAlert } from "pulsoicon-react";
import Link from "next/link";
import { useId, useState } from "react";

import { INPUT } from "@/components/system2/seller/SellerDialogs";
import ConfirmDialog from "@/components/ui/ConfirmDialog";
import { formatDateTime } from "@/lib/format";
import { client } from "@/lib/system2-client";
import type { AdminQuote, QuoteLinkCreate } from "@/lib/system2-domain";

// 代客建單（docs/09 第 2 節）：管理者產生顧客確認連結，自己貼到 LINE。
// 顧客登入後在連結頁按「確認訂單」，訂單才成立。能不能產生連結（link.blockers）以後端為準。
// 完整連結只在產生當下回傳一次，資料庫只存雜湊，所以重新整理後要再複製就得重新產生。

const SHOWN = new Set(["confirmed", "pending_confirmation", "locked"]);
const SOURCE_LABEL = { line: "LINE", other: "其他管道", website: "網站" } as const;

export default function QuoteLinkPanel({
  quote,
  apply,
}: {
  quote: AdminQuote;
  apply: (call: () => Promise<AdminQuote>) => Promise<void>;
}) {
  const [url, setUrl] = useState<string | null>(null); // 這次產生的完整連結，只放在記憶體
  const [creating, setCreating] = useState(false);
  const [revoking, setRevoking] = useState(false);
  const [form, setForm] = useState<QuoteLinkCreate>({ source: "line", note: "" });
  const [copied, setCopied] = useState(false);
  const noteId = useId();
  const { link } = quote;

  if (!SHOWN.has(quote.status)) return null;

  // 顧客已確認：顯示成立的訂單
  if (link.order_id !== null) {
    return (
      <section aria-label="顧客確認" className="flex flex-col gap-1 rounded-md bg-success-soft px-4 py-3 text-sm">
        <p className="flex items-center gap-1.5 font-bold text-success">
          <Check size={16} strokeWidth={2} aria-hidden />
          顧客已確認，訂單 #{link.order_id} 已成立
        </p>
        <p>
          確認帳號：{link.customer_name}（{link.customer_username}）
          {link.customer_confirmed_at && <>・{formatDateTime(link.customer_confirmed_at)}</>}
        </p>
        <p className="text-muted-foreground">
          帳號和你認識的顧客不符時，可以在付訂金前到訂單頁取消。{" "}
          <Link href="/seller/orders?tab=deposit" className="font-medium text-primary underline-offset-4 hover:underline">
            到訂單頁
          </Link>
        </p>
      </section>
    );
  }

  const blocked = link.blockers.length > 0;

  async function copy() {
    if (!url) return;
    await navigator.clipboard.writeText(url);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  return (
    <section aria-label="顧客確認連結" className="flex flex-col gap-3 rounded-md border border-border px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="flex items-center gap-1.5 font-bold">
          <Link2 size={18} strokeWidth={1.75} aria-hidden />
          顧客確認連結
        </h3>
        {link.active && link.created_at && (
          <span className="text-xs text-muted-foreground">
            {SOURCE_LABEL[link.source ?? "other"]}・產生於 {formatDateTime(link.created_at)}
          </span>
        )}
      </div>

      {blocked && (
        <ul className="list-disc pl-6 text-sm text-warning">
          {link.blockers.map((b) => (
            <li key={b}>{b}</li>
          ))}
        </ul>
      )}

      {link.active && (
        <div className="flex flex-col gap-2 text-sm">
          {url ? (
            <>
              <div className="flex flex-wrap items-center gap-2">
                <input
                  readOnly
                  value={url}
                  aria-label="顧客確認連結"
                  onFocus={(e) => e.currentTarget.select()}
                  className={`${INPUT} min-w-0 flex-1 font-mono text-sm`}
                />
                <button
                  type="button"
                  onClick={copy}
                  className="press flex min-h-11 cursor-pointer items-center gap-1.5 rounded-md bg-primary px-4 font-medium text-on-primary hover:bg-primary-hover"
                >
                  {copied ? <Check size={16} strokeWidth={2} aria-hidden /> : <Copy size={16} strokeWidth={1.75} aria-hidden />}
                  {copied ? "已複製" : "複製連結"}
                </button>
              </div>
              <p className="text-muted-foreground">
                請自己把連結貼給顧客。這個連結只顯示這一次，離開頁面後要再複製就得重新產生（舊連結會失效）。
              </p>
            </>
          ) : (
            <p>
              連結已產生，等顧客確認。完整連結只在產生時顯示；要再複製請按「重新產生」，舊連結會失效。
            </p>
          )}
          {quote.valid_until && (
            <p className="text-muted-foreground">連結在報價有效期限 {formatDateTime(quote.valid_until)} 後失效。</p>
          )}
        </div>
      )}

      <p className="flex items-start gap-1.5 text-xs text-muted-foreground">
        <ShieldAlert size={14} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0" />
        連結等於邀請：誰登入確認，訂單就是誰的。確認後這裡會顯示確認的帳號。
      </p>

      <div className="flex flex-wrap justify-end gap-2">
        {link.active && (
          <button
            type="button"
            onClick={() => setRevoking(true)}
            className="press flex min-h-11 cursor-pointer items-center gap-1.5 rounded-md px-4 font-medium text-danger hover:bg-danger-soft"
          >
            <Link2Off size={18} strokeWidth={1.75} aria-hidden />
            撤回連結
          </button>
        )}
        <button
          type="button"
          onClick={() => setCreating(true)}
          disabled={blocked}
          title={blocked ? "請先處理上面列出的項目" : undefined}
          className="press flex min-h-11 cursor-pointer items-center gap-1.5 rounded-md bg-primary px-4 font-medium text-on-primary hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-50"
        >
          {link.active ? <RefreshCw size={18} strokeWidth={1.75} aria-hidden /> : <Link2 size={18} strokeWidth={1.75} aria-hidden />}
          {link.active ? "重新產生" : "產生顧客確認連結"}
        </button>
      </div>

      <ConfirmDialog
        open={creating}
        title={link.active ? "重新產生確認連結" : "產生顧客確認連結"}
        confirmLabel="產生連結"
        onClose={() => setCreating(false)}
        onConfirm={async () => {
          const created = await client.createQuoteLink(quote.id, form);
          setUrl(`${window.location.origin}${created.link_path}`);
          await apply(async () => created.quote);
          setCreating(false);
        }}
      >
        <div className="flex flex-col gap-3">
          {link.active && <p className="text-warning">重新產生後，之前給顧客的連結會失效。</p>}
          <fieldset className="flex flex-col gap-1.5">
            <legend className="mb-1 text-sm font-medium">顧客從哪裡來</legend>
            <div className="flex gap-4">
              {(["line", "other"] as const).map((s) => (
                <label key={s} className="flex min-h-11 cursor-pointer items-center gap-2">
                  <input
                    type="radio"
                    name="link-source"
                    checked={form.source === s}
                    onChange={() => setForm((f) => ({ ...f, source: s }))}
                    className="size-4 accent-primary"
                  />
                  {SOURCE_LABEL[s]}
                </label>
              ))}
            </div>
          </fieldset>
          <label htmlFor={noteId} className="flex flex-col gap-1.5 text-sm font-medium">
            訂單備註（選填，只有管理者看得到）
            <textarea
              id={noteId}
              rows={2}
              maxLength={500}
              value={form.note}
              onChange={(e) => setForm((f) => ({ ...f, note: e.target.value }))}
              className={`${INPUT} py-2`}
            />
          </label>
          <p className="text-sm text-muted-foreground">
            顧客要登入（沒有帳號就先註冊）才能看到報價並確認；確認後訂單直接成立，金額照這張報價。
          </p>
        </div>
      </ConfirmDialog>

      <ConfirmDialog
        open={revoking}
        title="撤回確認連結"
        confirmLabel="撤回"
        tone="danger"
        onClose={() => setRevoking(false)}
        onConfirm={async () => {
          await apply(() => client.revokeQuoteLink(quote.id));
          setUrl(null);
          setRevoking(false);
        }}
      >
        <p>撤回後顧客打開連結會看到「連結已撤回」，報價回到「已確認」，之後可以再產生新的連結。</p>
      </ConfirmDialog>
    </section>
  );
}
