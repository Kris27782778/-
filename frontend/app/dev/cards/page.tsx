import { notFound } from "next/navigation";

import CardGallery from "@/components/system2/dev/CardGallery";

// 開發用預覽頁：用假資料檢查 System 2 卡片的外觀。正式建置時不開放。
export default function DevCardsPage() {
  if (process.env.NODE_ENV === "production") notFound();

  return (
    <div className="flex flex-col gap-6 pb-10">
      <header className="flex flex-col gap-1">
        <h1 className="font-serif text-2xl font-bold">System 2 卡片預覽</h1>
        <p className="text-sm text-muted-foreground">
          開發用頁面，資料都是假資料（lib/system2-mocks.ts）。台幣金額是示意值，不是正式報價。
        </p>
      </header>
      <CardGallery />
    </div>
  );
}
