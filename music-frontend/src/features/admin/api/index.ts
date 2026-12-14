import {
  AuthApiError,
  getAccountsApiBase,
  isAccessTokenExpired,
  loadAuthSession,
  refreshAuthSession,
} from "@/features/auth/api";
import {
  api,
  type AdminMonitoringSnapshot,
  type AdminPracticeSessionRecord,
  type AdminPublicShareRecord,
  type AdminUsageAnalytics,
  type Config,
  type PaymentOrder,
  type ProjectSummary,
  type RefundRequestRecord,
  type ServerStatus,
  type StudioJob,
  type SystemAlertRecord,
  type UsageJobLog,
} from "@/features/user/studio/api";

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

export type MergedAdminUser = {
  user_id: number;
  email: string;
  role_code: RoleCode;
  verify_status: string | null;
  is_locked: boolean;
  create_time: string | null;
  plan: WalletPlan;
  credits_balance: number;
  credits_used: number;
  wallet_updated_at: string | null;
  has_django_account: boolean;
  has_wallet: boolean;
};

export type {
  AdminMonitoringSnapshot,
  AdminPracticeSessionRecord,
  AdminPublicShareRecord,
  AdminUsageAnalytics,
  Config,
  PaymentOrder,
  ProjectSummary,
  RefundRequestRecord,
  ServerStatus,
  StudioJob,
  SystemAlertRecord,
  UsageJobLog,
};

async function fetchAccountsAuthed<T>(path: string, init?: RequestInit): Promise<T> {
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

export const adminApi = {
  listAccounts: async (): Promise<AdminAccountUser[]> => {
    const res = await fetchAccountsAuthed<{ message: string; data: AdminAccountUser[] }>(
      "/api/accounts/admin/users/",
      { method: "GET" },
    );
    return Array.isArray(res?.data) ? res.data : [];
  },

  updateAccountRole: async (userId: number, roleCode: RoleCode): Promise<AdminAccountUser> => {
    const res = await fetchAccountsAuthed<{ message: string; data: AdminAccountUser }>(
      "/api/accounts/admin/users/update-role/",
      {
        method: "POST",
        body: JSON.stringify({ user_id: userId, role_code: roleCode }),
      },
    );
    return res.data;
  },

  updateAccountLock: async (userId: number, locked: boolean, reason = ""): Promise<AdminAccountUser> => {
    const res = await fetchAccountsAuthed<{ message: string; data: AdminAccountUser }>(
      "/api/accounts/admin/users/update-lock/",
      {
        method: "POST",
        body: JSON.stringify({ user_id: userId, locked, reason }),
      },
    );
    // Sync immediate lock/unlock enforcement to Cover Studio API as well
    try {
      await api.adminSetUserLock(userId, { locked, reason });
    } catch {
      // Django accounts lock is authoritative for login/refresh/auth
    }
    return res.data;
  },

  getAnalytics: () => api.adminUsage(),
  topupWallet: (userId: number, payload: { add_credits: number; plan?: WalletPlan; email?: string }) =>
    api.adminTopupWallet(userId, payload),
  listRefunds: (status?: string) => api.adminListRefunds(status),
  approveRefund: (
    refundId: number,
    payload: { admin_note?: string; refund_tx_ref?: string; force_if_insufficient_credits?: boolean },
  ) => api.adminApproveRefund(refundId, payload),
  rejectRefund: (refundId: number, payload: { admin_note: string }) =>
    api.adminRejectRefund(refundId, payload),
  directRefundOrder: (
    orderCode: string,
    payload: { admin_note?: string; refund_tx_ref?: string; force_if_insufficient_credits?: boolean },
  ) => api.adminDirectRefundOrder(orderCode, payload),
  listJobs: () => api.jobs(),
  cancelJob: (jobId: string) => api.cancelJob(jobId),
  listProjects: () => api.projects(),
  deleteProject: (projectId: string) => api.deleteProject(projectId),
  revokeShare: (token: string) => api.revokeShare(token),
  getConfig: () => api.config(),
  getServerStatus: () => api.adminGetServerStatus(),
  setServerStatus: (payload: {
    is_closed: boolean;
    message?: string;
    estimated_reopen?: string;
    cancel_queued_jobs?: boolean;
  }) => api.adminSetServerStatus(payload),
  unloadEngine: () => api.unload(),
  getMonitoring: (limit = 40) => api.adminMonitoring(limit),
  ackAlert: (alertId: number) => api.adminAckAlert(alertId),
  ackAllAlerts: () => api.adminAckAllAlerts(),
  sendTestAlert: () => api.adminSendTestAlert(),
};

export function mergeAccountsAndWallets(
  accounts: AdminAccountUser[],
  wallets: AdminUsageAnalytics["wallets"],
): MergedAdminUser[] {
  const walletMap = new Map(wallets.map(w => [w.user_id, w]));
  const seen = new Set<number>();
  const rows: MergedAdminUser[] = [];

  for (const acc of accounts) {
    seen.add(acc.user_id);
    const w = walletMap.get(acc.user_id);
    const normRole: RoleCode = (acc.role_code || "USER").toUpperCase() === "ADMIN" ? "ADMIN" : "USER";
    const normPlan = (w?.plan || (normRole === "ADMIN" ? "academy" : "free")) as WalletPlan;
    rows.push({
      user_id: acc.user_id,
      email: acc.email || w?.email || `ID ${acc.user_id}`,
      role_code: normRole,
      verify_status: acc.verify_status,
      is_locked: Boolean(acc.is_locked || acc.verify_status === "LOCKED"),
      create_time: acc.create_time,
      plan: normPlan,
      credits_balance: w?.credits_balance ?? (normRole === "ADMIN" ? 3000 : 50),
      credits_used: w?.credits_used ?? 0,
      wallet_updated_at: w?.updated_at ?? null,
      has_django_account: true,
      has_wallet: Boolean(w),
    });
  }

  for (const w of wallets) {
    if (seen.has(w.user_id)) continue;
    rows.push({
      user_id: w.user_id,
      email: w.email || `ID ${w.user_id}`,
      role_code: w.plan === "academy" ? "ADMIN" : "USER",
      verify_status: null,
      is_locked: false,
      create_time: null,
      plan: (w.plan as WalletPlan) || "free",
      credits_balance: w.credits_balance,
      credits_used: w.credits_used,
      wallet_updated_at: w.updated_at,
      has_django_account: false,
      has_wallet: true,
    });
  }

  return rows.sort((a, b) => a.user_id - b.user_id);
}

