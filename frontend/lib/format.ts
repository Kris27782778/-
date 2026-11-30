// 只負責把後端給的數字和時間轉成顯示用的文字，不做任何計算（專案憲法第四條）。

const numberFormat = new Intl.NumberFormat("zh-TW");

export const formatTwd = (amount: number) => `NT$ ${numberFormat.format(amount)}`;

export const formatKrw = (amount: number) => `₩ ${numberFormat.format(amount)}`;

// 固定用台北時區並自己組字串：伺服器（Node）和瀏覽器的 toLocaleString 細節可能不同，
// 直接用會造成 React hydration 不一致。
const dateTimeParts = new Intl.DateTimeFormat("en-US", {
  timeZone: "Asia/Taipei",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

export function formatDateTime(iso: string) {
  const parts = Object.fromEntries(
    dateTimeParts.formatToParts(new Date(iso)).map((p) => [p.type, p.value]),
  );
  return `${parts.year}/${parts.month}/${parts.day} ${parts.hour}:${parts.minute}`;
}
