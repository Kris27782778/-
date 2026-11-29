"use client";

// pulsoicon-react 用到 React hooks，必須在 client component 裡使用。

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Cherry, ClipboardList, MessageCircle } from "pulsoicon-react";

const LINKS = [
  { href: "/chat", label: "顧客聊天", Icon: MessageCircle },
  { href: "/seller/orders", label: "管理者後台", Icon: ClipboardList },
];

// 只負責顯示品牌與標示目前所在頁面，不做任何權限判斷。
export default function SiteHeader() {
  const pathname = usePathname();

  return (
    <header className="border-b border-border bg-card">
      <nav
        aria-label="主要導覽"
        className="mx-auto flex max-w-5xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-2"
      >
        <span className="flex items-center gap-2 font-serif text-lg font-bold text-primary">
          <Cherry size={22} strokeWidth={1.75} aria-hidden />
          Cherry Pick.ver AI
        </span>
        <span className="rounded-sm bg-warning-soft px-2 py-0.5 text-xs font-bold text-warning">
          System 1 原型：未加入驗證機制
        </span>
        <div className="flex gap-1">
          {LINKS.map(({ href, label, Icon }) => {
            const active = pathname.startsWith(href);
            return (
              <Link
                key={href}
                href={href}
                aria-current={active ? "page" : undefined}
                className={`flex min-h-11 items-center gap-1.5 rounded-md px-3 text-sm font-medium transition-colors duration-200 ease-(--ease-out) ${
                  active ? "bg-primary-soft text-primary" : "text-foreground hover:bg-muted"
                }`}
              >
                <Icon size={18} strokeWidth={1.75} aria-hidden />
                {label}
              </Link>
            );
          })}
        </div>
      </nav>
    </header>
  );
}
