import ProductManager from "@/components/system2/products/ProductManager";
import { BySystem, Notice, RequireRole } from "@/components/system/Guards";

export default function Page() {
  return (
    <BySystem
      system1={<Notice title="System 1 沒有「商品管理」">這個頁面是 System 2 才有的功能。</Notice>}
      system2={
        <RequireRole role="seller">
          <ProductManager />
        </RequireRole>
      }
    />
  );
}
