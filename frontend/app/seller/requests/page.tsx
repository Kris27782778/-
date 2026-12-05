import ProductRequests from "@/components/system2/products/ProductRequests";
import { BySystem, Notice, RequireRole } from "@/components/system/Guards";

export default function Page() {
  return (
    <BySystem
      system1={<Notice title="System 1 沒有「詢價請求」">這個頁面是 System 2 才有的功能。</Notice>}
      system2={
        <RequireRole role="seller">
          <ProductRequests />
        </RequireRole>
      }
    />
  );
}
