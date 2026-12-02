import { Suspense } from "react";

import LoginForm from "@/components/system/LoginForm";
import { Loading } from "@/components/system/Guards";

export default function LoginPage() {
  return (
    // LoginForm 讀網址的 ?next=，需要放在 Suspense 裡
    <Suspense fallback={<Loading />}>
      <LoginForm />
    </Suspense>
  );
}
