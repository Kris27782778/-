import { notFound } from "next/navigation";

import SellerPreview from "@/components/system2/dev/SellerPreview";

// 開發用預覽頁：用假資料檢查 System 2 管理者審核後台。正式建置時不開放。
export default function DevSellerPage() {
  if (process.env.NODE_ENV === "production") notFound();

  return (
    <div className="flex flex-col gap-4 pb-10">
      <header className="flex flex-col gap-1">
        <h1 className="font-serif text-2xl font-bold">訂單管理（System 2 預覽）</h1>
        <p className="text-sm text-muted-foreground">
          開發用頁面，資料與按鈕都是模擬的（lib/system2-seller-mocks.ts），重新整理會回到初始狀態。
        </p>
      </header>
      <SellerPreview />
    </div>
  );
}
