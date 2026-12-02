"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { Loading, Notice } from "@/components/system/Guards";
import { homeFor, useSession } from "@/components/system/SessionProvider";

// 首頁：System 1 進聊天頁；System 2 依登入者的角色進對應首頁，沒登入就去登入頁
export default function HomeRedirect() {
  const { system, user, error } = useSession();
  const router = useRouter();

  useEffect(() => {
    if (system === "system1") router.replace("/chat");
    else if (system === "system2" && user !== undefined)
      router.replace(user ? homeFor(user.role) : "/login");
  }, [system, user, router]);

  if (error) return <Notice title="連不到後端">{error}</Notice>;
  return <Loading />;
}
