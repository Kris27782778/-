"use client";

import { ImageOff } from "pulsoicon-react";
import { useState } from "react";

import { imageUrl } from "@/lib/system2-client";

// 商品圖片：官網圖片網址或管理者上傳的圖片。沒有圖片或載入失敗（例如擺攤現場沒網路）時顯示佔位圖。
// 官網圖片不下載進 repo，只用網址顯示；不送 Referer，避免官網 CDN 擋掉外部網站。
export default function ProductImage({
  src,
  alt,
  brand,
  className = "",
}: {
  src: string | null;
  alt: string;
  brand: string;
  className?: string;
}) {
  const url = imageUrl(src);
  const [failedUrl, setFailedUrl] = useState<string | null>(null);

  if (!url || failedUrl === url) {
    return (
      <div
        role="img"
        aria-label={`${alt}（沒有圖片）`}
        className={`flex flex-col items-center justify-center gap-1.5 bg-cream text-ink ${className}`}
      >
        <ImageOff size={22} strokeWidth={1.5} aria-hidden className="opacity-50" />
        <span className="px-2 text-center font-serif text-sm font-bold">{brand}</span>
      </div>
    );
  }
  return (
    // eslint-disable-next-line @next/next/no-img-element -- 官網圖片網域不固定、上傳圖片要帶登入 cookie，不走 next/image
    <img
      src={url}
      alt={alt}
      loading="lazy"
      referrerPolicy="no-referrer"
      onError={() => setFailedUrl(url)}
      className={`bg-cream object-cover ${className}`}
    />
  );
}
