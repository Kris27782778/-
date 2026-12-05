import AuditLogs from "@/components/system2/audit/AuditLogs";
import { BySystem, Notice, RequireRole } from "@/components/system/Guards";

export default function Page() {
  return (
    <BySystem
      system1={<Notice title="System 1 沒有「驗證日誌」">這個頁面是 System 2 才有的功能。</Notice>}
      system2={
        <RequireRole role="seller">
          <AuditLogs />
        </RequireRole>
      }
    />
  );
}
