import Storefront from "@/components/system2/shop/Storefront";
import { BySystem, Notice, RequireRole } from "@/components/system/Guards";

export default function ShopPage() {
  return (
    <BySystem
      system1={<Notice title="System 1 沒有商品牆">System 1 只能透過聊天詢價。</Notice>}
      system2={
        <RequireRole role="customer">
          <Storefront />
        </RequireRole>
      }
    />
  );
}
