import OrderTable from "@/components/seller/OrderTable";
import SellerDashboard from "@/components/system2/seller/SellerDashboard";
import { BySystem, RequireRole } from "@/components/system/Guards";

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
          <SellerDashboard />
        </RequireRole>
      }
    />
  );
}
