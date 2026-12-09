"use client";

import { BookOpen, Lock } from "pulsoicon-react";
import { useEffect } from "react";

import Markdown from "@/components/chat/Markdown";
import { Loading } from "@/components/system/Guards";
import PageHeader, { EmptyState, ErrorBox } from "@/components/ui/PageHeader";
import { client } from "@/lib/system2-client";
import { useLoad } from "@/lib/use-load";

// 購物規則：整份代購規則文件。內容來自 rules-rag-mcp 的 MCP Resource（rules://documents/{name}），
// 和聊天裡「規則出處」卡引用的是同一份；哪些段落顧客看不到由 MCP Server 決定，前端只負責顯示。

const loadRules = () => client.rules();

export default function RulesPage() {
  const rules = useLoad(loadRules);

  // 從規則出處卡連過來（/rules#rules-3）：資料讀完後才有那一段，要自己捲過去
  useEffect(() => {
    if (!rules.data) return;
    const id = decodeURIComponent(window.location.hash.slice(1));
    if (id) document.getElementById(id)?.scrollIntoView({ block: "start" });
  }, [rules.data]);

  return (
    <div className="flex flex-col gap-5 pb-10">
      <PageHeader
        title="購物規則"
        description="訂金、取消、退款、缺貨與配送等規則。AI 回答規則問題時引用的就是這份文件。"
        uses={["rules"]}
      />

      {rules.error && <ErrorBox message={rules.error} onRetry={rules.reload} />}
      {rules.loading && <Loading />}
      {rules.data && rules.data.documents.length === 0 && (
        <EmptyState icon={<BookOpen size={28} strokeWidth={1.5} aria-hidden />}>
          <p>目前沒有可以顯示的規則文件。</p>
        </EmptyState>
      )}

      {rules.data?.documents.map((doc) => (
        <section
          key={doc.name}
          aria-labelledby={`doc-${doc.name}`}
          className="flex flex-col gap-4 rounded-lg border border-border bg-card p-5 shadow-sm"
        >
          <header className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <h2 id={`doc-${doc.name}`} className="font-serif text-xl font-bold">
              {doc.title}
            </h2>
            <span className="text-xs text-muted-foreground">版本 {doc.version}</span>
          </header>
          {doc.sections.map((s) => (
            <article
              key={s.anchor}
              id={s.anchor}
              className="flex scroll-mt-4 flex-col gap-2 rounded-md border-l-2 border-secondary px-3 py-1 target:bg-primary-soft"
            >
              <h3 className="flex flex-wrap items-center gap-2 font-bold">
                {s.section}
                {s.audience === "internal" && (
                  <span className="flex items-center gap-1 rounded-sm bg-warning-soft px-1.5 py-0.5 text-xs font-medium text-warning">
                    <Lock size={12} strokeWidth={1.75} aria-hidden />
                    內部，顧客看不到
                  </span>
                )}
              </h3>
              <Markdown>{s.text}</Markdown>
            </article>
          ))}
        </section>
      ))}
    </div>
  );
}
