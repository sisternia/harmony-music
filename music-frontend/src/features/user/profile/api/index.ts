import {
  AuthApiError,
  getAccountsApiBase,
  isAccessTokenExpired,
  loadAuthSession,
  refreshAuthSession,
} from "@/features/auth/api";
import type { HandSize } from "@/features/user/studio/api";

export type AccountProfile = {
  user_id: number;
  email: string;
  role_id: number | null;
  role_code: string | null;
  role_name: string | null;
  verify_status: string | null;
  create_time: string;
  update_time: string;
};

export type ChangePasswordResult = {
  message: string;
  user_id: number;
  email: string;
  role?: string;
  access?: string;
  refresh?: string;
  update_time: string;
};

const HAND_SIZE_KEY = "harmony_auralis_default_hand_size";

export function loadDefaultHandSize(): HandSize {
  if (typeof window === "undefined") return "medium";
  try {
    const val = window.localStorage.getItem(HAND_SIZE_KEY);
    if (val === "small" || val === "medium" || val === "large") return val;
  } catch {
    // ignore storage errors
  }
  return "medium";
}

export function saveDefaultHandSize(size: HandSize): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(HAND_SIZE_KEY, size);
  } catch {
    // ignore storage errors
  }
}

function translateProfileError(raw: string): string {
  const lower = raw.toLowerCase();
  if (lower.includes("current password is incorrect")) return "Mật khẩu hiện tại không đúng.";
  if (lower.includes("different from the current password")) {
    return "Mật khẩu mới phải khác mật khẩu hiện tại.";
  }
  if (lower.includes("passwords do not match")) return "Mật khẩu xác nhận không khớp.";
  if (lower.includes("at least 8 characters")) return "Mật khẩu cần ít nhất 8 ký tự.";
  if (lower.includes("uppercase letter")) return "Mật khẩu cần có ít nhất 1 chữ in hoa (A–Z).";
  if (lower.includes("lowercase letter")) return "Mật khẩu cần có ít nhất 1 chữ thường (a–z).";
  if (lower.includes("one number")) return "Mật khẩu cần có ít nhất 1 chữ số (0–9).";
  if (lower.includes("special character")) return "Mật khẩu cần có ít nhất 1 ký tự đặc biệt (!@#$%^&*...).";
  return raw;
}

function extractError(body: unknown, fallback: string): string {
  if (!body || typeof body !== "object") return fallback;
  const obj = body as Record<string, unknown>;
  if (obj.errors && typeof obj.errors === "object") {
    for (const val of Object.values(obj.errors as Record<string, unknown>)) {
      if (Array.isArray(val) && val.length > 0 && typeof val[0] === "string") {
        return translateProfileError(val[0]);
      }
      if (typeof val === "string") {
        return translateProfileError(val);
      }
    }
  }
  if (typeof obj.message === "string" && obj.message.trim()) {
    return translateProfileError(obj.message);
  }
  if (typeof obj.detail === "string" && obj.detail.trim()) {
    return translateProfileError(obj.detail);
  }
  return fallback;
}

async function fetchAuthed<T>(path: string, init?: RequestInit): Promise<T> {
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
      "Không thể kết nối đến máy chủ tài khoản (Django :8000). Hãy đảm bảo dịch vụ accounts đang chạy.",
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
    throw new AuthApiError(res.status, extractError(body, `Lỗi máy chủ tài khoản (${res.status})`));
  }

  return body as T;
}

export const profileApi = {
  getMe: async (): Promise<AccountProfile> => {
    const res = await fetchAuthed<{ message: string; data: AccountProfile }>("/api/accounts/auth/me/", {
      method: "GET",
    });
    return res.data;
  },

  changePassword: (current_password: string, new_password: string, confirm_new_password: string) =>
    fetchAuthed<ChangePasswordResult>("/api/accounts/auth/change-password/", {
      method: "POST",
      body: JSON.stringify({
        current_password,
        new_password,
        confirm_new_password,
      }),
    }),
};

