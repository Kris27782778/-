"use client";

import { FileText } from "pulsoicon-react";
import { useCallback, useState } from "react";

import Chat2Window from "@/components/system2/chat/Chat2Window";
import AdminQuoteEditor from "@/components/system2/quotes/AdminQuoteEditor";
import DivisorBanner from "@/components/system2/seller/DivisorBanner";
import Badge from "@/components/ui/Badge";
import PageHeader, { EmptyState, ErrorBox } from "@/components/ui/PageHeader";
import { formatDateTime, formatTwd } from "@/lib/format";
import { adminQuoteLabel, adminQuoteTone } from "@/lib/labels";
import { client } from "@/lib/system2-client";
import type { AdminQuoteStatus } from "@/lib/system2-types";
import { useLoad } from "@/lib/use-load";

const FILTERS: { value: AdminQuoteStatus | ""; label: string }[] = [
  { value: "", label: "全部" },
  { value: "draft", label: "草稿" },
  { value: "estimated", label: "已試算" },
  { value: "confirmed", label: "已確認" },
  { value: "expired", label: "已過期" },
  { value: "cancelled", label: "已取消" },
];

// AI 報價頁：左邊和 AI 報價助手對話，右邊是目前報價的可編輯卡片，下方是報價列表。
// AI 只能建立與修改草稿；確認報價、存進商品資料庫都要管理者在報價卡上按按鈕。
export default function QuoteWorkspace() {
  const [current, setCurrent] = useState<number | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const [filter, setFilter] = useState<AdminQuoteStatus | "">("");

  const loadList = useCallback(() => client.adminQuotes(filter || undefined), [filter]);
  const list = useLoad(loadList);
  const divisor = useLoad(client.divisorStatus);

  const reloadList = list.reload;
  const onChanged = useCallback(() => reloadList(), [reloadList]);

  return (
    // 這頁要並排聊天與報價卡，比其他頁寬（版面置中、兩側超出 main 的寬度）
    <div className="flex w-[min(88rem,calc(100vw-2rem))] flex-col gap-4 self-center">
      <PageHeader
        title="AI 報價"
        description="跟 AI 說商品、韓幣價格、重量與費用，它會建立報價草稿；金額由後端計算，確認報價要由你在報價卡上按按鈕。"
        uses={["streamChat", "adminQuotes", "adminQuote", "divisorStatus"]}
      />

      {divisor.data && (
        <DivisorBanner
          status={divisor.data}
          onConfirm={async (body) => {
            await client.confirmDivisor(body);
            divisor.reload();
          }}
        />
      )}

      <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
        <div className="h-[70vh] min-h-[28rem] lg:sticky lg:top-4">
          <Chat2Window
            onTurnDone={reloadList}
            seller={{
              onAdminQuote: (card) => {
                setCurrent(card.quote_id);
                setRefreshKey((k) => k + 1);
              },
              onOpenQuote: setCurrent,
              focusQuoteId: current,
            }}
          />
        </div>
        <div className="min-w-0">
          {current === null ? (
            <EmptyState icon={<FileText size={32} strokeWidth={1.5} aria-hidden />}>
              <p>還沒有開啟報價。</p>
              <p className="text-sm">在左邊請 AI 建立報價，或從下方列表選一張。</p>
            </EmptyState>
          ) : (
            <AdminQuoteEditor quoteId={current} refreshKey={refreshKey} onChanged={onChanged} />
          )}
        </div>
      </div>

      <section aria-labelledby="quote-list" className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="quote-list" className="font-serif text-xl font-bold">
            報價列表
          </h2>
          <div role="group" aria-label="依狀態篩選" className="flex flex-wrap gap-1">
            {FILTERS.map((f) => (
              <button
                key={f.value}
                type="button"
                aria-pressed={filter === f.value}
                onClick={() => setFilter(f.value)}
                className={`press min-h-9 cursor-pointer rounded-full border px-3 text-sm ${
                  filter === f.value
                    ? "border-primary bg-primary-soft text-primary"
                    : "border-border-strong bg-card hover:bg-muted"
                }`}
              >
                {f.label}
              </button>
            ))}
          </div>
        </div>

        {list.error ? (
          <ErrorBox message={list.error} onRetry={list.reload} />
        ) : list.data === null ? (
          <p className="text-sm text-muted-foreground">讀取中…</p>
        ) : list.data.length === 0 ? (
          <EmptyState icon={<FileText size={28} strokeWidth={1.5} aria-hidden />}>
            <p>沒有符合的報價。</p>
          </EmptyState>
        ) : (
          <div className="relative overflow-x-auto rounded-md border border-border bg-card">
            <table className="w-full min-w-[40rem] text-sm">
              <thead className="bg-muted text-left">
                <tr>
                  <th scope="col" className="px-3 py-2 font-medium">報價</th>
                  <th scope="col" className="px-3 py-2 font-medium">顧客</th>
                  <th scope="col" className="px-3 py-2 font-medium">商品</th>
                  <th scope="col" className="px-3 py-2 text-right font-medium">售價合計</th>
                  <th scope="col" className="px-3 py-2 text-right font-medium">毛利率</th>
                  <th scope="col" className="px-3 py-2 font-medium">更新時間</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {list.data.map((q) => (
                  <tr key={q.id} className={q.id === current ? "bg-primary-soft/50" : undefined}>
                    <td className="px-3 py-2">
                      <button
                        type="button"
                        onClick={() => setCurrent(q.id)}
                        aria-current={q.id === current ? "true" : undefined}
                        className="press flex min-h-9 cursor-pointer items-center gap-2 rounded-md px-1 font-medium text-secondary-text hover:underline"
                      >
                        #{q.id}
                        <Badge tone={adminQuoteTone(q.status)}>{adminQuoteLabel(q.status)}</Badge>
                      </button>
                    </td>
                    <td className="px-3 py-2">{q.customer_label || "—"}</td>
                    <td className="px-3 py-2">
                      {q.first_item_name}
                      {q.item_count > 1 && (
                        <span className="text-muted-foreground"> 等 {q.item_count} 項</span>
                      )}
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums">{formatTwd(q.price_twd)}</td>
                    <td className="px-3 py-2 text-right tabular-nums">
                      {q.actual_margin === null ? "—" : `${(Number(q.actual_margin) * 100).toFixed(1)}%`}
                    </td>
                    <td className="px-3 py-2 tabular-nums">{formatDateTime(q.updated_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
