import { formatTwd } from "@/lib/format";
import type { OrderAdjustment } from "@/lib/system2-domain";

// 修改前後對照：顧客與管理者看到的是同一份（後端算好的 before／after）
export default function AdjustmentCompare({ adjustment }: { adjustment: OrderAdjustment }) {
  const { before, after } = adjustment;
  const rows: [string, number, number][] = [
    ["商品金額", before.price_twd, after.price_twd],
    ["訂金", before.deposit_twd, after.deposit_twd],
    ["取貨付款", before.cod_twd, after.cod_twd],
  ];
  return (
    <div className="flex flex-col gap-2 text-sm">
      <p>
        缺貨：
        {adjustment.removals.map((r) => `${r.name} × ${r.qty}`).join("、")}
      </p>
      <table className="w-full text-left tabular-nums">
        <thead className="text-muted-foreground">
          <tr>
            <th className="py-1 font-normal" scope="col">
              <span className="sr-only">項目</span>
            </th>
            <th className="py-1 text-right font-normal" scope="col">
              修改前
            </th>
            <th className="py-1 text-right font-normal" scope="col">
              修改後
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([label, b, a]) => (
            <tr key={label} className="border-t border-border">
              <th scope="row" className="py-1 font-normal">
                {label}
              </th>
              <td className="py-1 text-right text-muted-foreground">{formatTwd(b)}</td>
              <td className="py-1 text-right font-medium">{formatTwd(a)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {after.refund_twd > 0 && (
        <p className="font-medium">已付的訂金超過新金額，差額 {formatTwd(after.refund_twd)} 會退還。</p>
      )}
    </div>
  );
}
