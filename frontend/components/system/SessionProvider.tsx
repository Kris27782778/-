"use client";

// 目前執行的是 System 1 還是 System 2、登入的是誰。
//
// 系統由後端決定：讀 /api/health 的 system 欄位（後端的 AGENT_MODE），前端不另外設定，
// 兩邊不會不一致。登入者由 /api/auth/me 取得；角色只用來決定顯示哪些頁面，
// 真正的權限檢查在後端（專案憲法第四條）。

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";

import { api2, isApiError } from "@/lib/system2-api";
import type { Me } from "@/lib/system2-api";

export type SystemMode = "system1" | "system2";

type Session = {
  // null：還在讀取
  system: SystemMode | null;
  // undefined：還在讀取；null：沒登入（System 1 一律是 null）
  user: Me | null | undefined;
  error: string | null;
  // 剛剛自己按了登出：頁面守門員就不加 ?next=，以免下一個登入的人被帶回上一個人的頁面
  signedOut: boolean;
  setUser: (user: Me | null) => void;
  logout: () => Promise<void>;
};

const SessionContext = createContext<Session | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const [system, setSystem] = useState<SystemMode | null>(null);
  const [user, setUser] = useState<Me | null | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);
  const [signedOut, setSignedOut] = useState(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const health = await api2.health();
        if (cancelled) return;
        setSystem(health.system);
        if (health.system === "system1") {
          setUser(null);
          return;
        }
        try {
          const me = await api2.me();
          if (!cancelled) setUser(me);
        } catch (e) {
          if (cancelled) return;
          if (isApiError(e, 401)) setUser(null);
          else throw e;
        }
      } catch (e) {
        if (cancelled) return;
        setError(e instanceof Error ? e.message : "讀取系統狀態失敗");
        setUser(null);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const logout = useCallback(async () => {
    await api2.logout();
    setSignedOut(true);
    setUser(null);
  }, []);

  const login = useCallback((me: Me | null) => {
    setSignedOut(false);
    setUser(me);
  }, []);

  const value = useMemo(
    () => ({ system, user, error, signedOut, setUser: login, logout }),
    [system, user, error, signedOut, login, logout],
  );
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): Session {
  const session = useContext(SessionContext);
  if (!session) throw new Error("useSession 必須在 SessionProvider 裡使用");
  return session;
}

// 登入後依角色決定首頁
// 顧客首頁是商品牆（AI 客服在商品牆右下角，預設收起）
export const homeFor = (role: Me["role"]) => (role === "seller" ? "/seller/orders" : "/shop");
