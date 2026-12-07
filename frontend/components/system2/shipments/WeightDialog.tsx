"use client";

import { useEffect, useId, useState } from "react";

import { INPUT } from "@/components/system2/seller/SellerDialogs";
import { formatGrams } from "@/components/system2/shipments/OrderWeights";
import ConfirmDialog from "@/components/ui/ConfirmDialog";
import { formatTwd } from "@/lib/format";
import { client } from "@/lib/system2-client";
import type {
  SellerOrder,
  SellerOrderLine,
  SurchargePreview,
} from "@/lib/system2-domain";

type Props = {
  target: { order: SellerOrder; item: SellerOrderLine } | null;
  onClose: () => void;
  onDone: (order: SellerOrder) => void;
};

export default function WeightDialog(props: Props) {
  return (
    <WeightDialogContent
      key={props.target ? props.target.item.id : "closed"}
      {...props}
    />
  );
}

// 記錄（或修改）實際重量。有補款條件時，停止輸入 400ms 後向後端試算補款，前端不計算。
// 記錄後產生的補款只是「建議」，要到付款頁由管理者按「確認補款」或「不收」。
function WeightDialogContent({ target, onClose, onDone }: Props) {
  const inputId = useId();
  const [value, setValue] = useState(
    target?.item.actual_weight_g?.toString() ?? "",
  );
  const [updateVariant, setUpdateVariant] = useState(false);
  const [preview, setPreview] = useState<{
    for: number;
    data: SurchargePreview;
  } | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);

  const weight = /^\d+$/.test(value) ? Number(value) : null;
  const valid = weight !== null && weight > 0 && weight <= 100_000;
  const terms = target?.item.surcharge_terms ?? null;

  useEffect(() => {
    if (!target || !terms || !valid) return;
    let cancelled = false;
    const timer = setTimeout(() => {
      client
        .surchargePreview(target.order.id, target.item.id, weight!)
        .then((data) => {
          if (cancelled) return;
          setPreview({ for: weight!, data });
          setPreviewError(null);
        })
        .catch((e: Error) => !cancelled && setPreviewError(e.message));
    }, 400);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [target, terms, valid, weight]);

  const current = preview && preview.for === weight ? preview.data : null;
  const item = target?.item;

  return (
    <ConfirmDialog
      open={target !== null}
      title={item?.actual_weight_g !== null ? "修改實際重量" : "記錄實際重量"}
      confirmLabel="儲存"
      confirmDisabled={!valid}
      onClose={onClose}
      onConfirm={async () => {
        if (!target || !valid) return;
        onDone(
          await client.recordActualWeight(target.order.id, target.item.id, {
            actual_weight_g: weight!,
            update_variant: updateVariant,
          }),
        );
      }}
    >
      {target && item && (
        <>
          <p className="rounded-md bg-background px-3 py-2">
            <span className="text-muted-foreground tabular-nums">
              #{target.order.id}
            </span>{" "}
            <span className="font-medium">
              {item.name} × {item.qty}
            </span>
          </p>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5">
            <dt className="text-muted-foreground">報價時的重量</dt>
            <dd className="text-right tabular-nums">
              {item.estimated_weight_g !== null
                ? formatGrams(item.estimated_weight_g)
                : "—"}
            </dd>
            {terms && (
              <>
                <dt className="text-muted-foreground">補款門檻（整個品項）</dt>
                <dd className="text-right tabular-nums">
                  {formatGrams(terms.threshold_g)}
                </dd>
              </>
            )}
          </dl>
          <label htmlFor={inputId} className="font-medium">
            實際重量（公克，整個品項含包裝）
          </label>
          <input
            id={inputId}
            inputMode="numeric"
            autoComplete="off"
            value={value}
            onChange={(e) => setValue(e.target.value.trim())}
            placeholder="例如 1850"
            aria-invalid={value !== "" && !valid}
            className={`${INPUT} tabular-nums`}
          />
          {value !== "" && !valid && (
            <p className="text-danger">請填 1～100,000 的整數（公克）。</p>
          )}

          {terms && valid && (
            <div
              aria-live="polite"
              className="rounded-md bg-warning-soft px-3 py-2 text-warning"
            >
              {previewError ? (
                <span className="text-danger">{previewError}</span>
              ) : !current ? (
                <span>試算補款中…</span>
              ) : current.amount_twd === 0 ? (
                <span>沒有超過門檻，不會產生補款。</span>
              ) : (
                <span>
                  超出{" "}
                  <span className="font-bold tabular-nums">
                    {formatGrams(current.excess_g)}
                  </span>
                  ，建議補款{" "}
                  <span className="font-bold tabular-nums">
                    {formatTwd(current.amount_twd)}
                  </span>
                  。儲存後到付款頁確認或不收，確認後才會通知顧客。
                </span>
              )}
            </div>
          )}
          {!terms && (
            <p className="text-muted-foreground">
              這件是固定報價，沒有補款條件，記錄重量不影響金額。
            </p>
          )}

          <label className="flex min-h-11 cursor-pointer items-center gap-2">
            <input
              type="checkbox"
              checked={updateVariant}
              onChange={(e) => setUpdateVariant(e.target.checked)}
              className="size-5 cursor-pointer accent-primary"
            />
            同時更新商品規格的重量（每件＝總重 ÷ 數量，之後的報價用新重量）
          </label>
          <p className="text-muted-foreground">
            已鎖價的訂單金額不會因為實際重量改變。
          </p>
        </>
      )}
    </ConfirmDialog>
  );
}
