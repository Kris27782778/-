"use client";

import { FlaskConical } from "pulsoicon-react";
import type { ReactNode } from "react";

import { isMocked, type System2Client } from "@/lib/system2-client";

// 頁面標題。uses 列出這頁用到的 API，只要有一支還在用假資料，就顯示提示，
// 避免 Demo 時把假資料當成真的。
export default function PageHeader({
  title,
  description,
  uses,
  actions,
}: {
  title: string;
  description?: ReactNode;
  uses: (keyof System2Client)[];
  actions?: ReactNode;
}) {
  const mocked = isMocked(...uses);
  return (
    <header className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="font-serif text-2xl font-bold">{title}</h1>
        {actions}
      </div>
      {description && <p className="text-sm text-muted-foreground">{description}</p>}
      {mocked && (
        <p className="flex w-fit items-center gap-1.5 rounded-sm bg-secondary-soft px-2 py-1 text-xs font-medium text-secondary-text">
          <FlaskConical size={14} strokeWidth={1.75} aria-hidden />
          開發中：這頁目前顯示假資料，重新整理會回到初始狀態
        </p>
      )}
    </header>
  );
}

export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div
      role="alert"
      className="flex flex-wrap items-center justify-between gap-3 rounded-md bg-danger-soft px-4 py-3 text-sm text-danger"
    >
      <span>{message}</span>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="press min-h-11 cursor-pointer rounded-md border border-danger/40 bg-card px-3 font-medium hover:bg-danger-soft"
        >
          重新讀取
        </button>
      )}
    </div>
  );
}

export function EmptyState({ icon, children }: { icon: ReactNode; children: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-2 rounded-lg border border-dashed border-border-strong px-4 py-12 text-center text-muted-foreground">
      {icon}
      {children}
    </div>
  );
}
