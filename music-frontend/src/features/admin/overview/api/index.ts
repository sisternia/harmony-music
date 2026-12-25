import { listAdminAccounts, type AdminAccountUser } from "@/components/admin/accountsClient";
import {
  api,
  type AdminPracticeSessionRecord,
  type AdminUsageAnalytics,
  type PaymentOrder,
  type RefundRequestRecord,
  type ServerStatus,
} from "@/features/user/studio/api";

export type {
  AdminAccountUser,
  AdminPracticeSessionRecord,
  AdminUsageAnalytics,
  PaymentOrder,
  RefundRequestRecord,
  ServerStatus,
};

export const overviewApi = {
  getAnalytics: () => api.adminUsage(),
  listAccounts: () => listAdminAccounts(),
  getServerStatus: () => api.adminGetServerStatus(),
  setServerStatus: (payload: {
    is_closed: boolean;
    message?: string;
    estimated_reopen?: string;
    cancel_queued_jobs?: boolean;
  }) => api.adminSetServerStatus(payload),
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
  syncPayosOrders: () => api.adminSyncPayosOrders({ includeRecentExpired: true, limit: 20 }),
  syncPayosOrder: (orderCode: string) => api.adminSyncPayosOrder(orderCode),
};

