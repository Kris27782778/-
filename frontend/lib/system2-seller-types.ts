// 管理者審核後台的資料格式（暫定）。
//
// 架構文件只定了 API 路徑（docs/03-technical-architecture.md），還沒定 GET /api/orders 給後台的回傳格式，
// 這裡是前端先提出的版本，需要和工作包 B 確認後再定案。
//
// 設計原則：「下一步該做什麼」（next_action）與「現在能按哪些按鈕」（available_actions）
// 都由後端依訂單狀態流程算好再給前端。前端只負責顯示，不自己判斷流程（專案憲法第四條）。

import type { OrderStatus, PaymentStatus, SellerQuoteCard } from "@/lib/system2-types";

// 後台分頁：依「管理者下一步要做什麼」分組，而不是依訂單狀態
export type NextAction =
  | "review" // 待審核：決定接單或退回
  | "await_deposit" // 待收訂金：已接單，等顧客付訂金
  | "to_purchase" // 待採購：訂金已付，可以去韓國下單
  | "in_transit" // 運送中：已訂購到寄往臺灣之間
  | "await_balance" // 待收尾款：已到貨，等顧客取貨付款
  | "await_customer" // 等顧客回覆：已退回，等顧客重新確認或取消
  | "done"; // 已完成：已付清或已取消

export type SellerAction =
  | { kind: "accept" } // 確認報價並接單（同時鎖定成交價）
  | { kind: "reject" } // 退回，必須附原因
  | { kind: "register_deposit"; amount_twd: number }
  | { kind: "register_balance"; amount_twd: number }
  | { kind: "advance"; to: OrderStatus }; // 更新物流狀態到下一步

export type SellerOrderRow = {
  id: number;
  customer_name: string; // 只給名字；電話在 System 2 只存雜湊
  status: OrderStatus;
  payment_status: PaymentStatus;
  next_action: NextAction;
  available_actions: SellerAction[];
  quote: SellerQuoteCard; // 含成本與毛利，只會送給管理者
  waiting_days: number; // 停在目前這一步幾天了
  overdue: boolean; // 是否超過店家設定的等待天數（由後端判斷）
  reject_reason: string | null;
};

// 當日採購除數的狀態（GET 介面待 B 定義；確認用 POST /api/fx/divisor）
export type DivisorStatus =
  { confirmed: false } | { confirmed: true; value: string; confirmed_at: string };

// 接單前調整售價時的試算結果（由 A 的 pricing_service 計算，介面待定）
export type PricePreview = {
  price_twd: number;
  actual_margin: string;
};
