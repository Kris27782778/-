// 呼叫後端 FastAPI。前端只負責顯示，不寫任何商業邏輯（專案憲法第四條）。

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

export type ChatMessage = { role: "user" | "assistant"; content: string };

export type ToolCallTrace = {
  name: string;
  arguments: Record<string, unknown>;
  result: unknown;
};

export type ChatResponse = {
  reply: string;
  tool_calls: ToolCallTrace[];
  model: string;
  latency_ms: number;
};

export type Customer = { id: number; name: string; phone: string };

export type OrderItem = {
  product_name: string;
  version: string;
  qty: number;
  variant_id: number | null;
};

export type Order = {
  id: number;
  customer: Customer;
  status: string;
  payment_status: string;
  total_twd: number | null;
  created_at: string;
  items: OrderItem[];
};

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...init?.headers },
    });
  } catch {
    throw new Error(`連不到後端（${API_BASE}），請確認 FastAPI 有啟動。`);
  }
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new Error(body?.detail ?? `後端回傳錯誤（${res.status}）`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  customers: () => request<Customer[]>("/api/customers"),
  orders: () => request<Order[]>("/api/orders"),
  chat: (customerId: number, messages: ChatMessage[]) =>
    request<ChatResponse>("/api/chat", {
      method: "POST",
      body: JSON.stringify({ customer_id: customerId, messages }),
    }),
};
