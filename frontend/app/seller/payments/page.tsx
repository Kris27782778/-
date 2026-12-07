import { Suspense } from "react";

import PaymentsBoard from "@/components/system2/payments/PaymentsBoard";
import {
  BySystem,
  Loading,
  Notice,
  RequireRole,
} from "@/components/system/Guards";

export default function Page() {
  return (
    <BySystem
      system1={
        <Notice title="System 1 沒有「付款」">
          這個頁面是 System 2 才有的功能。
        </Notice>
      }
      system2={
        <RequireRole role="seller">
          {/* PaymentsBoard 讀網址的 ?tab=，需要放在 Suspense 裡 */}
          <Suspense fallback={<Loading />}>
            <PaymentsBoard />
          </Suspense>
        </RequireRole>
      }
    />
  );
}
