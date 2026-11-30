// 管理者後台的假資料與「模擬後端」，只給開發預覽頁（/dev/seller）使用。
//
// 注意：這裡的狀態轉換與毛利試算只是為了讓預覽頁能點，用來代替還沒完成的 API。
// 正式的流程規則在後端（工作包 A 的 order_service、pricing_service），前端不能照抄這裡的邏輯。
// 商品與韓幣價格取自 System 1 種子資料；台幣金額、成本、毛利都是示意值。

import type { CardLine, OrderStatus, PaymentBreakdown, SellerQuoteCard } from "@/lib/system2-types";
import type {
  DivisorStatus,
  PricePreview,
  SellerAction,
  SellerOrderRow,
} from "@/lib/system2-seller-types";

const VEST: CardLine = {
  variant_id: 1,
  product_name: "Dyon 金屬愛心 Logo 無袖背心",
  brand: "MUCENT",
  spec: "Black / FREE",
  qty: 1,
  unit_price_krw: 29900,
  weight_g: 220,
  weight_type: "estimated",
};

const TINT: CardLine = {
  variant_id: 7,
  product_name: "果汁持久唇釉 三麗鷗聯名",
  brand: "rom&nd",
  spec: "[酷洛米組] 03 Bare Grape",
  qty: 2,
  unit_price_krw: 9900,
  weight_g: 40,
  weight_type: "official",
};

const HAIR: CardLine = {
  variant_id: 13,
  product_name: "卡詩免沖洗護髮系列",
  brand: "Kérastase",
  spec: "[單品] Nutritive Nectar 熱活髮乳 150ml",
  qty: 1,
  unit_price_krw: 49500,
  weight_g: 250,
  weight_type: "estimated",
};

const JACKET: CardLine = {
  variant_id: 5,
  product_name: "Marcel 短版麂皮外套 男女共用",
  brand: "MUCENT",
  spec: "Black / FREE",
  qty: 1,
  unit_price_krw: 129000,
  weight_g: 600,
  weight_type: "estimated",
};

function payment(price: number): PaymentBreakdown {
  const deposit = Math.round(price / 2);
  const balance = price - deposit;
  return {
    price_twd: price,
    deposit_twd: deposit,
    balance_twd: balance,
    tw_shipping_twd: 38,
    cod_twd: balance + 38,
  };
}

function quote(
  id: number,
  items: CardLine[],
  price: number,
  cost: number,
  status: SellerQuoteCard["status"] = "estimate",
): SellerQuoteCard {
  return {
    type: "seller_quote",
    quote_id: id,
    status,
    items,
    payment: payment(price),
    divisor: "38.7",
    divisor_confirmed_at: "2026-11-29T10:00:00+08:00",
    cost_twd: cost,
    target_margin: "0.15",
    actual_margin: (1 - cost / price).toFixed(4),
  };
}

const ADVANCE_NEXT: Partial<Record<OrderStatus, OrderStatus>> = {
  ordered: "kr_received",
  kr_received: "awaiting_consolidation",
  awaiting_consolidation: "shipped_tw",
  shipped_tw: "arrived",
};

