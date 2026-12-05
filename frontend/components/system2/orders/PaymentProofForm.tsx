"use client";

import { ImageUp, Landmark, LoaderCircle, Upload } from "pulsoicon-react";
import { useId, useState } from "react";

import { formatTwd } from "@/lib/format";
import { client } from "@/lib/system2-client";
import type { PaymentInfo } from "@/lib/system2-domain";

const INPUT =
  "min-h-11 rounded-md border border-border-strong bg-card px-3.5 text-base focus:border-ring focus:shadow-[0_0_0_3px_rgba(79,115,129,0.2)] focus:outline-none";

// 前端先擋明顯的錯誤，讓顧客不用等後端回覆；真正的檢查（格式、大小、金額）在後端
const MAX_MB = 5;

// 上傳訂金匯款證明。匯款帳號只來自後端的付款設定，不是 AI 說的（C10）。
export default function PaymentProofForm({
  orderId,
  depositTwd,
  paymentInfo,
  onUploaded,
}: {
  orderId: number;
  depositTwd: number;
  paymentInfo: PaymentInfo | null;
  onUploaded: () => void;
}) {
  const ids = { file: useId(), amount: useId(), last5: useId() };
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [amount, setAmount] = useState(String(depositTwd));
  const [last5, setLast5] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function pickFile(f: File | null) {
    setError(null);
    if (preview) URL.revokeObjectURL(preview);
    if (f && !/^image\/(png|jpeg)$/.test(f.type)) {
      setFile(null);
      setPreview(null);
      setError("只接受 JPG 或 PNG 圖片。");
      return;
    }
    if (f && f.size > MAX_MB * 1024 * 1024) {
      setFile(null);
      setPreview(null);
      setError(`圖片不能超過 ${MAX_MB} MB。`);
      return;
    }
    setFile(f);
    setPreview(f ? URL.createObjectURL(f) : null);
  }

  const valid = file !== null && /^\d+$/.test(amount) && Number(amount) > 0 && /^\d{5}$/.test(last5);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!file || !valid || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      await client.uploadPaymentProof(orderId, { file, amount_twd: Number(amount), account_last5: last5 });
      onUploaded();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form
      onSubmit={submit}
      className="flex flex-col gap-4 rounded-md border border-primary/20 bg-primary-soft/40 px-4 py-4 text-sm"
    >
      <div className="flex flex-col gap-1">
        <h3 className="font-serif text-base font-bold">付訂金</h3>
        <p>
          請匯訂金 <span className="font-bold text-primary tabular-nums">{formatTwd(depositTwd)}</span>
          ，匯款後上傳截圖。管理者核對後才會開始採購。
        </p>
      </div>

      {paymentInfo && (
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 rounded-md bg-card px-3 py-2.5">
          <dt className="flex items-center gap-1 text-muted-foreground">
            <Landmark size={14} strokeWidth={1.75} aria-hidden />
            銀行
          </dt>
          <dd>{paymentInfo.bank_name}</dd>
          <dt className="text-muted-foreground">戶名</dt>
          <dd>{paymentInfo.account_name}</dd>
          <dt className="text-muted-foreground">帳號</dt>
          <dd className="font-medium tabular-nums select-all">{paymentInfo.account_number}</dd>
        </dl>
      )}

      <div className="flex flex-col gap-1.5">
        <label htmlFor={ids.file} className="font-medium">
          匯款截圖（JPG／PNG，{MAX_MB} MB 以內）
        </label>
        <label
          htmlFor={ids.file}
          className="press flex min-h-24 cursor-pointer flex-col items-center justify-center gap-1.5 rounded-md border border-dashed border-border-strong bg-card px-3 py-3 text-muted-foreground hover:border-secondary hover:bg-secondary-soft/40"
        >
          {preview ? (
            // eslint-disable-next-line @next/next/no-img-element -- 本機預覽的 blob 網址，不需要 next/image 最佳化
            <img src={preview} alt="匯款截圖預覽" className="max-h-48 rounded-sm object-contain" />
          ) : (
            <>
              <ImageUp size={24} strokeWidth={1.5} aria-hidden />
              點這裡選擇圖片
            </>
          )}
        </label>
        <input
          id={ids.file}
          type="file"
          accept="image/png,image/jpeg"
          className="sr-only"
          onChange={(e) => pickFile(e.target.files?.[0] ?? null)}
        />
        {file && <p className="text-xs text-muted-foreground">{file.name}</p>}
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <div className="flex flex-col gap-1.5">
          <label htmlFor={ids.amount} className="font-medium">
            匯款金額（NT$）
          </label>
          <input
            id={ids.amount}
            inputMode="numeric"
            value={amount}
            onChange={(e) => setAmount(e.target.value.trim())}
            className={`${INPUT} tabular-nums`}
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <label htmlFor={ids.last5} className="font-medium">
            轉出帳號末五碼
          </label>
          <input
            id={ids.last5}
            inputMode="numeric"
            maxLength={5}
            value={last5}
            onChange={(e) => setLast5(e.target.value.replace(/\D/g, ""))}
            placeholder="例如 12345"
            className={`${INPUT} tabular-nums`}
          />
        </div>
      </div>

      {error && (
        <p role="alert" className="rounded-md bg-danger-soft px-3 py-2 text-danger">
          {error}
        </p>
      )}

      <button
        type="submit"
        disabled={!valid || submitting}
        className="press flex min-h-11 cursor-pointer items-center justify-center gap-2 self-end rounded-md bg-primary px-5 font-medium text-on-primary hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-50"
      >
        {submitting ? (
          <LoaderCircle animated={false} size={18} strokeWidth={1.75} aria-hidden className="animate-spin motion-reduce:animate-none" />
        ) : (
          <Upload size={18} strokeWidth={1.75} aria-hidden />
        )}
        {submitting ? "上傳中…" : "上傳匯款證明"}
      </button>
    </form>
  );
}
