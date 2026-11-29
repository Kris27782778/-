import type { Metadata } from "next";
import { Noto_Sans_TC, Noto_Serif_TC } from "next/font/google";

import SiteHeader from "@/components/layout/SiteHeader";

import "./globals.css";

// 中文字檔很大：只預載拉丁字母，中文字由瀏覽器依需要分段下載。
const notoSans = Noto_Sans_TC({
  subsets: ["latin"],
  variable: "--font-noto-sans-tc",
  display: "swap",
});

const notoSerif = Noto_Serif_TC({
  subsets: ["latin"],
  weight: ["600", "700"],
  variable: "--font-noto-serif-tc",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Cherry Pick.ver AI｜韓國代購智慧管理系統（System 1）",
  description: "韓國美妝 × 韓國服飾 × 個人代購管理：System 1 原型",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="zh-Hant"
      className={`${notoSans.variable} ${notoSerif.variable} h-full antialiased`}
    >
      <body className="flex h-full flex-col bg-background text-foreground">
        <SiteHeader />
        <main className="mx-auto flex min-h-0 w-full max-w-5xl flex-1 flex-col px-4 py-4">
          {children}
        </main>
      </body>
    </html>
  );
}
