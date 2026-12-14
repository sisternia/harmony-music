import {
  AuthApiError,
  getAccountsApiBase,
  isAccessTokenExpired,
  loadAuthSession,
  refreshAuthSession,
} from "@/features/auth/api";

export type RoleCode = "ADMIN" | "USER";
export type WalletPlan = "free" | "pro" | "academy";

export type AdminAccountUser = {
  user_id: number;
  email: string;
  role_id: number | null;
  role_code: RoleCode | string | null;
  role_name: string | null;
  verify_status: string | null;
  is_locked?: boolean;
  create_time: string;
  update_time: string;
};

export async function fetchAccountsAuthed<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${getAccountsApiBase()}${path}`;
  const buildInit = (token: string | null | undefined): RequestInit => {
    const headers = new Headers(init?.headers);
    if (token) headers.set("Authorization", `Bearer ${token}`);
    if (init?.body && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }
    return { ...init, headers };
  };

  let res: Response;
  let session = loadAuthSession();
  if (session?.access && session?.refresh && isAccessTokenExpired(session.access)) {
    const preRefreshed = await refreshAuthSession();
    if (preRefreshed) session = preRefreshed;
  }
  try {
    res = await fetch(url, buildInit(session?.access));
  } catch {
    throw new AuthApiError(
      0,
      "Không thể kết nối đến máy chủ tài khoản (Django :8000). Kiểm tra dịch vụ accounts đang chạy.",
    );
  }

  if (res.status === 401 && session?.refresh) {
    const refreshed = await refreshAuthSession();
    if (refreshed?.access) {
      res = await fetch(url, buildInit(refreshed.access));
    }
  }

  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }

  if (!res.ok) {
    const obj = body && typeof body === "object" ? (body as Record<string, unknown>) : null;
    const msg =
      (typeof obj?.message === "string" && obj.message.trim()) ||
      (typeof obj?.detail === "string" && obj.detail.trim()) ||
      `Lỗi máy chủ tài khoản (${res.status})`;
    throw new AuthApiError(res.status, msg);
  }

  return body as T;
}

export async function listAdminAccounts(): Promise<AdminAccountUser[]> {
  const res = await fetchAccountsAuthed<{ message: string; data: AdminAccountUser[] }>(
    "/api/accounts/admin/users/",
    { method: "GET" },
  );
  return Array.isArray(res?.data) ? res.data : [];
}

