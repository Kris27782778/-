// System 2 卡片的假資料，只給開發預覽頁（/dev/cards）使用，等後端 API 完成後就不再需要。
// 商品名稱、規格、韓幣價格、重量取自 System 1 種子資料（backend/app/seed.py）；
// 台幣金額是示意值，只遵守後端 PaymentBreakdown 的檢查規則（訂金＋尾款＝售價、尾款＋運費＝取貨付款），
// 不是正式報價。

import type { CardLine, OrderConfirmCard, QuoteCard } from "@/lib/system2-types";

const MUCENT_VEST: CardLine = {
  variant_id: 1,
  product_name: "Dyon 金屬愛心 Logo 無袖背心",
  brand: "MUCENT",
  spec: "Black / FREE",
  qty: 1,
  unit_price_krw: 29900,
  weight_g: 220,
  weight_type: "estimated",
};

const ROMAND_TINT: CardLine = {
  variant_id: 7,
  product_name: "果汁持久唇釉 三麗鷗聯名",
  brand: "rom&nd",
  spec: "[酷洛米組] 03 Bare Grape",
  qty: 2,
  unit_price_krw: 9900,
  weight_g: 40,
  weight_type: "official",
};

// 架構文件（docs/03-technical-architecture.md）的範例
export const mockQuoteEstimate: QuoteCard = {
  type: "quote",
  quote_id: 12,
  status: "estimate",
  items: [MUCENT_VEST],
  payment: {
    price_twd: 1280,
    deposit_twd: 640,
    balance_twd: 640,
    tw_shipping_twd: 38,
    cod_twd: 678,
  },
  divisor_confirmed_at: "2026-10-24T10:00:00+08:00",
  weight_is_estimated: true,
};

export const mockQuoteLocked: QuoteCard = {
  type: "quote",
  quote_id: 15,
  status: "locked",
  items: [ROMAND_TINT],
  payment: {
    price_twd: 620,
    deposit_twd: 310,
    balance_twd: 310,
    tw_shipping_twd: 38,
    cod_twd: 348,
  },
  divisor_confirmed_at: "2026-11-29T10:00:00+08:00",
  weight_is_estimated: false,
};

export const mockOrderConfirm: OrderConfirmCard = {
  type: "order_confirm",
  draft_order_id: 21,
  quote_id: 16,
  quote_status: "estimate",
  items: [MUCENT_VEST, ROMAND_TINT],
  payment: {
    price_twd: 1900,
    deposit_twd: 950,
    balance_twd: 950,
    tw_shipping_twd: 38,
    cod_twd: 988,
  },
};
