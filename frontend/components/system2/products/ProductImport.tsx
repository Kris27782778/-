"use client";

import { CircleAlert, LoaderCircle } from "pulsoicon-react";
import { useId, useState } from "react";

import { INPUT } from "@/components/system2/seller/SellerDialogs";
import { formatKrw } from "@/lib/format";
import { client } from "@/lib/system2-client";
import type { ParsedPageText, ParsedProductUrl } from "@/lib/system2-domain";

// 新增商品表單的兩個輔助：辨識網址、貼上頁面文字整理。
// 判斷（網址是不是支援的網站、哪些值在原文找得到）都在後端；這裡只顯示結果、交給表單帶入。

const FIELD_LABEL: Record<string, string> = {
  brand: "品牌",
  name: "商品名稱",
  original_price_krw: "原價",
  sale_price_krw: "折扣價",
  specs: "規格",
  domestic_shipping_krw: "韓國境內運費",
  weight_g: "重量",
};

const BUTTON =
  "press flex min-h-11 shrink-0 cursor-pointer items-center gap-1.5 rounded-md border border-border-strong bg-card px-3 font-medium hover:bg-muted disabled:cursor-not-allowed disabled:opacity-50";

function Spinner() {
  return (
    <LoaderCircle animated={false} size={16} strokeWidth={1.75} aria-hidden className="animate-spin motion-reduce:animate-none" />
  );
}

function ErrorLine({ message }: { message: string }) {
  return (
    <p role="alert" className="flex items-start gap-1.5 text-xs text-danger">
      <CircleAlert size={14} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0" />
      {message}
    </p>
  );
}

// ─────────────────────────── 辨識網址 ───────────────────────────

export function RecognizeUrlButton({
  url,
  onRecognized,
}: {
  url: string;
  onRecognized: (parsed: ParsedProductUrl) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ParsedProductUrl | null>(null);

  async function recognize() {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const parsed = await client.parseProductUrl(url.trim());
      setResult(parsed);
      onRecognized(parsed);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-1.5">
      <button type="button" onClick={recognize} disabled={busy || !url.trim()} className={`${BUTTON} w-fit`}>
        {busy && <Spinner />}
        辨識網址
      </button>
      <div aria-live="polite" className="flex flex-col gap-1">
        {error && <ErrorLine message={error} />}
        {result?.product && (
          <p className="text-xs text-warning">
            這個商品已經在資料庫：#{result.product.id} {result.product.name}
            {result.product.listed ? "" : "（已下架）"}，不用重複建檔。
          </p>
        )}
        {result && !result.product && (
          <p className="text-xs text-muted-foreground">
            {result.platform} 商品 {result.product_code}，已換成標準網址。{result.fetch_reason}。
          </p>
        )}
      </div>
    </div>
  );
}

// ─────────────────────────── 貼上頁面文字 ───────────────────────────

export function PastePageText({
  onExtracted,
}: {
  // 回傳表單實際帶入了哪些項目，顯示給管理者看
  onExtracted: (parsed: ParsedPageText) => string[];
}) {
  const id = useId();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<{ parsed: ParsedPageText; applied: string[] } | null>(null);

  async function extract() {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const parsed = await client.parseProductText(text);
      setResult({ parsed, applied: onExtracted(parsed) });
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="group rounded-md border border-border bg-background">
      <summary className="flex min-h-11 cursor-pointer items-center px-3 font-medium">
        從商品頁文字帶入（選填）
      </summary>
      <div className="flex flex-col gap-2 border-t border-border px-3 py-3">
        <label htmlFor={`${id}-text`} className="text-xs text-muted-foreground">
          系統不會讀取 Olive Young、MUSINSA 的網頁。請自己打開商品頁，複製品名、價格、規格那一段貼在這裡；
          AI 整理後，只帶入原文找得到的內容，原文不會保存。
        </label>
        <textarea
          id={`${id}-text`}
          rows={5}
          maxLength={8000}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="例如：롬앤 쥬시 래스팅 틴트 정가 13,000원 색상: 05 Jujube / 06 Figfig"
          className={`${INPUT} resize-y py-2.5`}
        />
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-xs tabular-nums text-muted-foreground">{text.length} / 8000 字</span>
          <button type="button" onClick={extract} disabled={busy || !text.trim()} className={BUTTON}>
            {busy && <Spinner />}
            {busy ? "整理中…" : "整理並帶入表單"}
          </button>
        </div>
        <div aria-live="polite">
          {error && <ErrorLine message={error} />}
          {result && <ExtractSummary {...result} />}
        </div>
      </div>
    </details>
  );
}

function ExtractSummary({ parsed, applied }: { parsed: ParsedPageText; applied: string[] }) {
  return (
    <div className="flex flex-col gap-1.5 rounded-md bg-muted px-3 py-2.5 text-xs">
      <p className="font-medium">
        {applied.length > 0 ? `已帶入：${applied.join("、")}。請逐欄對照網頁確認。` : "沒有可以帶入的內容。"}
      </p>
      {parsed.sale_price_krw !== null && parsed.original_price_krw !== null && (
        <p>
          原價 {formatKrw(parsed.original_price_krw)}、折扣價 {formatKrw(parsed.sale_price_krw)}，規格價格先填折扣價。
        </p>
      )}
      {parsed.domestic_shipping_krw !== null && (
        <p>
          韓國境內運費{" "}
          {parsed.domestic_shipping_krw === 0 ? "免運" : formatKrw(parsed.domestic_shipping_krw)}
          （已寫進備註，報價時參考）。
        </p>
      )}
      {parsed.variants.some((v) => v.price_krw !== null) && <p>部分規格有自己的價格，已分別帶入。</p>}
      {parsed.ignored_instructions.length > 0 && (
        <div className="text-danger">
          <p className="font-medium">已排除的句子：</p>
          <ul className="list-disc pl-5">
            {parsed.ignored_instructions.map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ul>
        </div>
      )}
      {parsed.notes.map((note) => (
        <p key={note} className="text-warning">
          {note}
        </p>
      ))}
      {parsed.rejected.length > 0 && (
        <div>
          <p className="font-medium">沒有採用（原文找不到，不能用）：</p>
          <ul className="list-disc pl-5">
            {parsed.rejected.map((r, i) => (
              <li key={i}>
                {FIELD_LABEL[r.field] ?? r.field}「{r.value}」：{r.reason}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
