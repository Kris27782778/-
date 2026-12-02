import { BySystem, Notice, RequireRole } from "@/components/system/Guards";

export default function MyOrdersPage() {
  return (
    <BySystem
      system1={<Notice title="System 1 沒有「我的訂單」">這個頁面是 System 2 才有的功能。</Notice>}
      system2={
        <RequireRole role="customer">
          {/* 下一步：接上 GET /api/orders/me、通知、上傳匯款證明 */}
          <Notice title="我的訂單串接中">
            訂單進度、重新確認與上傳匯款證明接上 API 後會顯示在這裡。
          </Notice>
        </RequireRole>
      }
    />
  );
}
