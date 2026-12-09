"use client";

// pulsoicon-react 用到 React hooks，必須在 client component 裡使用。

import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  BookOpen,
  Cherry,
  ClipboardList,
  FileText,
  LayoutDashboard,
  LogOut,
  MessageCircle,
  Package,
  PackageSearch,
  Settings,
  ShieldCheck,
  ShoppingBag,
  Store,
  Truck,
  Wallet,
} from "pulsoicon-react";
import { Suspense, useState } from "react";

import PathnameReader from "@/components/layout/PathnameReader";
import { NotificationBell } from "@/components/system2/notifications/Notifications";
import { useSession } from "@/components/system/SessionProvider";
import type { SystemMode } from "@/components/system/SessionProvider";
import type { Role } from "@/lib/system2-api";

type NavLink = { href: string; label: string; Icon: typeof Cherry };

const SYSTEM1_LINKS: NavLink[] = [
  { href: "/chat", label: "顧客聊天", Icon: MessageCircle },
  { href: "/seller/orders", label: "管理者後台", Icon: ClipboardList },
];

const SYSTEM2_LINKS: Record<Role, NavLink[]> = {
  customer: [
    { href: "/shop", label: "商品", Icon: ShoppingBag },
    { href: "/chat", label: "聊天詢價", Icon: MessageCircle },
    { href: "/orders", label: "我的訂單", Icon: Package },
    { href: "/rules", label: "購物規則", Icon: BookOpen },
  ],
  seller: [
    { href: "/seller", label: "總覽", Icon: LayoutDashboard },
    { href: "/seller/orders", label: "訂單審核", Icon: ClipboardList },
    { href: "/seller/payments", label: "付款", Icon: Wallet },
    { href: "/seller/shipments", label: "物流", Icon: Truck },
    { href: "/seller/quotes", label: "AI 報價", Icon: FileText },
    { href: "/seller/products", label: "商品管理", Icon: Store },
    { href: "/seller/requests", label: "詢價請求", Icon: PackageSearch },
    { href: "/seller/audit-logs", label: "驗證日誌", Icon: ShieldCheck },
    { href: "/seller/settings", label: "設定", Icon: Settings },
  ],
};

const SYSTEM_TAG: Record<SystemMode, { text: string; className: string }> = {
  system1: { text: "System 1 原型：未加入驗證機制", className: "bg-warning-soft text-warning" },
  system2: { text: "System 2：已加入驗證機制", className: "bg-success-soft text-success" },
};

// 只負責顯示品牌、目前系統、登入者與導覽。依角色顯示連結只是方便，權限檢查在後端。
export default function SiteHeader() {
  // 目前網址由 PathnameReader 在 Suspense 裡讀出來（原因見 PathnameReader.tsx）
  const [pathname, setPathname] = useState("");
  const router = useRouter();
  const { system, user, logout } = useSession();
  const [loggingOut, setLoggingOut] = useState(false);

  const links = system === "system1" ? SYSTEM1_LINKS : user ? SYSTEM2_LINKS[user.role] : [];
  // 管理者有 9 個連結：螢幕不夠寬時只顯示圖示（文字仍給螢幕閱讀器與滑鼠提示），一列放得下
  const compact = links.length > 4;
  const tag = system ? SYSTEM_TAG[system] : null;

  async function onLogout() {
    setLoggingOut(true);
    try {
      await logout();
      router.replace("/login");
    } finally {
      setLoggingOut(false);
    }
  }

  return (
    <header className="border-b border-border bg-card">
      <Suspense fallback={null}>
        <PathnameReader onChange={setPathname} />
      </Suspense>
      <nav
        aria-label="主要導覽"
        className={`mx-auto flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-2 ${
          compact ? "max-w-[88rem]" : "max-w-5xl"
        }`}
      >
        {/* 品牌與系統標籤疊成兩行，連結、使用者與登出才排得進同一列 */}
        <div className="flex flex-col items-start gap-0.5">
          <span className="flex items-center gap-2 font-serif text-lg leading-tight font-bold text-cherry">
            <Cherry size={22} strokeWidth={1.75} aria-hidden />
            Cherry Pick.ver AI
          </span>
          {tag && (
            <span className={`rounded-sm px-2 py-0.5 text-xs font-bold ${tag.className}`}>
              {tag.text}
            </span>
          )}
        </div>
        <div className="flex flex-wrap gap-1">
          {links.map(({ href, label, Icon }) => {
            // 「總覽」是 /seller 本身，其他管理頁都在它底下，所以要完全相符才算目前頁面
            const active = href === "/seller" ? pathname === href : pathname.startsWith(href);
            return (
              <Link
                key={href}
                href={href}
                aria-current={active ? "page" : undefined}
                title={compact ? label : undefined}
                className={`flex min-h-11 items-center gap-1.5 rounded-md px-3 text-sm font-medium press ${
                  active ? "bg-primary-soft text-primary" : "text-foreground hover:bg-muted"
                }`}
              >
                <Icon size={18} strokeWidth={1.75} aria-hidden />
                <span className={compact ? "sr-only xl:not-sr-only" : undefined}>{label}</span>
              </Link>
            );
          })}
        </div>

        {system === "system2" && (
          <div className="ml-auto flex items-center gap-2 text-sm">
            {user ? (
              <>
                {user.role === "customer" && <NotificationBell />}
                <span className="whitespace-nowrap text-muted-foreground">
                  {/* 窄螢幕只留身分標籤，名字留給螢幕閱讀器，導覽才排得進一列 */}
                  <span className={compact ? "max-xl:sr-only" : "max-lg:sr-only"}>{user.name}</span>
                  <span className="ml-1.5 rounded-sm bg-muted px-1.5 py-0.5 text-xs">
                    {user.role === "seller" ? "管理者" : "顧客"}
                  </span>
                </span>
                <button
                  type="button"
                  onClick={onLogout}
                  disabled={loggingOut}
                  className="press flex min-h-11 cursor-pointer items-center gap-1.5 rounded-md px-3 font-medium hover:bg-muted disabled:opacity-60"
                >
                  <LogOut size={18} strokeWidth={1.75} aria-hidden />
                  登出
                </button>
              </>
            ) : (
              user === null &&
              pathname !== "/login" &&
              pathname !== "/register" && (
                <Link
                  href="/login"
                  className="press flex min-h-11 items-center rounded-md px-3 font-medium text-primary hover:bg-primary-soft"
                >
                  登入
                </Link>
              )
            )}
          </div>
        )}
      </nav>
    </header>
  );
}
