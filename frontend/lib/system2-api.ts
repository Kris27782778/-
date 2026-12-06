// 呼叫 System 2 的後端 API。前端只負責顯示，不寫任何商業邏輯（專案憲法第四條）。
//
// 登入用 httpOnly cookie：JavaScript 讀不到 token，每次請求由瀏覽器自動帶上，
// 所以 fetch 一定要加 credentials: "include"（前端 3000 埠、後端 8001 埠是不同來源）。

export const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

export type Role = "customer" | "seller";
export type Me = { id: number; name: string; role: Role };
export type DemoAccount = { username: string; name: string; role: Role };
export type Health = { status: string; system: "system1" | "system2" };

// 後端錯誤格式 {code, message}：message 是給使用者看的中文說明，可以直接顯示
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const isForm = init?.body instanceof FormData;
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      credentials: "include",
      ...init,
      // 上傳檔案時讓瀏覽器自己設定 multipart 的 Content-Type
      headers: isForm ? init?.headers : { "Content-Type": "application/json", ...init?.headers },
    });
  } catch {
    throw new ApiError(0, "network_error", `連不到後端（${API_BASE}），請確認 FastAPI 有啟動。`);
  }
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    const message =
      typeof body?.message === "string"
        ? body.message
        : res.status === 422
          ? "輸入的資料格式不正確"
          : `後端回傳錯誤（${res.status}）`;
    throw new ApiError(res.status, body?.code ?? "http_error", message);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

export const post = <T>(path: string, body?: unknown) =>
  request<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

export const api2 = {
  // 判斷 System 1／2 用。不帶 cookie：System 1 的後端不接受帶 cookie 的跨來源請求（CORS），
  // 帶了會被瀏覽器擋下，整個網站就判斷不出系統
  health: () => request<Health>("/api/health", { credentials: "omit" }),
  login: (username: string, password: string) =>
    post<Me>("/api/auth/login", { username, password }),
  // Demo 快速登入：後端沒開 DEMO_QUICK_LOGIN 時回 404，登入頁就不顯示快速登入
  demoAccounts: () => request<DemoAccount[]>("/api/auth/demo-accounts"),
  demoLogin: (username: string) => post<Me>("/api/auth/demo-login", { username }),
  // 顧客註冊，成功後後端直接設好登入 cookie；角色一律是顧客
  register: (username: string, name: string, password: string) =>
    post<Me>("/api/auth/register", { username, name, password }),
  me: () => request<Me>("/api/auth/me"),
  logout: () => post<void>("/api/auth/logout"),
};

export const isApiError = (e: unknown, status?: number): e is ApiError =>
  e instanceof ApiError && (status === undefined || e.status === status);
