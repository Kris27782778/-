"use client";

import Link from "next/link";
import { ArrowRight, ChevronLeft, ChevronRight } from "pulsoicon-react";
import { useCallback, useState } from "react";

import DivisorBanner from "@/components/system2/seller/DivisorBanner";
import PageHeader, { ErrorBox } from "@/components/ui/PageHeader";
import { formatDateTime, formatTwd } from "@/lib/format";
import { client } from "@/lib/system2-client";
import type { DashboardRevenue, DashboardTodo } from "@/lib/system2-domain";
import { useLoad } from "@/lib/use-load";

// 待辦：每一項連到處理它的頁面。數字的定義在後端 dashboard_service，這裡只顯示。
type TodoItem = { key: keyof DashboardTodo; label: string; hint: string; href: string };

// 依訂單流程的順序排；詢價與報價另外一組
const ORDER_ITEMS: TodoItem[] = [
  { key: "pending_review", label: "待確認訂單", hint: "顧客已送出，等你接單或退回", href: "/seller/orders?tab=review" },
  { key: "pending_proofs", label: "待核對訂金", hint: "顧客上傳了匯款證明", href: "/seller/payments?tab=deposit" },
  { key: "to_purchase", label: "待採購", hint: "已付訂金，可以去韓國下單", href: "/seller/shipments?tab=not_purchased" },
  { key: "in_transit", label: "運送中", hint: "已採購到打包中，還沒寄 7-ELEVEN", href: "/seller/shipments?tab=in_transit" },
  { key: "unsettled_batches", label: "待結算批次", hint: "集運已寄出，等帳單結算運費", href: "/seller/shipments?tab=batches" },
  { key: "arrived_unpaid", label: "取貨與尾款", hint: "已寄 7-ELEVEN，等取貨與尾款入帳", href: "/seller/payments?tab=balance" },
];

const OTHER_ITEMS: TodoItem[] = [
  { key: "open_requests", label: "待處理詢價", hint: "顧客問了資料庫沒有的商品", href: "/seller/requests" },
  { key: "draft_admin_quotes", label: "草稿報價", hint: "AI 報價還沒確認", href: "/seller/quotes" },
];

const loadDivisor = () => client.divisorStatus();
const loadTodo = () => client.dashboardTodo();

function monthLabel(month: string) {
  const [year, mon] = month.split("-");
  return `${year} 年 ${Number(mon)} 月`;
}

const percent = (margin: string | null) =>
  margin === null ? "—" : `${(Number(margin) * 100).toFixed(1)}%`;

// 後台總覽：管理者登入後的首頁。上面是要處理的事，下面是近三個月的預估營收與毛利。
export default function OverviewDashboard() {
  // 待辦和月份無關，只讀一次；切換月份只重讀營收。上個月、下個月由後端給
  const todo = useLoad(loadTodo);
  const [month, setMonth] = useState<string | null>(null); // null＝後端預設的這個月
  const loadRevenue = useCallback(() => client.dashboardRevenue(month ?? undefined), [month]);
  const revenue = useLoad(loadRevenue);
  const divisor = useLoad(loadDivisor);

  return (
    <div className="flex flex-col gap-6 pb-10">
      <PageHeader
        title="總覽"
        description="要處理的事與近三個月的營收；數字都從資料庫即時計算。"
        uses={["dashboardTodo", "dashboardRevenue", "divisorStatus", "confirmDivisor"]}
      />

      {divisor.data && (
        <DivisorBanner
          status={divisor.data}
          onConfirm={async (body) => {
            const latest = await client.confirmDivisor(body);
            divisor.setData({ latest, confirmed_today: true });
          }}
        />
      )}

      {todo.error ? (
        <ErrorBox message={todo.error} onRetry={todo.reload} />
      ) : todo.data ? (
        <TodoSection todo={todo.data} />
      ) : (
        <p className="text-sm text-muted-foreground">讀取中…</p>
      )}

      {revenue.error ? (
        <ErrorBox message={revenue.error} onRetry={revenue.reload} />
      ) : (
        revenue.data && <RevenueSection report={revenue.data} onPick={setMonth} />
      )}
    </div>
  );
}

function TodoSection({ todo }: { todo: DashboardTodo }) {
  return (
    <section aria-labelledby="todo-heading" className="flex flex-col gap-3">
      <h2 id="todo-heading" className="font-serif text-xl font-bold">
        要處理的事
      </h2>
      <TodoGroup title="訂單" items={ORDER_ITEMS} todo={todo} />
      <TodoGroup title="詢價與報價" items={OTHER_ITEMS} todo={todo} />
    </section>
  );
}

function TodoGroup({ title, items, todo }: { title: string; items: TodoItem[]; todo: DashboardTodo }) {
  return (
    <div className="flex flex-col gap-1.5">
      <h3 className="text-sm font-medium text-muted-foreground">{title}</h3>
      {/* 格線：每格畫左、上框線，外框蓋掉最外圈，換行時不會多出空白格的框線 */}
      <div className="overflow-hidden rounded-md border border-border bg-card">
        <ul className="-mt-px -ml-px grid grid-cols-[repeat(auto-fill,minmax(11rem,1fr))]">
          {items.map((item) => (
            <TodoCell key={item.key} item={item} todo={todo} />
          ))}
        </ul>
      </div>
    </div>
  );
}

