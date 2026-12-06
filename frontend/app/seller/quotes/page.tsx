import QuoteWorkspace from "@/components/system2/quotes/QuoteWorkspace";
import { BySystem, Notice, RequireRole } from "@/components/system/Guards";

export default function Page() {
  return (
    <BySystem
      system1={<Notice title="System 1 沒有「AI 報價」">這個頁面是 System 2 才有的功能。</Notice>}
      system2={
        <RequireRole role="seller">
          <QuoteWorkspace />
        </RequireRole>
      }
    />
  );
}
