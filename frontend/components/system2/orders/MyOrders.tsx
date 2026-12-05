"use client";

import { Package, ShoppingBag } from "pulsoicon-react";
import Link from "next/link";
import { useState } from "react";

import CustomerOrderCard from "@/components/system2/orders/CustomerOrderCard";
import { EmptyState, ErrorBox } from "@/components/ui/PageHeader";
import PageHeader from "@/components/ui/PageHeader";
import { Loading } from "@/components/system/Guards";
import { client } from "@/lib/system2-client";
import type { CustomerOrder } from "@/lib/system2-domain";
import { useLoad } from "@/lib/use-load";

type Filter = "active" | "done";

// 已結束的訂單（取消、已付清）放到「已結束」，其他都是進行中。只是分頁顯示，不影響流程。
const isDone = (o: CustomerOrder) => o.status === "cancelled" || o.payment_status === "paid";

const loadOrders = () => client.myOrders();
const loadPaymentInfo = () => client.paymentInfo();

export default function MyOrders() {
  const orders = useLoad(loadOrders);
  const paymentInfo = useLoad(loadPaymentInfo);
  const [filter, setFilter] = useState<Filter>("active");

  const replace = (updated: CustomerOrder) =>
    orders.setData((prev) => prev?.map((o) => (o.id === updated.id ? updated : o)) ?? prev);

  const list = orders.data?.filter((o) => (filter === "done" ? isDone(o) : !isDone(o))) ?? [];

  return (
    <div className="flex flex-col gap-5 pb-10">
      <PageHeader
        title="我的訂單"
        description="查看每筆訂單的進度；被退回的訂單可以重新確認或取消，已接單的訂單在這裡上傳訂金匯款證明。"
        uses={["myOrders", "paymentInfo", "reconfirmOrder", "cancelOrder", "uploadPaymentProof"]}
      />

      <div role="tablist" aria-label="訂單分類" className="flex gap-1">
        {(
          [
            ["active", "進行中"],
            ["done", "已結束"],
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
            {orders.data && (
              <span className="rounded-full bg-muted px-1.5 text-xs text-muted-foreground tabular-nums">
                {orders.data.filter((o) => (key === "done" ? isDone(o) : !isDone(o))).length}
              </span>
            )}
          </button>
        ))}
      </div>

      {orders.error && <ErrorBox message={orders.error} onRetry={orders.reload} />}
      {orders.loading && <Loading />}
      {orders.data && list.length === 0 && (
        <EmptyState icon={<ShoppingBag size={28} strokeWidth={1.5} aria-hidden />}>
          {filter === "active" ? (
            <>
              <p>目前沒有進行中的訂單。</p>
              <Link href="/shop" className="font-medium text-primary underline">
                去逛開放代購的商品
              </Link>
            </>
          ) : (
            <p>還沒有已結束的訂單。</p>
          )}
        </EmptyState>
      )}

      <div className="flex flex-col gap-4">
        {list.map((order) => (
          <CustomerOrderCard
            key={order.id}
            order={order}
            paymentInfo={paymentInfo.data}
            onChange={replace}
            onReload={orders.reload}
          />
        ))}
      </div>

      {orders.data && orders.data.length > 0 && (
        <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <Package size={14} strokeWidth={1.75} aria-hidden />
          訂單狀態由管理者更新，每次更新都會發通知給您。
        </p>
      )}
    </div>
  );
}
