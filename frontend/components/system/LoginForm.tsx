"use client";

import { Cherry } from "pulsoicon-react";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useId, useState } from "react";
import type { FormEvent } from "react";

import { Loading, Notice } from "@/components/system/Guards";
import { homeFor, useSession } from "@/components/system/SessionProvider";
import { api2 } from "@/lib/system2-api";

// 登入後要回去的頁面。只接受站內路徑，避免 ?next=https://壞網站 被拿來騙人跳轉。
function safeNext(next: string | null): string | null {
  return next && next.startsWith("/") && !next.startsWith("//") ? next : null;
}

const INPUT =
  "min-h-11 rounded-md border border-border-strong bg-card px-3.5 text-base focus:border-ring focus:shadow-[0_0_0_3px_rgba(79,115,129,0.2)] focus:outline-none";

export default function LoginForm() {
  const { system, user, error: systemError, setUser } = useSession();
  const router = useRouter();
  const next = safeNext(useSearchParams().get("next"));
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const errorId = useId();

  // 已經登入就直接進去
  useEffect(() => {
    if (user) router.replace(next ?? homeFor(user.role));
  }, [user, next, router]);

  if (systemError) return <Notice title="連不到後端">{systemError}</Notice>;
  if (system === null || user === undefined || user) return <Loading />;
  if (system === "system1") {
    return (
      <Notice title="System 1 不需要登入">System 1 是期中原型，刻意沒有登入與權限檢查。</Notice>
    );
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      setUser(await api2.login(username.trim(), password));
    } catch (err) {
      setError(err instanceof Error ? err.message : "登入失敗");
      setSubmitting(false);
    }
  }

  return (
    <div className="mx-auto mt-6 w-full max-w-sm sm:mt-12">
      <form
        onSubmit={onSubmit}
        className="animate-enter flex flex-col gap-4 rounded-lg border border-border bg-card p-6 shadow-sm"
        aria-describedby={error ? errorId : undefined}
      >
        <div className="flex flex-col items-center gap-1 text-center">
          <Cherry size={32} strokeWidth={1.5} aria-hidden className="text-primary" />
          <h1 className="font-serif text-2xl font-bold">登入</h1>
          <p className="text-sm text-muted-foreground">顧客與管理者使用同一個登入頁</p>
        </div>

        <label className="flex flex-col gap-1.5 text-sm font-medium">
          帳號
          <input
            required
            autoComplete="username"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            className={INPUT}
          />
        </label>
        <label className="flex flex-col gap-1.5 text-sm font-medium">
          密碼
          <input
            required
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className={INPUT}
          />
        </label>

        {error && (
          <p
            id={errorId}
            role="alert"
            className="rounded-md bg-danger-soft px-3 py-2 text-sm text-danger"
          >
            {error}
          </p>
        )}

        <button
          type="submit"
          disabled={submitting}
          className="press min-h-11 cursor-pointer rounded-md bg-primary font-medium text-on-primary hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-60"
        >
          {submitting ? "登入中…" : "登入"}
        </button>
      </form>

      {process.env.NODE_ENV !== "production" && (
        <p className="mt-3 text-center text-xs text-muted-foreground">
          開發用模擬帳號：管理者 <code>admin</code>、顧客 <code>customer1</code>～
          <code>customer3</code>（密碼見 <code>backend/app/seed_system2.py</code>）
        </p>
      )}
    </div>
  );
}
