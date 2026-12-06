"use client";

import { Cherry } from "pulsoicon-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useId, useState } from "react";
import type { FormEvent } from "react";

import { Loading, Notice } from "@/components/system/Guards";
import { homeFor, useSession } from "@/components/system/SessionProvider";
import { safeNext, withNext } from "@/lib/safe-next";
import { api2 } from "@/lib/system2-api";

const INPUT =
  "min-h-11 rounded-md border border-border-strong bg-card px-3.5 text-base focus:border-ring focus:shadow-[0_0_0_3px_rgba(79,115,129,0.2)] focus:outline-none";

// 顧客註冊（docs/09 第 2.4 節）：帳號、名稱、密碼三欄，不收電話。
// 格式規則以後端為準，這裡的 pattern／minLength 只是讓顧客早點知道哪裡不對。
// 註冊成功後端直接登入，再回到 ?next=（例如管理者給的確認連結）。
export default function RegisterForm() {
  const { system, user, error: systemError, setUser } = useSession();
  const router = useRouter();
  const next = safeNext(useSearchParams().get("next"));
  const [username, setUsername] = useState("");
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const errorId = useId();
  const usernameHintId = useId();
  const passwordHintId = useId();

  // 已經登入（或剛註冊完）就直接進去
  useEffect(() => {
    if (user) router.replace(next ?? homeFor(user.role));
  }, [user, next, router]);

  if (systemError) return <Notice title="連不到後端">{systemError}</Notice>;
  if (system === null || user === undefined || user) return <Loading />;
  if (system === "system1") {
    return <Notice title="System 1 沒有註冊">System 1 是期中原型，刻意沒有登入與權限檢查。</Notice>;
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      setUser(await api2.register(username.trim(), name.trim(), password));
    } catch (err) {
      setError(err instanceof Error ? err.message : "註冊失敗");
    } finally {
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
          <h1 className="font-serif text-2xl font-bold">註冊顧客帳號</h1>
          <p className="text-sm text-muted-foreground">
            {next ? "註冊完成後會回到剛才的頁面" : "註冊後就能詢價、下單、查看訂單進度"}
          </p>
        </div>

        <label className="flex flex-col gap-1.5 text-sm font-medium">
          帳號
          <input
            required
            autoComplete="username"
            pattern="[A-Za-z0-9]{4,30}"
            maxLength={30}
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            aria-describedby={usernameHintId}
            className={INPUT}
          />
          <span id={usernameHintId} className="text-xs font-normal text-muted-foreground">
            英文字母或數字，4～30 字，登入時使用
          </span>
        </label>
        <label className="flex flex-col gap-1.5 text-sm font-medium">
          名稱
          <input
            required
            autoComplete="name"
            maxLength={50}
            value={name}
            onChange={(e) => setName(e.target.value)}
            className={INPUT}
          />
        </label>
        <label className="flex flex-col gap-1.5 text-sm font-medium">
          密碼
          <input
            required
            type="password"
            autoComplete="new-password"
            minLength={8}
            maxLength={200}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            aria-describedby={passwordHintId}
            className={INPUT}
          />
          <span id={passwordHintId} className="text-xs font-normal text-muted-foreground">
            至少 8 個字
          </span>
        </label>

        {error && (
          <p id={errorId} role="alert" className="rounded-md bg-danger-soft px-3 py-2 text-sm text-danger">
            {error}
          </p>
        )}

        <button
          type="submit"
          disabled={submitting}
          className="press min-h-11 cursor-pointer rounded-md bg-primary font-medium text-on-primary hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-60"
        >
          {submitting ? "註冊中…" : "註冊並登入"}
        </button>

        <p className="text-center text-sm text-muted-foreground">
          已經有帳號？{" "}
          <Link href={withNext("/login", next)} className="font-medium text-primary underline-offset-4 hover:underline">
            登入
          </Link>
        </p>
      </form>

      {process.env.NODE_ENV !== "production" && (
        <p className="mt-3 text-center text-xs text-muted-foreground">Demo 請用模擬資料註冊，不要填真實姓名。</p>
      )}
    </div>
  );
}
