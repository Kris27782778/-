// 登入或註冊後要回去的頁面。只接受站內路徑，避免 ?next=https://壞網站 被拿來騙人跳轉
// （docs/09 第 2.3 節）。`//壞網站` 在瀏覽器裡也是站外網址，`/\壞網站` 有些瀏覽器會當成 `//`。
export function safeNext(next: string | null): string | null {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.startsWith("/\\")) return null;
  return next;
}

// 帶著 next 前往另一個頁面（登入 ↔ 註冊）
export const withNext = (path: string, next: string | null) =>
  next ? `${path}?next=${encodeURIComponent(next)}` : path;
