import { Suspense } from "react";

import QuoteLinkPage from "@/components/system2/orders/QuoteLinkPage";
import { BySystem, Loading, Notice } from "@/components/system/Guards";

// 管理者貼到 LINE 的顧客確認連結（docs/09 第 2 節）

export default function Page() {
  return (
    <BySystem
      system1={<Notice title="System 1 沒有確認連結">這個頁面是 System 2 才有的功能。</Notice>}
      system2={
        // 連結的 token 要到請求時才知道（useParams），需要放在 Suspense 裡
        <Suspense fallback={<Loading />}>
          <QuoteLinkPage />
        </Suspense>
      }
    />
  );
}