function TodoCell({ item, todo }: { item: TodoItem; todo: DashboardTodo }) {
  const { key, label, hint, href } = item;
  const count = todo[key];
  const idle = count === 0;
  return (
    <li className="border-t border-l border-border">
      <Link
        href={href}
        className={`group flex h-full min-h-24 flex-col gap-1 px-4 py-3 hover:bg-muted ${
          idle ? "text-muted-foreground" : ""
        }`}
      >
        <span className="flex items-center justify-between gap-2 text-sm font-medium">
          {label}
          <ArrowRight
            size={16}
            strokeWidth={1.75}
            aria-hidden
            className="opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100"
          />
        </span>
        <span className={`font-serif text-3xl font-bold tabular-nums ${idle ? "" : "text-primary"}`}>
          {count}
          <span className="sr-only"> 筆</span>
        </span>
        {key === "arrived_unpaid" && todo.balance_due_twd > 0 ? (
          <span className="text-xs text-foreground">
            待收 {formatTwd(todo.balance_due_twd)}（含台灣運費，賣貨便代收）
          </span>
        ) : (
          <span className="text-xs">{hint}</span>
        )}
      </Link>
    </li>
  );
}

function RevenueSection({
  report,
  onPick,
}: {
  report: DashboardRevenue;
  onPick: (month: string) => void;
}) {
  const { months, month: shown, previous_month, next_month, generated_at: generatedAt } = report;
  const [selected] = months;
  return (
    <section aria-labelledby="revenue-heading" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="revenue-heading" className="font-serif text-xl font-bold">
          預估營收與毛利
        </h2>
        <div role="group" aria-label="切換月份" className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => onPick(previous_month)}
            className="press flex min-h-11 cursor-pointer items-center gap-1 rounded-md px-2 text-sm font-medium hover:bg-muted"
          >
            <ChevronLeft size={18} strokeWidth={1.75} aria-hidden />
            上個月
          </button>
          <span className="min-w-24 text-center text-sm font-medium tabular-nums" aria-live="polite">
            {monthLabel(shown)}
          </span>
          <button
            type="button"
            onClick={() => next_month && onPick(next_month)}
            disabled={next_month === null}
            className="press flex min-h-11 cursor-pointer items-center gap-1 rounded-md px-2 text-sm font-medium hover:bg-muted disabled:cursor-not-allowed disabled:opacity-40"
          >
            下個月
            <ChevronRight size={18} strokeWidth={1.75} aria-hidden />
          </button>
        </div>
      </div>

      <dl className="grid gap-x-6 gap-y-2 rounded-md border border-border bg-card px-4 py-3 sm:grid-cols-4">
        <Figure label="營收" value={formatTwd(selected.revenue_twd)} />
        <Figure label="毛利" value={formatTwd(selected.gross_profit_twd)} />
        <Figure label="毛利率" value={percent(selected.margin)} />
        <Figure label="接單筆數" value={String(selected.order_count)} />
      </dl>

      {selected.settled_count > 0 && (
        <p className="rounded-md border border-border bg-card px-4 py-3 text-sm">
          其中 {selected.settled_count} 筆的集運已結算：預估毛利{" "}
          <span className="tabular-nums">{formatTwd(selected.settled_estimated_profit_twd)}</span>，實際毛利{" "}
          <span className="font-bold tabular-nums">{formatTwd(selected.settled_actual_profit_twd)}</span>
          （
          {selected.settled_actual_profit_twd >= selected.settled_estimated_profit_twd ? "比預估多 " : "比預估少 "}
          {formatTwd(Math.abs(selected.settled_actual_profit_twd - selected.settled_estimated_profit_twd))}
          ，用實際採購價與分攤的集運帳單計算）。
        </p>
      )}

      <div className="relative overflow-x-auto rounded-md border border-border bg-card">
        <table className="w-full min-w-[36rem] text-sm">
          <caption className="sr-only">近三個月的預估營收與毛利</caption>
          <thead className="bg-muted text-left">
            <tr>
              <th scope="col" className="px-3 py-2 font-medium">月份</th>
              <th scope="col" className="px-3 py-2 text-right font-medium">接單筆數</th>
              <th scope="col" className="px-3 py-2 text-right font-medium">營收</th>
              <th scope="col" className="px-3 py-2 text-right font-medium">成本</th>
              <th scope="col" className="px-3 py-2 text-right font-medium">毛利</th>
              <th scope="col" className="px-3 py-2 text-right font-medium">毛利率</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border tabular-nums">
            {months.map((m) => (
              <tr key={m.month} className={m.month === shown ? "bg-primary-soft/50" : undefined}>
                <th scope="row" className="px-3 py-2 text-left font-medium">{monthLabel(m.month)}</th>
                <td className="px-3 py-2 text-right">{m.order_count}</td>
                <td className="px-3 py-2 text-right">{formatTwd(m.revenue_twd)}</td>
                <td className="px-3 py-2 text-right">{formatTwd(m.cost_twd)}</td>
                <td className="px-3 py-2 text-right">{formatTwd(m.gross_profit_twd)}</td>
                <td className="px-3 py-2 text-right">{percent(m.margin)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <p className="text-xs text-muted-foreground">
        依接單鎖價的時間分月（臺灣時間），不含已取消的訂單；成本用接單當下估算的運費，所以是預估；集運批次結算後另外列出那些訂單的實際毛利。賣貨便運費由顧客支付，不算營收。資料時間{" "}
        {formatDateTime(generatedAt)}。
      </p>
    </section>
  );
}

function Figure({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex flex-col">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="font-serif text-2xl font-bold tabular-nums">{value}</dd>
    </div>
  );
}
