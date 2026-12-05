import MyOrders from "@/components/system2/orders/MyOrders";
import { BySystem, Notice, RequireRole } from "@/components/system/Guards";

export default function MyOrdersPage() {
  return (
    <BySystem
      system1={<Notice title="System 1 沒有「我的訂單」">這個頁面是 System 2 才有的功能。</Notice>}
      system2={
        <RequireRole role="customer">
          <MyOrders />
        </RequireRole>
      }
    />
  );
}
