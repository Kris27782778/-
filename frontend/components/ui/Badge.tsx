"use client";

// pulsoicon-react 用到 React hooks，必須在 client component 裡使用。

import type { ReactNode } from "react";
import { CircleAlert, CircleCheck, CircleX, Clock } from "pulsoicon-react";

import type { BadgeTone } from "@/lib/labels";

const TONE_CLASS: Record<BadgeTone, string> = {
  info: "bg-info-soft text-info",
  success: "bg-success-soft text-success",
  warning: "bg-warning-soft text-warning",
  danger: "bg-danger-soft text-danger",
  neutral: "bg-muted text-muted-foreground",
};

const TONE_ICON = {
  info: Clock,
  success: CircleCheck,
  warning: CircleAlert,
  danger: CircleX,
  neutral: null,
} as const;

// 狀態一定同時有文字，icon 只是輔助，不只靠顏色區分（設計系統〈訂單狀態色〉）。
export default function Badge({
  tone,
  withIcon = false,
  children,
}: {
  tone: BadgeTone;
  withIcon?: boolean;
  children: ReactNode;
}) {
  const Icon = withIcon ? TONE_ICON[tone] : null;
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-sm px-2 py-0.5 text-xs leading-normal font-bold whitespace-nowrap ${TONE_CLASS[tone]}`}
    >
      {Icon && <Icon size={14} strokeWidth={2} aria-hidden />}
      {children}
    </span>
  );
}
