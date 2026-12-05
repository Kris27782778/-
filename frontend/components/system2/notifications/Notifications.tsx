"use client";

import { Bell, BellRing, CheckCheck, ChevronRight } from "pulsoicon-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

import { Loading } from "@/components/system/Guards";
import PageHeader, { EmptyState, ErrorBox } from "@/components/ui/PageHeader";
import { formatDateTime } from "@/lib/format";
import { client } from "@/lib/system2-client";
import type { Notification } from "@/lib/system2-domain";
import { useLoad } from "@/lib/use-load";

// 通知內容由後端用固定範本產生，不經過 AI（工作包 A 的 notification_service）。

const POLL_MS = 30_000;
const CHANGED = "notifications-changed";
const announceChanged = () => window.dispatchEvent(new Event(CHANGED));

// 導覽列上的通知鈴鐺：定時讀取未讀數量
export function NotificationBell() {
  const pathname = usePathname();
  const [unread, setUnread] = useState(0);

  useEffect(() => {
    let cancelled = false;
    const refresh = () =>
      client
        .myNotifications()
        .then((list) => !cancelled && setUnread(list.unread_count))
        .catch(() => {}); // 鈴鐺讀不到不影響其他功能，下次再試
    refresh();
    const timer = setInterval(refresh, POLL_MS);
    window.addEventListener(CHANGED, refresh);
    return () => {
      cancelled = true;
      clearInterval(timer);
      window.removeEventListener(CHANGED, refresh);
    };
  }, [pathname]);

  const active = pathname.startsWith("/notifications");
  const Icon = unread > 0 ? BellRing : Bell;
  return (
    <Link
      href="/notifications"
      aria-current={active ? "page" : undefined}
      aria-label={unread > 0 ? `通知，${unread} 則未讀` : "通知"}
      className={`press relative flex min-h-11 min-w-11 items-center justify-center gap-1.5 rounded-md px-3 text-sm font-medium ${
        active ? "bg-primary-soft text-primary" : "text-foreground hover:bg-muted"
      }`}
    >
      <Icon size={18} strokeWidth={1.75} aria-hidden />
      <span className="hidden sm:inline">通知</span>
      {unread > 0 && (
        <span
          aria-hidden
          className="absolute top-1 right-1 min-w-4.5 rounded-full bg-primary px-1 text-center text-[11px] leading-4.5 font-bold text-on-primary tabular-nums"
        >
          {unread > 99 ? "99+" : unread}
        </span>
      )}
    </Link>
  );
}

const loadNotifications = () => client.myNotifications();

export default function NotificationsPage() {
  const list = useLoad(loadNotifications);
  const [markingAll, setMarkingAll] = useState(false);

  function applyRead(updated: Notification[]) {
    const byId = new Map(updated.map((n) => [n.id, n]));
    list.setData((prev) =>
      prev
        ? {
            unread_count: prev.items.filter((n) => (byId.get(n.id) ?? n).read_at === null).length,
            items: prev.items.map((n) => byId.get(n.id) ?? n),
          }
        : prev,
    );
    announceChanged();
  }

  async function markRead(n: Notification) {
    if (n.read_at) return;
    try {
      applyRead([await client.markNotificationRead(n.id)]);
    } catch {
      // 標示已讀失敗不擋住顧客操作，下次讀取時會再顯示為未讀
    }
  }

  async function markAll() {
    const unread = list.data?.items.filter((n) => n.read_at === null) ?? [];
    setMarkingAll(true);
    try {
      applyRead(await Promise.all(unread.map((n) => client.markNotificationRead(n.id))));
    } finally {
      setMarkingAll(false);
    }
  }

  const unreadCount = list.data?.unread_count ?? 0;

  return (
    <div className="flex flex-col gap-5 pb-10">
      <PageHeader
        title="通知"
        description="訂單狀態、付款與詢價結果有變化時，系統會自動通知您。"
        uses={["myNotifications", "markNotificationRead"]}
        actions={
          unreadCount > 0 && (
            <button
              type="button"
              onClick={markAll}
              disabled={markingAll}
              className="press flex min-h-11 cursor-pointer items-center gap-1.5 rounded-md border border-border-strong bg-card px-3 text-sm font-medium hover:bg-muted disabled:opacity-50"
            >
              <CheckCheck size={18} strokeWidth={1.75} aria-hidden />
              全部標示已讀
            </button>
          )
        }
      />

      {list.error && <ErrorBox message={list.error} onRetry={list.reload} />}
      {list.loading && <Loading />}
      {list.data && list.data.items.length === 0 && (
        <EmptyState icon={<Bell size={28} strokeWidth={1.5} aria-hidden />}>
          <p>目前沒有通知。</p>
        </EmptyState>
      )}

      {list.data && list.data.items.length > 0 && (
        <ul className="flex flex-col overflow-hidden rounded-lg border border-border bg-card shadow-sm">
          {list.data.items.map((n) => {
            const unread = n.read_at === null;
            const href = n.order_id ? "/orders" : n.product_request_id ? "/shop" : null; // 詢價建檔後商品會出現在商品牆
            const body = (
              <>
                <span
                  aria-hidden
                  className={`mt-1.5 size-2 shrink-0 rounded-full ${unread ? "bg-primary" : "bg-transparent"}`}
                />
                <span className="flex min-w-0 flex-1 flex-col gap-1">
                  <span className={unread ? "font-medium" : "text-muted-foreground"}>
                    {unread && <span className="sr-only">未讀：</span>}
                    {n.message}
                  </span>
                  <span className="text-xs text-muted-foreground tabular-nums">
                    {formatDateTime(n.created_at)}
                  </span>
                </span>
                {href && (
                  <ChevronRight size={18} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0 text-muted-foreground" />
                )}
              </>
            );
            const rowClass = `flex w-full gap-3 px-4 py-3.5 text-left text-sm ${
              unread ? "bg-primary-soft/30" : ""
            }`;
            return (
              <li key={n.id} className="border-b border-border last:border-b-0">
                {href ? (
                  <Link href={href} onClick={() => markRead(n)} className={`${rowClass} hover:bg-muted`}>
                    {body}
                  </Link>
                ) : (
                  <button type="button" onClick={() => markRead(n)} className={`${rowClass} cursor-pointer hover:bg-muted`}>
                    {body}
                  </button>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
