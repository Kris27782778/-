import type { Metadata } from "next";
import Link from "next/link";

import "./globals.css";

export const metadata: Metadata = {
  title: "韓國代購小幫手（System 1）",
  description: "韓國代購智慧購物與營運代理系統 System 1 原型",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="zh-Hant" className="h-full antialiased">
      <body className="flex h-full flex-col bg-zinc-50 text-zinc-900">
        <header className="border-b border-zinc-200 bg-white">
          <nav className="mx-auto flex max-w-5xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3">
            <span className="font-bold">韓國代購小幫手</span>
            <span className="rounded bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-800">
              System 1 原型：未加入驗證機制
            </span>
            <div className="flex gap-4 text-sm">
              <Link href="/chat" className="hover:text-indigo-600">
                消費者聊天
              </Link>
              <Link href="/seller/orders" className="hover:text-indigo-600">
                開團者後台
              </Link>
            </div>
          </nav>
        </header>
        <main className="mx-auto flex min-h-0 w-full max-w-5xl flex-1 flex-col px-4 py-4">
          {children}
        </main>
      </body>
    </html>
  );
}
