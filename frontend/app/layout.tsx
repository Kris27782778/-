import type { Metadata } from "next";
import { Noto_Sans_TC, Noto_Serif_TC } from "next/font/google";

import SiteHeader from "@/components/layout/SiteHeader";
import { SessionProvider } from "@/components/system/SessionProvider";
import { iconAnimationGuardScript } from "@/lib/icon-animation-guard";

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
  title: "Cherry Pick.ver AI｜韓國代購智慧管理系統",
  description: "韓國美妝 × 韓國服飾 × 個人代購管理",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="zh-Hant"
      className={`${notoSans.variable} ${notoSerif.variable} h-full antialiased`}
    >
      <head>
        {/* 圖示動畫的無害開發模式錯誤，說明見 lib/icon-animation-guard.ts */}
        <script dangerouslySetInnerHTML={{ __html: iconAnimationGuardScript }} />
      </head>
      <body className="flex h-full flex-col bg-background text-foreground">
        {/* 系統（System 1／2）與登入者由後端決定，整個網站共用 */}
        <SessionProvider>
          <SiteHeader />
          <main className="mx-auto flex min-h-0 w-full max-w-5xl flex-1 flex-col px-4 py-4">
            {children}
          </main>
        </SessionProvider>
      </body>
    </html>
  );
}
