"use client";

import { Cherry } from "pulsoicon-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useId, useState } from "react";
import type { FormEvent } from "react";

import { Loading, Notice } from "@/components/system/Guards";
import { homeFor, useSession } from "@/components/system/SessionProvider";
import { api2 } from "@/lib/system2-api";
import type { DemoAccount } from "@/lib/system2-api";
import { safeNext, withNext } from "@/lib/safe-next";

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
  const [demoAccounts, setDemoAccounts] = useState<DemoAccount[]>([]);
  const [quickUsername, setQuickUsername] = useState("");
  const errorId = useId();
  const quickId = useId();

  // 後端開了 DEMO_QUICK_LOGIN 才拿得到帳號清單；沒開（404）就不顯示快速登入
  useEffect(() => {
    if (system !== "system2") return;
    let cancelled = false;
    api2
      .demoAccounts()
      .then((accounts) => {
        if (cancelled) return;
        setDemoAccounts(accounts);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [system]);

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
    } finally {
      // cacheComponents 會保留離開的頁面狀態，登出回到登入頁時按鈕不能還停在「登入中」
      setSubmitting(false);
    }
  }

  // 選了身分就直接登入，不用再按按鈕
  async function onQuickLogin(username: string) {
    if (!username) return;
    setQuickUsername(username);
    setSubmitting(true);
    setError(null);
    try {
      setUser(await api2.demoLogin(username));
    } catch (err) {
      setError(err instanceof Error ? err.message : "登入失敗");
    } finally {
      // cacheComponents 會保留離開的頁面狀態：登出回來時選單要回到「選擇身分」，
      // 不然選同一個人不會觸發 onChange
      setQuickUsername("");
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
          <Cherry size={32} strokeWidth={1.5} aria-hidden className="text-cherry" />
          <h1 className="font-serif text-2xl font-bold">登入</h1>
          <p className="text-sm text-muted-foreground">顧客與管理者使用同一個登入頁</p>
        </div>

        {demoAccounts.length > 0 && (
          <section aria-label="Demo 快速登入" className="flex flex-col gap-1.5">
            <label htmlFor={quickId} className="text-sm font-medium">
              Demo 快速登入
            </label>
            <select
              id={quickId}
              value={quickUsername}
              onChange={(e) => onQuickLogin(e.target.value)}
              disabled={submitting}
              className={`${INPUT} cursor-pointer disabled:cursor-not-allowed disabled:opacity-60`}
            >
              <option value="" disabled>
                選擇身分，直接登入
              </option>
              {(["seller", "customer"] as const).map((role) => (
                <optgroup key={role} label={role === "seller" ? "管理者" : "顧客"}>
                  {demoAccounts
                    .filter((a) => a.role === role)
                    .map((a) => (
                      <option key={a.username} value={a.username}>
                        {a.role === "seller" ? "管理者" : a.name}（{a.username}）
                      </option>
                    ))}
                </optgroup>
              ))}
            </select>
            <p className="mt-3 flex items-center gap-3 text-xs text-muted-foreground before:h-px before:flex-1 before:bg-border after:h-px after:flex-1 after:bg-border">
              或用帳號密碼登入
            </p>
          </section>
        )}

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

        <p className="text-center text-sm text-muted-foreground">
          還沒有帳號？{" "}
          <Link href={withNext("/register", next)} className="font-medium text-primary underline-offset-4 hover:underline">
            註冊
          </Link>
        </p>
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