export const mockSellerOrders: SellerOrderRow[] = [
  {
    id: 31,
    customer_name: "林美美",
    status: "pending_review",
    payment_status: "unpaid",
    next_action: "review",
    available_actions: [{ kind: "accept" }, { kind: "reject" }],
    quote: quote(41, [VEST], 1280, 1088),
    waiting_days: 0,
    overdue: false,
    reject_reason: null,
  },
  {
    id: 30,
    customer_name: "王小安",
    status: "pending_review",
    payment_status: "unpaid",
    next_action: "review",
    available_actions: [{ kind: "accept" }, { kind: "reject" }],
    quote: quote(40, [JACKET], 4050, 3440),
    waiting_days: 2,
    overdue: true,
    reject_reason: null,
  },
  {
    id: 27,
    customer_name: "陳大明",
    status: "accepted",
    payment_status: "unpaid",
    next_action: "await_deposit",
    available_actions: [{ kind: "register_deposit", amount_twd: 310 }],
    quote: quote(37, [TINT], 620, 527, "locked"),
    waiting_days: 4,
    overdue: true,
    reject_reason: null,
  },
  {
    id: 26,
    customer_name: "林美美",
    status: "accepted",
    payment_status: "deposit_paid",
    next_action: "to_purchase",
    available_actions: [{ kind: "advance", to: "ordered" }],
    quote: quote(36, [VEST, TINT], 1900, 1615, "locked"),
    waiting_days: 1,
    overdue: false,
    reject_reason: null,
  },
  {
    id: 22,
    customer_name: "王小安",
    status: "kr_received",
    payment_status: "deposit_paid",
    next_action: "in_transit",
    available_actions: [{ kind: "advance", to: "awaiting_consolidation" }],
    quote: quote(32, [HAIR], 1560, 1326, "locked"),
    waiting_days: 1,
    overdue: false,
    reject_reason: null,
  },
  {
    id: 21,
    customer_name: "陳大明",
    status: "kr_received",
    payment_status: "deposit_paid",
    next_action: "in_transit",
    available_actions: [{ kind: "advance", to: "awaiting_consolidation" }],
    quote: quote(31, [VEST], 1280, 1088, "locked"),
    waiting_days: 1,
    overdue: false,
    reject_reason: null,
  },
  {
    id: 19,
    customer_name: "林美美",
    status: "awaiting_consolidation",
    payment_status: "deposit_paid",
    next_action: "in_transit",
    available_actions: [{ kind: "advance", to: "shipped_tw" }],
    quote: quote(29, [TINT], 620, 527, "locked"),
    waiting_days: 3,
    overdue: false,
    reject_reason: null,
  },
  {
    id: 15,
    customer_name: "陳大明",
    status: "arrived",
    payment_status: "deposit_paid",
    next_action: "await_balance",
    available_actions: [{ kind: "register_balance", amount_twd: 678 }],
    quote: quote(25, [VEST], 1280, 1088, "locked"),
    waiting_days: 2,
    overdue: false,
    reject_reason: null,
  },
  {
    id: 12,
    customer_name: "王小安",
    status: "rejected",
    payment_status: "unpaid",
    next_action: "await_customer",
    available_actions: [],
    quote: quote(22, [HAIR], 1560, 1326),
    waiting_days: 1,
    overdue: false,
    reject_reason: "Nutritive Nectar 目前缺貨，可改 Genesis 熱活髮乳（同價）。",
  },
  {
    id: 9,
    customer_name: "林美美",
    status: "arrived",
    payment_status: "paid",
    next_action: "done",
    available_actions: [],
    quote: quote(19, [TINT], 620, 527, "locked"),
    waiting_days: 0,
    overdue: false,
    reject_reason: null,
  },
];

export const mockDivisorStatus: DivisorStatus = { confirmed: false };

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

// 模擬後端執行一個動作後回傳更新過的訂單。正式版由 B 的 API 回傳。
export async function mockApplyAction(
  row: SellerOrderRow,
  action: SellerAction,
  extra: { reason?: string; price_twd?: number } = {},
): Promise<SellerOrderRow> {
  await wait(600);
  const base = { ...row, waiting_days: 0, overdue: false };

  switch (action.kind) {
    case "accept": {
      const price = extra.price_twd ?? row.quote.payment.price_twd;
      const locked = quote(
        row.quote.quote_id,
        row.quote.items,
        price,
        row.quote.cost_twd,
        "locked",
      );
      return {
        ...base,
        status: "accepted",
        next_action: "await_deposit",
        quote: locked,
        available_actions: [{ kind: "register_deposit", amount_twd: locked.payment.deposit_twd }],
      };
    }
    case "reject":
      return {
        ...base,
        status: "rejected",
        next_action: "await_customer",
        available_actions: [],
        reject_reason: extra.reason ?? "",
      };
    case "register_deposit":
      return {
        ...base,
        payment_status: "deposit_paid",
        next_action: "to_purchase",
        available_actions: [{ kind: "advance", to: "ordered" }],
      };
    case "register_balance":
      return { ...base, payment_status: "paid", next_action: "done", available_actions: [] };
    case "advance": {
      const following = ADVANCE_NEXT[action.to];
      if (following) {
        return {
          ...base,
          status: action.to,
          next_action: "in_transit",
          available_actions: [{ kind: "advance", to: following }],
        };
      }
      return {
        ...base,
        status: action.to,
        next_action: "await_balance",
        available_actions: [{ kind: "register_balance", amount_twd: row.quote.payment.cod_twd }],
      };
    }
  }
}

// 模擬 A 的 pricing_service：調整售價後重新計算實際毛利率
export async function mockPreviewPrice(row: SellerOrderRow, price: number): Promise<PricePreview> {
  await wait(300);
  return { price_twd: price, actual_margin: (1 - row.quote.cost_twd / price).toFixed(4) };
}

export async function mockConfirmDivisor(value: string): Promise<DivisorStatus> {
  await wait(500);
  return { confirmed: true, value, confirmed_at: new Date().toISOString() };
}
