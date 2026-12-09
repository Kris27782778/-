"use client";

// 依目前的系統與角色決定顯示哪個畫面。這裡只是顯示層：
// 就算有人繞過這些判斷，後端 API 一樣會回 401／403（專案憲法第四條）。

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";
import type { ReactNode } from "react";

import { homeFor, useSession } from "@/components/system/SessionProvider";
import type { SystemMode } from "@/components/system/SessionProvider";
import type { Role } from "@/lib/system2-api";

export function Loading({ label = "讀取中…" }: { label?: string }) {
  return (
    <p role="status" className="py-12 text-center text-muted-foreground">
      {label}
    </p>
  );
}

export function Notice({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="mx-auto mt-8 flex max-w-md flex-col gap-2 rounded-lg border border-border bg-card p-6 text-center shadow-sm">
      <h1 className="font-serif text-xl font-bold">{title}</h1>
      {children && <div className="text-sm text-muted-foreground">{children}</div>}
    </div>
  );
}

// 同一個網址在 System 1 與 System 2 顯示不同畫面
export function BySystem({ system1, system2 }: Record<SystemMode, ReactNode>) {
  const { system, error } = useSession();
  if (error) return <Notice title="連不到後端">{error}</Notice>;
  if (system === null) return <Loading />;
  return system === "system1" ? system1 : system2;
}

// System 2：只要登入就顯示（顧客與管理者都能看的頁面，內容由後端依角色過濾）
export function RequireLogin({ children }: { children: ReactNode }) {
  const { user, signedOut } = useSession();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    if (user !== null) return;
    router.replace(signedOut ? "/login" : `/login?next=${encodeURIComponent(pathname)}`);
  }, [user, signedOut, router, pathname]);

  return user ? children : <Loading />;
}

// System 2：要登入、角色要對才顯示
export function RequireRole({ role, children }: { role: Role; children: ReactNode }) {
  const { user, signedOut } = useSession();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    if (user !== null) return;
    router.replace(signedOut ? "/login" : `/login?next=${encodeURIComponent(pathname)}`);
  }, [user, signedOut, router, pathname]);

  if (!user) return <Loading />;
  if (user.role !== role) {
    return (
      <Notice title="沒有權限">
        這個頁面只有{role === "seller" ? "管理者" : "顧客"}可以使用。
        <Link href={homeFor(user.role)} className="mt-3 block font-medium text-primary underline">
          回到我的首頁
        </Link>
      </Notice>
    );
  }
  return children;
}
