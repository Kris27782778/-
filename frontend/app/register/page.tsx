import { Suspense } from "react";

import RegisterForm from "@/components/system/RegisterForm";
import { Loading } from "@/components/system/Guards";

export default function RegisterPage() {
  return (
    // RegisterForm 讀網址的 ?next=，需要放在 Suspense 裡
    <Suspense fallback={<Loading />}>
      <RegisterForm />
    </Suspense>
  );
}
