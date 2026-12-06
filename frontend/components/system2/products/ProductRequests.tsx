"use client";

import { Ban, ExternalLink, Inbox, PackagePlus } from "pulsoicon-react";
import { useState } from "react";

import ProductForm, { FormDialog } from "@/components/system2/products/ProductForm";
import { ReasonDialog } from "@/components/system2/seller/SellerDialogs";
import { Loading } from "@/components/system/Guards";
import Badge from "@/components/ui/Badge";
import PageHeader, { EmptyState, ErrorBox } from "@/components/ui/PageHeader";
import { formatDateTime } from "@/lib/format";
import { client } from "@/lib/system2-client";
import type { ProductRequestStatus, SellerProductRequest } from "@/lib/system2-domain";
import { useLoad } from "@/lib/use-load";

const STATUS: Record<ProductRequestStatus, { label: string; tone: "warning" | "success" | "danger" }> = {
  open: { label: "待處理", tone: "warning" },
  fulfilled: { label: "已建檔", tone: "success" },
  rejected: { label: "已婉拒", tone: "danger" },
};

const loadRequests = () => client.productRequests();
const loadEstimates = () => client.weightEstimates();

// 顧客問到還沒建檔的商品時送出的詢價。建檔或婉拒後，後端會自動通知顧客。
export default function ProductRequests() {
  const requests = useLoad(loadRequests);
  const estimates = useLoad(loadEstimates);
  const [filter, setFilter] = useState<"open" | "handled">("open");
  const [fulfilling, setFulfilling] = useState<SellerProductRequest | null>(null);
  const [rejecting, setRejecting] = useState<SellerProductRequest | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  function replace(updated: SellerProductRequest, message: string) {
    requests.setData((prev) => prev?.map((r) => (r.id === updated.id ? updated : r)) ?? prev);
    setNotice(message);
  }

  const all = requests.data ?? [];
  const openCount = all.filter((r) => r.status === "open").length;
  const list = all.filter((r) => (filter === "open" ? r.status === "open" : r.status !== "open"));

  return (
    <div className="flex flex-col gap-5 pb-10">
      <PageHeader
        title="詢價請求"
        description="顧客想買、但資料庫還沒有的商品。按「建檔」新增商品後，這筆詢價就完成，顧客會收到通知。"
        uses={["productRequests", "fulfillProductRequest", "parseProductUrl", "parseProductText", "rejectProductRequest", "weightEstimates"]}
      />

      <div role="tablist" aria-label="詢價分類" className="flex gap-1">
        {(
          [
            ["open", `待處理`],
            ["handled", "已處理"],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={filter === key}
            onClick={() => setFilter(key)}
            className={`press flex min-h-11 cursor-pointer items-center gap-1.5 rounded-md px-3 text-sm font-medium ${
              filter === key ? "bg-primary-soft text-primary" : "hover:bg-muted"
            }`}
          >
            {label}
            {key === "open" && openCount > 0 && (
              <span className="min-w-5 rounded-full bg-primary px-1.5 text-center text-xs text-on-primary tabular-nums">
                {openCount}
              </span>
            )}
          </button>
        ))}
      </div>

      {notice && (
        <p role="status" className="animate-enter rounded-md bg-success-soft px-4 py-2.5 text-sm text-success">
          {notice}
        </p>
      )}
      {requests.error && <ErrorBox message={requests.error} onRetry={requests.reload} />}
      {requests.loading && <Loading />}
      {requests.data && list.length === 0 && (
        <EmptyState icon={<Inbox size={28} strokeWidth={1.5} aria-hidden />}>
          <p>{filter === "open" ? "沒有待處理的詢價。" : "還沒有處理過的詢價。"}</p>
        </EmptyState>
      )}

      <ul className="flex flex-col gap-3">
        {list.map((r) => (
          <li key={r.id} className="flex flex-col gap-3 rounded-lg border border-border bg-card p-4 shadow-sm">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-sm">
              <span className="text-muted-foreground tabular-nums">#{r.id}</span>
              <span className="font-medium">{r.customer_name}</span>
              <Badge tone={STATUS[r.status].tone} withIcon>
                {STATUS[r.status].label}
              </Badge>
              <span className="ml-auto text-xs text-muted-foreground tabular-nums">
                {formatDateTime(r.created_at)}
              </span>
            </div>
            {/* 顧客的原話只當資料顯示（憲法第三條第 3 款） */}
            <blockquote className="rounded-md bg-background px-3 py-2.5 text-sm break-words">
              {r.query_text}
            </blockquote>
            {r.url && (
              <a href={r.url} target="_blank" rel="noopener noreferrer" className="inline-flex w-fit items-center gap-1 text-sm break-all text-secondary-text underline">
                {r.url}
                <ExternalLink size={14} strokeWidth={1.75} aria-hidden className="shrink-0" />
              </a>
            )}
            {r.status === "fulfilled" && (
              <p className="text-sm text-success">
                已建檔為「{r.product_name}」{r.handled_at && `（${formatDateTime(r.handled_at)}）`}
              </p>
            )}
            {r.status === "rejected" && <p className="text-sm text-danger">婉拒原因：{r.reject_reason}</p>}
            {r.status === "open" && (
              <div className="flex flex-wrap justify-end gap-2 border-t border-border pt-3">
                <button
                  type="button"
                  onClick={() => {
                    setNotice(null);
                    setRejecting(r);
                  }}
                  className="press flex min-h-11 cursor-pointer items-center gap-1.5 rounded-md border border-border-strong bg-card px-4 text-sm font-medium hover:bg-muted"
                >
                  <Ban size={18} strokeWidth={1.75} aria-hidden />
                  婉拒
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setNotice(null);
                    setFulfilling(r);
                  }}
                  className="press flex min-h-11 cursor-pointer items-center gap-1.5 rounded-md bg-primary px-4 text-sm font-medium text-on-primary hover:bg-primary-hover"
                >
                  <PackagePlus size={18} strokeWidth={1.75} aria-hidden />
                  建檔
                </button>
              </div>
            )}
          </li>
        ))}
      </ul>

      <FormDialog open={fulfilling !== null} title="為這筆詢價建檔" onClose={() => setFulfilling(null)}>
        {fulfilling && (
          <div className="flex flex-col gap-4">
            <p className="rounded-md bg-background px-3 py-2 text-sm">
              <span className="text-muted-foreground">{fulfilling.customer_name} 詢問：</span>
              {fulfilling.query_text}
            </p>
            <ProductForm
              estimates={estimates.data ?? []}
              prefill={{
                source_url: fulfilling.url ?? "",
                note: `顧客詢價 #${fulfilling.id}：${fulfilling.query_text}`,
              }}
              submitLabel="建檔並通知顧客"
              onCancel={() => setFulfilling(null)}
              onSubmit={async (product, imageFile) => {
                const updated = await client.fulfillProductRequest(fulfilling.id, { product });
                if (imageFile && updated.product_id) {
                  await client.uploadProductImage(updated.product_id, imageFile);
                }
                setFulfilling(null);
                replace(updated, `已建檔「${updated.product_name}」，已通知 ${updated.customer_name}。`);
              }}
            />
          </div>
        )}
      </FormDialog>

      <ReasonDialog
        open={rejecting !== null}
        title="婉拒詢價"
        confirmLabel="婉拒"
        required
        placeholder="例如：食品無法寄送到台灣（海關限制）。"
        help="顧客會在通知裡看到這段原因。"
        summary={rejecting && <p className="rounded-md bg-background px-3 py-2">{rejecting.query_text}</p>}
        onClose={() => setRejecting(null)}
        onConfirm={async (reason) => {
          if (!rejecting) return;
          const updated = await client.rejectProductRequest(rejecting.id, reason);
          setRejecting(null);
          replace(updated, `已婉拒，已通知 ${updated.customer_name}。`);
        }}
      />
    </div>
  );
}
