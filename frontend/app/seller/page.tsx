import Link from "next/link";

import OverviewDashboard from "@/components/system2/seller/OverviewDashboard";
import { BySystem, RequireRole } from "@/components/system/Guards";

export default function SellerOverviewPage() {
  return (
    <BySystem
      // System 1 沒有總覽（期中刻意保持簡單），只有訂單管理
      system1={
        <p className="text-sm">
          System 1 沒有後台總覽，請到
          <Link href="/seller/orders" className="mx-1 font-medium text-primary underline">
            訂單管理
          </Link>
          。
        </p>
      }
      system2={
        <RequireRole role="seller">
          <OverviewDashboard />
        </RequireRole>
      }
    />
  );
}
