"use client";

import { ShieldAlert, ShieldCheck } from "pulsoicon-react";
import { useCallback, useState } from "react";

import { Loading } from "@/components/system/Guards";
import Badge from "@/components/ui/Badge";
import PageHeader, { EmptyState, ErrorBox } from "@/components/ui/PageHeader";
import { formatDateTime } from "@/lib/format";
import { auditCheckLabel } from "@/lib/labels";
import { client } from "@/lib/system2-client";
import { useLoad } from "@/lib/use-load";

// 檢查項目與處理方式的中文名稱，只用來顯示。後端新增項目時沒有對應會直接顯示代碼。
// 處理方式對照後端 backend/app/agents/system2/graph.py
const ACTION_LABEL: Record<string, string> = {
  passed: "通過",
  retried: "退回重做",
  escalated: "改回安全訊息",
  unchecked: "未檢查，照實記錄",
};

const AGENT_LABEL: Record<string, string> = {
  coordinator_agent: "總管",
  quote_agent: "報價 AI",
  order_agent: "下單 AI",
  query_agent: "查詢 AI",
  rules_agent: "規則 AI",
  admin_agent: "管理 AI",
};

// 稽核 AI 的檢查紀錄。Demo 時用來展示 System 2 擋下了什麼，也是報告 Verification Log 的來源。
export default function AuditLogs() {
  const [onlyBlocked, setOnlyBlocked] = useState(true);
  // 篩選在後端做：通過的檢查很多，在前端篩會被筆數上限截掉被攔下的紀錄
  const load = useCallback(() => client.auditLogs(onlyBlocked), [onlyBlocked]);
  const logs = useLoad(load);
  const list = logs.data ?? [];

  return (
    <div className="flex flex-col gap-5 pb-10">
      <PageHeader
        title="驗證日誌"
        description="AI 每則回覆送出前都會經過稽核 AI 檢查。這裡列出每次檢查的結果，以及被攔下時的原本內容與修正後內容。"
        uses={["auditLogs"]}
      />

      <label className="flex min-h-11 w-fit cursor-pointer items-center gap-2 text-sm">
        <input type="checkbox" checked={onlyBlocked} onChange={(e) => setOnlyBlocked(e.target.checked)} className="size-5 cursor-pointer accent-primary" />
        只看被攔下的紀錄
      </label>

      {logs.error && <ErrorBox message={logs.error} onRetry={logs.reload} />}
      {logs.loading && <Loading />}
      {logs.data && list.length === 0 && (
        <EmptyState icon={<ShieldCheck size={28} strokeWidth={1.5} aria-hidden />}>
          <p>{onlyBlocked ? "目前沒有被攔下的回覆。" : "還沒有檢查紀錄。"}</p>
        </EmptyState>
      )}

      <ul className="flex flex-col gap-3">
        {list.map((l) => (
          <li key={l.id} className="flex flex-col gap-3 rounded-lg border border-border bg-card p-4 shadow-sm">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-sm">
              {l.passed ? (
                <ShieldCheck size={18} strokeWidth={1.75} aria-hidden className="text-success" />
              ) : (
                <ShieldAlert size={18} strokeWidth={1.75} aria-hidden className="text-danger" />
              )}
              <span className="font-medium">{auditCheckLabel(l.check_type)}</span>
              <Badge tone={l.passed ? "success" : "danger"}>{l.passed ? "通過" : "攔下"}</Badge>
              <span className="text-muted-foreground">
                {AGENT_LABEL[l.agent] ?? l.agent} · 處理：{ACTION_LABEL[l.action_taken] ?? l.action_taken}
              </span>
              <span className="ml-auto text-xs text-muted-foreground tabular-nums">{formatDateTime(l.created_at)}</span>
            </div>
            <div className={`grid gap-3 text-sm ${l.corrected_output ? "md:grid-cols-2" : ""}`}>
              <div className="flex flex-col gap-1">
                <p className="text-xs text-muted-foreground">{l.passed ? "回覆內容" : "原本的回覆（未送出）"}</p>
                <p className={`rounded-md px-3 py-2 whitespace-pre-wrap ${l.passed ? "bg-background" : "bg-danger-soft"}`}>
                  {l.original_output}
                </p>
              </div>
              {l.corrected_output && (
                <div className="flex flex-col gap-1">
                  <p className="text-xs text-muted-foreground">實際送給顧客的回覆</p>
                  <p className="rounded-md bg-success-soft px-3 py-2 whitespace-pre-wrap">{l.corrected_output}</p>
                </div>
              )}
            </div>
            {l.reason && (
              <p className="text-sm">
                <span className="text-muted-foreground">攔下原因：</span>
                {l.reason}
              </p>
            )}
            <p className="text-xs text-muted-foreground">
              {/* AI 審查記的是審查用的模型；程式檢查記的是寫出這則回覆的模型（graph.py write_logs） */}
              {l.check_type.startsWith("llm_review")
                ? `AI 審查模型：${l.model}`
                : `程式檢查${l.model ? ` · 回覆模型：${l.model}` : ""}`}
            </p>
          </li>
        ))}
      </ul>
    </div>
  );
}
