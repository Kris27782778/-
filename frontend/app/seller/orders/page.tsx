import { Suspense } from "react";

import OrderTable from "@/components/seller/OrderTable";
import SellerDashboard from "@/components/system2/seller/SellerDashboard";
import { BySystem, Loading, RequireRole } from "@/components/system/Guards";

export default function SellerOrdersPage() {
  return (
    <BySystem
      system1={
        <div className="flex flex-col gap-4">
          <h1 className="font-serif text-2xl font-bold">訂單管理</h1>
          <OrderTable />
        </div>
      }
      system2={
        <RequireRole role="seller">
          {/* SellerDashboard 讀網址的 ?tab=（總覽的卡片會帶），需要放在 Suspense 裡 */}
          <Suspense fallback={<Loading />}>
            <SellerDashboard />
          </Suspense>
        </RequireRole>
      }
    />
  );
}
