"use client";

import type { ReactNode } from "react";

import OrderConfirmCard from "@/components/system2/cards/OrderConfirmCard";
import QuoteCard from "@/components/system2/cards/QuoteCard";
import { mockOrderConfirm, mockQuoteEstimate, mockQuoteLocked } from "@/lib/system2-mocks";

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

// 模擬 POST /api/orders/{id}/confirm：等 B 的 API 完成後換成真的呼叫
async function mockConfirmSuccess() {
  await wait(1200);
}

async function mockConfirmFailure() {
  await wait(1200);
  throw new Error("連不到後端，請確認 FastAPI 有啟動。");
}

function Demo({ title, note, children }: { title: string; note: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-3">
      <div>
        <h2 className="font-serif text-lg font-bold">{title}</h2>
        <p className="text-sm text-muted-foreground">{note}</p>
      </div>
      {children}
    </section>
  );
}

export default function CardGallery() {
  return (
    <div className="grid gap-10 md:grid-cols-2">
      <Demo title="報價卡：預估" note="管理者確認前一律是預估；含估算重量時顯示提醒。">
        <QuoteCard card={mockQuoteEstimate} />
      </Demo>
      <Demo title="報價卡：已鎖定" note="管理者鎖定報價後的樣子。">
        <QuoteCard card={mockQuoteLocked} />
      </Demo>
      <Demo title="確認卡：送出成功" note="按「確認下單」後約 1 秒顯示成功（模擬）。">
        <OrderConfirmCard card={mockOrderConfirm} onConfirm={mockConfirmSuccess} />
      </Demo>
      <Demo title="確認卡：送出失敗" note="模擬後端沒回應，錯誤訊息會一直顯示，可以再按一次。">
        <OrderConfirmCard card={mockOrderConfirm} onConfirm={mockConfirmFailure} />
      </Demo>
    </div>
  );
}
