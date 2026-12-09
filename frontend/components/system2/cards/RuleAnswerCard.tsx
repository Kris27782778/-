"use client";

import { BookOpen, UserRound } from "pulsoicon-react";
import Link from "next/link";
import { useId } from "react";

import type { RuleAnswerCard as RuleAnswerCardData } from "@/lib/system2-types";

// 規則出處卡：AI 回答代購規則時附上條文出處；文件沒寫的會轉給管理者，不讓 AI 自己承諾（C8）。
export default function RuleAnswerCard({ card }: { card: RuleAnswerCardData }) {
  const titleId = useId();
  return (
    <section
      aria-labelledby={titleId}
      className="animate-enter w-full max-w-md overflow-hidden rounded-lg border border-border bg-card text-card-foreground shadow-sm"
    >
      <header className="border-b border-border px-4 py-3">
        <h3 id={titleId} className="flex items-center gap-2 font-serif text-base font-bold">
          <BookOpen size={18} strokeWidth={1.75} aria-hidden className="text-primary" />
          規則出處
        </h3>
      </header>
      <div className="flex flex-col gap-3 px-4 py-4 text-sm">
        {card.citations.length > 0 ? (
          <ul className="flex flex-col gap-3">
            {card.citations.map((c, i) => (
              <li key={i} className="flex flex-col gap-1">
                <p className="text-xs text-muted-foreground">
                  {c.document_title}（{c.document_version}）· {c.section}
                </p>
                <blockquote className="border-l-2 border-secondary pl-3 leading-relaxed">
                  {c.excerpt}
                </blockquote>
                {c.anchor && (
                  <Link
                    href={`/rules#${c.anchor}`}
                    className="w-fit text-xs font-medium text-primary underline underline-offset-2"
                  >
                    看完整條文
                  </Link>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-muted-foreground">代購規則文件裡沒有找到相關條文。</p>
        )}
        {card.escalated_to_seller && (
          <p className="flex items-start gap-2 rounded-md bg-info-soft px-3 py-2 text-info">
            <UserRound size={16} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0" />
            這個問題已轉給管理者，會由管理者親自回覆您。
          </p>
        )}
      </div>
    </section>
  );
}
