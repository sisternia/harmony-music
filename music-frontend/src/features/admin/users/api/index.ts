import {
  fetchAccountsAuthed,
  listAdminAccounts,
  type AdminAccountUser,
  type RoleCode,
  type WalletPlan,
} from "@/components/admin/accountsClient";
import { api, type AdminUsageAnalytics } from "@/features/user/studio/api";

export type { AdminAccountUser, RoleCode, WalletPlan };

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

export const usersApi = {
  listAccounts: () => listAdminAccounts(),
  getAnalytics: () => api.adminUsage(),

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

  updateAccountLock: async (
    userId: number,
    locked: boolean,
    reason = "",
  ): Promise<AdminAccountUser> => {
    const res = await fetchAccountsAuthed<{ message: string; data: AdminAccountUser }>(
      "/api/accounts/admin/users/update-lock/",
      {
        method: "POST",
        body: JSON.stringify({ user_id: userId, locked, reason }),
      },
    );
    try {
      await api.adminSetUserLock(userId, { locked, reason });
    } catch {
      // Django accounts lock is authoritative for login/refresh/auth
    }
    return res.data;
  },

  topupWallet: (
    userId: number,
    payload: { add_credits: number; plan?: WalletPlan; email?: string },
  ) => api.adminTopupWallet(userId, payload),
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
    const normRole: RoleCode =
      (acc.role_code || "USER").toUpperCase() === "ADMIN" ? "ADMIN" : "USER";
    const normPlan = (w?.plan || (normRole === "ADMIN" ? "academy" : "free")) as WalletPlan;
    rows.push({
      user_id: acc.user_id,
      email: acc.email || w?.email || `ID ${acc.user_id}`,
      role_code: normRole,
      verify_status: acc.verify_status,
      is_locked: Boolean(acc.is_locked || acc.verify_status === "LOCKED"),
      create_time: acc.create_time,
      plan: normPlan,
      credits_balance: w?.credits_balance ?? (normRole === "ADMIN" ? 1200 : 10),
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

