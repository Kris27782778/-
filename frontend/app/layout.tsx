import type { Metadata } from "next";
import Link from "next/link";

import "./globals.css";

export const metadata: Metadata = {
  title: "Cherry Pick.ver AI｜韓國代購智慧管理系統（System 1）",
  description: "韓國美妝 × 韓國服飾 × 個人代購管理：System 1 原型",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="zh-Hant" className="h-full antialiased">
      <body className="flex h-full flex-col bg-cream text-ink">
        <header className="border-b border-zinc-200 bg-white">
          <nav className="mx-auto flex max-w-5xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3">
            <span className="font-bold text-cherry">Cherry Pick.ver AI 🍒</span>
            <span className="rounded bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-800">
              System 1 原型：未加入驗證機制
            </span>
            <div className="flex gap-4 text-sm">
              <Link href="/chat" className="hover:text-cherry">
                顧客聊天
              </Link>
              <Link href="/seller/orders" className="hover:text-cherry">
                管理者後台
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
