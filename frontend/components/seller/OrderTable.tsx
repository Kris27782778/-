"use client";

import { useCallback, useEffect, useState } from "react";
import { CircleAlert, Inbox, RefreshCw } from "pulsoicon-react";

import Badge from "@/components/ui/Badge";
import { api, type Order } from "@/lib/api";
import { paymentLabel, paymentTone, statusLabel, statusTone } from "@/lib/labels";

const TH = "px-4 py-3 font-medium whitespace-nowrap";
const TD = "px-4 py-3";

export default function OrderTable() {
  const [orders, setOrders] = useState<Order[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api
      .orders()
      .then((list) => {
        setOrders(list);
        setError(null);
      })
      .catch((e: Error) => setError(e.message));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center justify-between gap-3">
        <p className="text-sm text-muted-foreground" aria-live="polite">
          {orders ? `共 ${orders.length} 筆訂單` : "載入中…"}
        </p>
        <button
          type="button"
          className="flex min-h-11 cursor-pointer items-center gap-1.5 rounded-md border border-border-strong bg-card px-3.5 text-sm font-medium text-foreground transition-colors duration-200 ease-(--ease-out) hover:bg-muted"
          onClick={load}
        >
          <RefreshCw size={18} strokeWidth={1.75} aria-hidden />
          重新整理
        </button>
      </div>

      {error && (
        <p
          role="alert"
          className="flex items-start gap-2 rounded-md bg-danger-soft px-4 py-2.5 text-sm text-danger"
        >
          <CircleAlert size={18} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0" />
          {error}
        </p>
      )}

      <div className="overflow-x-auto rounded-lg border border-border bg-card shadow-md">
        <table className="w-full min-w-[720px] text-left text-sm">
          <thead className="border-b border-border bg-muted/40 text-muted-foreground">
            <tr>
              <th className={TH}>#</th>
              <th className={TH}>顧客</th>
              <th className={TH}>品項</th>
              <th className={`${TH} text-right`}>總價（NT$）</th>
              <th className={TH}>物流狀態</th>
              <th className={TH}>付款</th>
              <th className={TH}>建立時間</th>
            </tr>
          </thead>
          <tbody>
            {orders?.length === 0 && (
              <tr>
                <td colSpan={7} className="px-4 py-12 text-center text-muted-foreground">
                  <Inbox size={28} strokeWidth={1.5} aria-hidden className="mx-auto mb-2" />
                  目前沒有訂單
                </td>
              </tr>
            )}
            {orders?.map((o) => (
              <tr
                key={o.id}
                className="border-t border-border align-top transition-colors duration-150 first:border-t-0 hover:bg-background/60"
              >
                <td className={`${TD} text-muted-foreground tabular-nums`}>{o.id}</td>
                <td className={`${TD} whitespace-nowrap`}>
                  <div className="font-medium">{o.customer.name}</div>
                  <div className="text-xs text-muted-foreground tabular-nums">
                    {o.customer.phone}
                  </div>
                </td>
                <td className={`${TD} min-w-64`}>
                  <ul className="flex flex-col gap-1">
                    {o.items.map((item, i) => (
                      <li key={i} className="flex flex-wrap items-center gap-1.5">
                        <span>
                          {item.product_name} · {item.version}
                          <span className="text-muted-foreground"> × {item.qty}</span>
                        </span>
                        {item.variant_id === null && <Badge tone="warning">查無此規格</Badge>}
                      </li>
                    ))}
                  </ul>
                </td>
                <td className={`${TD} text-right font-medium whitespace-nowrap tabular-nums`}>
                  {o.total_twd?.toLocaleString() ?? "—"}
                </td>
                <td className={TD}>
                  <Badge tone={statusTone(o.status)} withIcon>
                    {statusLabel(o.status)}
                  </Badge>
                </td>
                <td className={TD}>
                  <Badge tone={paymentTone(o.payment_status)}>
                    {paymentLabel(o.payment_status)}
                  </Badge>
                </td>
                <td className={`${TD} whitespace-nowrap text-muted-foreground tabular-nums`}>
                  {new Date(o.created_at).toLocaleString("zh-TW")}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
