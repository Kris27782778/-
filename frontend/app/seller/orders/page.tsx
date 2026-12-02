import OrderTable from "@/components/seller/OrderTable";
import { BySystem, Notice, RequireRole } from "@/components/system/Guards";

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
          {/* 下一步：換成 SellerDashboard，接上 GET /api/orders 等 API */}
          <Notice title="訂單審核後台串接中">
            新版後台（/dev/seller 的設計）接上真的 API 後會顯示在這裡。
          </Notice>
        </RequireRole>
      }
    />
  );
}
