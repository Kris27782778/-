import { formatTwd } from "@/lib/format";
import type { PaymentBreakdown } from "@/lib/system2-types";

// 付款明細。每個金額都直接取自後端的 PaymentBreakdown，前端不加總、不換算（憲法第四條第 3 款）。
export default function PaymentSummary({ payment }: { payment: PaymentBreakdown }) {
  const rows = [
    { label: "商品金額", value: payment.price_twd },
    { label: "訂金", value: payment.deposit_twd },
    { label: "尾款", value: payment.balance_twd },
    { label: "賣貨便運費", value: payment.tw_shipping_twd },
    // 已確認的超重補款（docs/10）；沒有補款就不顯示這一行
    ...(payment.surcharge_twd ? [{ label: "超重補款", value: payment.surcharge_twd }] : []),
  ];

  return (
    <dl className="flex flex-col gap-1.5 text-sm">
      {rows.map((row) => (
        <div key={row.label} className="flex justify-between gap-4">
          <dt className="text-muted-foreground">{row.label}</dt>
          <dd className="tabular-nums">{formatTwd(row.value)}</dd>
        </div>
      ))}
      <div className="mt-1 flex items-baseline justify-between gap-4 border-t border-border pt-2.5">
        <dt className="font-medium">
          取貨時付款
          <span className="ml-1 text-xs font-normal text-muted-foreground">
            {payment.surcharge_twd ? "（尾款＋運費＋補款）" : "（尾款＋運費）"}
          </span>
        </dt>
        <dd className="text-lg font-bold text-primary tabular-nums">
          {formatTwd(payment.cod_twd)}
        </dd>
      </div>
    </dl>
  );
}
