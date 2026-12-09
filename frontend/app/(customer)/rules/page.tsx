import RulesPage from "@/components/system2/rules/RulesPage";
import { BySystem, Notice, RequireLogin } from "@/components/system/Guards";

export default function Page() {
  return (
    <BySystem
      system1={<Notice title="System 1 沒有購物規則頁">這個頁面是 System 2 才有的功能。</Notice>}
      system2={
        <RequireLogin>
          <RulesPage />
        </RequireLogin>
      }
    />
  );
}
