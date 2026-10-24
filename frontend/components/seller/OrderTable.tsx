"use client";

import { useCallback, useEffect, useState } from "react";

import { api, type Order } from "@/lib/api";
import { paymentLabel, statusLabel } from "@/lib/labels";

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
      <div className="flex items-center justify-between">
        <p className="text-sm text-zinc-600">
          {orders ? `共 ${orders.length} 筆訂單` : "載入中…"}
        </p>
        <button
          type="button"
          className="rounded-md border border-zinc-300 px-3 py-1 text-sm hover:bg-zinc-100"
          onClick={load}
        >
          重新整理
        </button>
      </div>

      {error && (
        <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">
          {error}
        </p>
      )}

      <div className="overflow-x-auto rounded-lg border border-zinc-200 bg-white">
        <table className="w-full text-left text-sm">
          <thead className="bg-zinc-50 text-zinc-600">
            <tr>
              <th className="px-3 py-2">#</th>
              <th className="px-3 py-2">顧客</th>
              <th className="px-3 py-2">品項</th>
              <th className="px-3 py-2 text-right">總價（NT$）</th>
              <th className="px-3 py-2">物流狀態</th>
              <th className="px-3 py-2">付款</th>
              <th className="px-3 py-2">建立時間</th>
            </tr>
          </thead>
          <tbody>
            {orders?.map((o) => (
              <tr key={o.id} className="border-t border-zinc-100 align-top">
                <td className="px-3 py-2 tabular-nums">{o.id}</td>
                <td className="px-3 py-2">
                  {o.customer.name}
                  <div className="text-xs text-zinc-500">{o.customer.phone}</div>
                </td>
                <td className="px-3 py-2">
                  <ul className="flex flex-col gap-0.5">
                    {o.items.map((item, i) => (
                      <li key={i}>
                        {item.product_name} · {item.version} × {item.qty}
                        {item.variant_id === null && (
                          <span className="ml-1 rounded bg-amber-100 px-1 text-xs text-amber-800">
                            查無此規格
                          </span>
                        )}
                      </li>
                    ))}
                  </ul>
                </td>
                <td className="px-3 py-2 text-right tabular-nums">
                  {o.total_twd?.toLocaleString() ?? "—"}
                </td>
                <td className="px-3 py-2">{statusLabel(o.status)}</td>
                <td className="px-3 py-2">{paymentLabel(o.payment_status)}</td>
                <td className="px-3 py-2 tabular-nums text-zinc-500">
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
