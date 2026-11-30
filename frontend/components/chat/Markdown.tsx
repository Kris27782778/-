"use client";

import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

// LLM 的回覆常用 Markdown（表格、粗體、清單），這裡轉成畫面上的格式。
// 不開啟 HTML 解析，回覆中的 <br> 等標籤會以文字顯示，避免插入任意 HTML。
export default function Markdown({ children }: { children: string }) {
  return (
    <div className="flex flex-col gap-2 leading-relaxed [&_ol]:list-decimal [&_ol]:pl-5 [&_ul]:list-disc [&_ul]:pl-5 [&_h3]:font-bold [&_h2]:font-bold [&_code]:rounded-sm [&_code]:bg-muted [&_code]:px-1 [&_strong]:font-bold [&_a]:text-secondary-text [&_a]:underline">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          table: (props) => (
            <div className="overflow-x-auto">
              <table className="min-w-full border-collapse text-sm" {...props} />
            </div>
          ),
          th: (props) => (
            <th
              className="border border-border bg-muted px-2.5 py-1.5 text-left font-medium"
              {...props}
            />
          ),
          td: (props) => (
            <td className="border border-border px-2.5 py-1.5 tabular-nums" {...props} />
          ),
        }}
      >
        {children}
      </ReactMarkdown>
    </div>
  );
}
