"use client";

import { usePathname } from "next/navigation";
import { useEffect } from "react";

// 頁首要知道目前網址（標示目前頁面、登入頁不顯示「登入」）。
// cacheComponents 下，動態路由（例如確認連結 /q/[token]）預先產生時還不知道網址，
// usePathname 會暫停，所以要放在 Suspense 裡，否則 next build 失敗。
// 只把這個不顯示任何東西的元件放進 Suspense：整個頁首放進去的話，頁首會晚於登入狀態才 hydrate，
// 造成 hydration mismatch。伺服器與瀏覽器都輸出空的，網址在掛載後才交給頁首。
export default function PathnameReader({ onChange }: { onChange: (pathname: string) => void }) {
  const pathname = usePathname();
  useEffect(() => {
    onChange(pathname);
  }, [pathname, onChange]);
  return null;
}
