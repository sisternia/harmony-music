import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { AdminShell, useAdminSession, useAdminToast } from "@/components/admin/AdminShell";
import {
  formatDateTime,
  formatDuration,
  formatHandLabel,
  formatUsd,
  labelBackend as labelBackendBase,
  labelJobKind,
} from "@/components/common";
import { emitServerStatusChanged } from "@/components/layout/ServerMaintenanceGate";
import { formatVnd } from "@/features/user/studio/utils/credits";
import { overviewApi } from "../api";
import { AdminRefundModal, type RefundModalState } from "../components/AdminRefundModal";
import { AdminServerControlCard } from "../components/AdminServerControlCard";
import "../styles/overview.css";

const labelBackend = (backend: string | null | undefined) =>
  labelBackendBase(backend, { technical: true });

export function AdminOverviewScreen({
  navigate,
  onAuth,
}: {
  navigate: (to: string) => void;
  onAuth: () => void;
}) {
  const qc = useQueryClient();
  const { authUser, isAdmin } = useAdminSession();
  const { toast, showToast } = useAdminToast();

  const [serverToggleBusy, setServerToggleBusy] = useState(false);
  const [refundModal, setRefundModal] = useState<RefundModalState>(null);
  const [refundBusy, setRefundBusy] = useState(false);
  const [syncingPayosAll, setSyncingPayosAll] = useState(false);
  const [syncingOrderCode, setSyncingOrderCode] = useState<string | null>(null);

  const analyticsQuery = useQuery({
    queryKey: ["admin-usage", authUser?.user_id],
    queryFn: overviewApi.getAnalytics,
    enabled: isAdmin,
    staleTime: 10_000,
    retry: false,
  });

  const accountsQuery = useQuery({
    queryKey: ["admin-accounts", authUser?.user_id],
    queryFn: overviewApi.listAccounts,
    enabled: isAdmin,
    staleTime: 15_000,
    retry: false,
  });

  const serverStatusQuery = useQuery({
    queryKey: ["admin-server-status", authUser?.user_id],
    queryFn: overviewApi.getServerStatus,
    enabled: isAdmin,
    refetchInterval: 10_000,
    retry: false,
  });

  const handleSetServerStatus = async (payload: {
    is_closed: boolean;
    message: string;
    estimated_reopen: string;
    cancel_queued_jobs: boolean;
  }) => {
    setServerToggleBusy(true);
    try {
      const updated = await overviewApi.setServerStatus(payload);
      qc.setQueryData(["admin-server-status", authUser?.user_id], updated);
      emitServerStatusChanged(updated);
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["config"] }),
        qc.invalidateQueries({ queryKey: ["admin-jobs"] }),
      ]);
      if (updated.is_closed) {
        const extra =
          updated.cancelled_queued_jobs && updated.cancelled_queued_jobs > 0
            ? ` (đã hủy ${updated.cancelled_queued_jobs} tác vụ đang chờ)`
            : "";
        showToast(`Đã tạm đóng server đối với người dùng thường${extra}.`);
      } else {
        showToast("Đã mở lại server — toàn bộ người dùng có thể truy cập bình thường.");
      }
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Không thể cập nhật trạng thái server.", "error");
    } finally {
      setServerToggleBusy(false);
    }
  };

  const handleCopyText = async (text: string, label: string) => {
    try {
      await navigator.clipboard.writeText(text);
      showToast(`Đã sao chép ${label}.`);
    } catch {
      showToast(`${label}: ${text}`);
    }
  };

  const handleSyncAllPayos = async () => {
    if (syncingPayosAll) return;
    setSyncingPayosAll(true);
    try {
      const res = await overviewApi.syncPayosOrders();
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["admin-usage"] }),
        qc.invalidateQueries({ queryKey: ["usage-me"] }),
        qc.invalidateQueries({ queryKey: ["billing-orders"] }),
      ]);
      if (!res.payos_configured) {
        showToast("PayOS chưa được cấu hình trên server.", "error");
      } else if (res.checked === 0) {
        showToast("Không có đơn PayOS nào đang chờ đối soát.");
      } else {
        showToast(
          `Đã đối soát ${res.checked} đơn PayOS: ${res.paid} đã thanh toán, ${res.expired} hết hạn, ${res.cancelled} đã hủy.`,
        );
      }
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Không thể đồng bộ đơn PayOS.", "error");
    } finally {
      setSyncingPayosAll(false);
    }
  };

  const handleSyncSinglePayos = async (orderCode: string) => {
    if (syncingOrderCode) return;
    setSyncingOrderCode(orderCode);
    try {
      const updated = await overviewApi.syncPayosOrder(orderCode);
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["admin-usage"] }),
        qc.invalidateQueries({ queryKey: ["usage-me"] }),
        qc.invalidateQueries({ queryKey: ["billing-orders"] }),
      ]);
      if (updated.status === "paid") {
        showToast(`Đơn ${orderCode} đã thanh toán trên PayOS — đã cộng credit & kích hoạt gói thành công!`);
      } else if (updated.status === "expired") {
        showToast(`Đơn ${orderCode} đã hết hạn trên PayOS (chưa nhận tiền).`);
      } else if (updated.status === "cancelled") {
        showToast(`Đơn ${orderCode} đã bị hủy trên PayOS.`);
      } else {
        showToast(`Đơn ${orderCode} hiện vẫn đang chờ chuyển khoản trên PayOS.`);
      }
    } catch (err) {
      showToast(err instanceof Error ? err.message : `Không thể kiểm tra đơn ${orderCode}.`, "error");
    } finally {
      setSyncingOrderCode(null);
    }
  };

  const handleSubmitRefund = async ({
    modal,
    txRef,
    adminNote,
    force,
  }: {
    modal: NonNullable<RefundModalState>;
    txRef: string;
    adminNote: string;
    force: boolean;
  }) => {
    if (refundBusy) return;
    if (modal.mode === "reject" && adminNote.trim().length < 3) {
      showToast("Vui lòng nhập lý do từ chối rõ ràng để gửi cho người dùng.", "error");
      return;
    }
    setRefundBusy(true);
    try {
      if (modal.mode === "approve") {
        await overviewApi.approveRefund(modal.refund.id, {
          admin_note: adminNote.trim(),
          refund_tx_ref: txRef.trim(),
          force_if_insufficient_credits: force,
        });
        showToast(
          `Đã duyệt hoàn tiền đơn ${modal.refund.order_code} và gửi biên lai qua email tới ${modal.refund.user_email}.`,
        );
      } else if (modal.mode === "reject") {
        await overviewApi.rejectRefund(modal.refund.id, {
          admin_note: adminNote.trim(),
        });
        showToast(
          `Đã từ chối yêu cầu hoàn tiền đơn ${modal.refund.order_code} và gửi email thông báo.`,
        );
      } else {
        await overviewApi.directRefundOrder(modal.order.order_code, {
          admin_note: adminNote.trim(),
          refund_tx_ref: txRef.trim(),
          force_if_insufficient_credits: force,
        });
        showToast(
          `Đã hoàn tiền trực tiếp đơn ${modal.order.order_code} và gửi email thông báo tới khách hàng.`,
        );
      }
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["admin-usage"] }),
        qc.invalidateQueries({ queryKey: ["usage-me"] }),
        qc.invalidateQueries({ queryKey: ["billing-orders"] }),
      ]);
      setRefundModal(null);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Không thể xử lý hoàn tiền.", "error");
    } finally {
      setRefundBusy(false);
    }
  };

  const analytics = analyticsQuery.data;
  const summary = analytics?.summary;
  const revenue = analytics?.revenue_summary;
  const practice = analytics?.practice_summary;
  const accountsList = accountsQuery.data ?? [];
  const verifiedCount = accountsList.filter(a => a.verify_status === "VERIFIED").length;
  const adminCount = accountsList.filter(a => (a.role_code || "").toUpperCase() === "ADMIN").length;
  const maxKindJobs = Math.max(1, ...(analytics?.breakdown_by_kind ?? []).map(b => b.jobs));
  const maxBackendSec = Math.max(1, ...(analytics?.breakdown_by_backend ?? []).map(b => b.total_sec));

  const refundModalKey = refundModal
    ? refundModal.mode === "direct"
      ? `direct:${refundModal.order.order_code}`
      : `${refundModal.mode}:${refundModal.refund.id}`
    : "closed";

  return (
    <AdminShell
      title="Tổng quan hệ thống"
      subtitle="Theo dõi số lượng tài khoản, chi phí hạ tầng GPU và mức độ luyện tập toàn hệ thống."
      navigate={navigate}
      onAuth={onAuth}
      authUser={authUser}
      isAdmin={isAdmin}
      toast={toast}
      onToast={showToast}
      onRefresh={async () => {
        await Promise.all([
          analyticsQuery.refetch(),
          accountsQuery.refetch(),
          serverStatusQuery.refetch(),
        ]);
      }}
      errorBanner={
        analyticsQuery.isError
          ? {
              message: `Không thể tải thống kê từ Cover Studio (:8100): ${
                analyticsQuery.error instanceof Error ? analyticsQuery.error.message : "Lỗi kết nối."
              }`,
              onRetry: () => void analyticsQuery.refetch(),
            }
          : null
      }
    >
      <AdminServerControlCard
        status={serverStatusQuery.data}
        loading={serverStatusQuery.isPending}
        busy={serverToggleBusy}
        onSubmit={handleSetServerStatus}
      />

      <section className="admin-kpi-grid" aria-label="Chỉ số tổng quan">
        <article className="admin-kpi-card">
          <span className="admin-kpi-label">Tài khoản đăng ký</span>
          <strong className="admin-kpi-value">
            {accountsQuery.isSuccess ? accountsList.length : (summary?.active_wallets ?? 0)}
          </strong>
          <span className="admin-kpi-meta">
            {accountsQuery.isSuccess
              ? `${verifiedCount} đã xác thực · ${adminCount} quản trị`
              : `${summary?.active_wallets ?? 0} ví đang hoạt động`}
          </span>
        </article>

        <article className="admin-kpi-card">
          <span className="admin-kpi-label">Tác vụ AI đã xử lý</span>
          <strong className="admin-kpi-value">{summary?.total_jobs ?? 0}</strong>
          <span className="admin-kpi-meta">
            {summary?.completed_jobs ?? 0} hoàn tất · {summary?.failed_jobs ?? 0} lỗi · {summary?.cancelled_jobs ?? 0} hủy
          </span>
        </article>

        <article className="admin-kpi-card">
          <span className="admin-kpi-label">Chi phí GPU ước tính</span>
          <strong className="admin-kpi-value">{formatUsd(summary?.total_estimated_cost_usd ?? 0)}</strong>
          <span className="admin-kpi-meta">
            TB {formatUsd(summary?.avg_cost_per_completed_job_usd ?? 0)} / tác vụ · {formatDuration(summary?.total_gpu_sec ?? 0)}
          </span>
        </article>

        <article className="admin-kpi-card">
          <span className="admin-kpi-label">Doanh thu &amp; Biên lợi nhuận</span>
          <strong className="admin-kpi-value">{formatVnd(revenue?.total_revenue_vnd ?? 0)}</strong>
          <span className="admin-kpi-meta">
            {revenue?.paid_orders ?? 0} đơn đã thu
            {(revenue?.refunded_orders ?? 0) > 0 ? ` · ${revenue?.refunded_orders} đã hoàn` : ""}
            {(revenue?.pending_refunds ?? 0) > 0
              ? ` · ${revenue?.pending_refunds} chờ hoàn tiền`
              : revenue?.gross_margin_pct != null
                ? ` · Biên gộp ${revenue.gross_margin_pct}%`
                : ` · ${practice?.total_sessions ?? 0} phiên tập`}
          </span>
        </article>
      </section>

      <section className="admin-two-col">
        <article className="admin-card">
          <div className="admin-card-head">
            <div>
              <h2>Phân bổ theo tác vụ AI</h2>
              <p>Số lượt chạy, thời gian xử lý và chi phí ước tính từng tính năng</p>
            </div>
            <span className="admin-badge lavender">
              {summary?.net_credits_consumed ?? 0} credit đã dùng
            </span>
          </div>

          {analytics?.breakdown_by_kind?.length ? (
            <div className="admin-bars">
              {analytics.breakdown_by_kind.map(row => (
                <div key={row.job_kind} className="admin-bar-item">
                  <div className="admin-bar-row">
                    <span className="admin-bar-name">{labelJobKind(row.job_kind)}</span>
                    <span className="admin-bar-stats">
                      {row.jobs} lượt · {formatDuration(row.total_sec)} · {formatUsd(row.total_cost_usd)}
                    </span>
                  </div>
                  <div className="admin-bar-track">
                    <div
                      className="admin-bar-fill"
                      style={{ width: `${Math.max(4, Math.round((row.jobs / maxKindJobs) * 100))}%` }}
                    />
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="admin-empty">Chưa có dữ liệu tác vụ AI nào được ghi nhận.</div>
          )}
        </article>

        <article className="admin-card">
          <div className="admin-card-head">
            <div>
              <h2>Hạ tầng tính toán &amp; Biểu phí Credit</h2>
              <p>Phân bổ thời gian GPU theo máy chủ thực thi và định mức credit</p>
            </div>
          </div>

          {analytics?.breakdown_by_backend?.length ? (
            <div className="admin-bars">
              {analytics.breakdown_by_backend.map(row => {
                const hourly = analytics.rates_usd_per_hour[row.compute_backend];
                return (
                  <div key={row.compute_backend} className="admin-bar-item">
                    <div className="admin-bar-row">
                      <span className="admin-bar-name">
                        {labelBackend(row.compute_backend)}
                        {hourly != null ? ` (${formatUsd(hourly).slice(0, 5)}/giờ)` : ""}
                      </span>
                      <span className="admin-bar-stats">
                        {row.jobs} lượt · {formatDuration(row.total_sec)} · {formatUsd(row.total_cost_usd)}
                      </span>
                    </div>
                    <div className="admin-bar-track">
                      <div
                        className="admin-bar-fill secondary"
                        style={{ width: `${Math.max(4, Math.round((row.total_sec / maxBackendSec) * 100))}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          ) : (
            <div className="admin-empty">Chưa có nhật ký sử dụng hạ tầng GPU.</div>
          )}

          {analytics?.credit_costs && (
            <div className="admin-rate-grid">
              {Object.entries(analytics.credit_costs).map(([kind, cost]) => {
                const scaled = analytics.credit_pricing?.duration_scaled_kinds?.includes(kind);
                const unitMin = analytics.credit_pricing?.tier_unit_min ?? 4;
                return (
                  <div key={kind} className="admin-rate-chip">
                    <span>{labelJobKind(kind)}</span>
                    <strong>
                      {cost} cr{scaled ? `/${unitMin}p` : ""}
                    </strong>
                  </div>
                );
              })}
            </div>
          )}
        </article>
      </section>

      {/* Refund Requests Queue */}
      <section className="admin-card">
        <div className="admin-card-head">
          <div>
            <h2>Yêu cầu Hoàn tiền (Refund)</h2>
            <p>
              Kiểm tra số dư credit chưa dùng và thông tin ngân hàng trước khi duyệt hoàn tiền — hệ thống tự động
              thu hồi credit, hoàn tác gói và gửi email biên lai cho khách hàng.
            </p>
          </div>
          <span className={`admin-badge ${(revenue?.pending_refunds ?? 0) > 0 ? "warn" : "ok"}`}>
            {revenue?.pending_refunds ?? 0} yêu cầu chờ duyệt
          </span>
        </div>

        {analytics?.refund_requests?.length ? (
          <div className="admin-table-wrap">
            <table className="admin-table">
              <thead>
                <tr>
                  <th>Mã đơn</th>
                  <th>Người dùng</th>
                  <th>Gói / Số tiền</th>
                  <th>Kiểm tra ví</th>
                  <th>Tài khoản nhận hoàn</th>
                  <th>Lý do</th>
                  <th>Trạng thái</th>
                  <th>Thao tác</th>
                </tr>
              </thead>
              <tbody>
                {analytics.refund_requests.map(ref => (
                  <tr key={ref.id}>
                    <td className="admin-mono">{ref.order_code}</td>
                    <td>
                      <div className="admin-cell-main">{ref.user_email || `#${ref.user_id}`}</div>
                      <div className="admin-cell-sub">{formatDateTime(ref.created_at)}</div>
                    </td>
                    <td>
                      <div className="admin-cell-main">{ref.order_title}</div>
                      <div className="admin-cell-sub">
                        {formatVnd(ref.amount_vnd)} · {ref.credits_grant.toLocaleString("vi-VN")} cr
                      </div>
                    </td>
                    <td>
                      <div className="admin-cell-main">
                        Còn {ref.current_credits_balance.toLocaleString("vi-VN")} cr
                      </div>
                      <span className={`admin-badge ${ref.can_full_reclaim ? "ok" : "warn"}`}>
                        {ref.can_full_reclaim
                          ? "Đủ thu hồi"
                          : `Thiếu ${ref.shortfall_credits.toLocaleString("vi-VN")} cr`}
                      </span>
                    </td>
                    <td>
                      {ref.bank_account_no ? (
                        <>
                          <div className="admin-cell-main">
                            {ref.bank_name} · <span className="admin-mono">{ref.bank_account_no}</span>
                          </div>
                          <div className="admin-cell-sub">{ref.bank_account_name}</div>
                        </>
                      ) : (
                        <span className="admin-cell-sub">Hoàn trực tiếp</span>
                      )}
                    </td>
                    <td>
                      <div className="admin-cell-sub">{ref.reason}</div>
                      {ref.admin_note && (
                        <div className="admin-cell-sub">
                          <strong>Admin:</strong> {ref.admin_note}
                        </div>
                      )}
                    </td>
                    <td>
                      <span
                        className={`admin-badge ${
                          ref.status === "approved"
                            ? "ok"
                            : ref.status === "pending"
                              ? "warn"
                              : "lavender"
                        }`}
                      >
                        {ref.status === "approved"
                          ? "Đã hoàn tiền"
                          : ref.status === "pending"
                            ? "Chờ duyệt"
                            : "Đã từ chối"}
                      </span>
                      {ref.refund_tx_ref && (
                        <div className="admin-cell-sub admin-mono">{ref.refund_tx_ref}</div>
                      )}
                    </td>
                    <td>
                      {ref.status === "pending" ? (
                        <div className="admin-row-actions">
                          <button
                            type="button"
                            className="admin-btn admin-btn-sm admin-btn-primary"
                            onClick={() => setRefundModal({ mode: "approve", refund: ref })}
                          >
                            Duyệt &amp; Hoàn
                          </button>
                          <button
                            type="button"
                            className="admin-btn admin-btn-sm"
                            onClick={() => setRefundModal({ mode: "reject", refund: ref })}
                          >
                            Từ chối
                          </button>
                        </div>
                      ) : (
                        <span className="admin-cell-sub">
                          {ref.reviewed_at ? formatDateTime(ref.reviewed_at) : "—"}
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="admin-empty">Chưa có yêu cầu hoàn tiền nào từ người dùng.</div>
        )}
      </section>

      {/* Recent Self-Serve Payment Orders */}
      <section className="admin-card">
        <div className="admin-card-head">
          <div>
            <h2>Đơn thanh toán &amp; Nạp Credit gần đây</h2>
            <p>
              {revenue?.paid_orders ?? 0} đơn thành công · {revenue?.pending_orders ?? 0} chờ chuyển khoản
              {(revenue?.refunded_orders ?? 0) > 0
                ? ` · ${revenue?.refunded_orders} đã hoàn (${formatVnd(revenue?.total_refunded_vnd ?? 0)})`
                : ""}{" "}
              · Doanh thu ròng {formatVnd(revenue?.total_revenue_vnd ?? 0)} (COGS ước tính{" "}
              {formatVnd(revenue?.estimated_cogs_vnd ?? 0)})
            </p>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <button
              type="button"
              className="admin-btn admin-btn-sm"
              disabled={syncingPayosAll}
              onClick={() => void handleSyncAllPayos()}
              title="Kiểm tra trực tiếp trạng thái các đơn Chờ CK / vừa hết hạn với cổng PayOS"
            >
              {syncingPayosAll ? "Đang đồng bộ…" : "Đồng bộ PayOS"}
            </button>
            <span className={`admin-badge ${(revenue?.gross_margin_pct ?? 0) >= 60 ? "ok" : "lavender"}`}>
              {revenue?.gross_margin_pct != null ? `Biên gộp ${revenue.gross_margin_pct}%` : "Unit Economics"}
            </span>
          </div>
        </div>

        {analytics?.recent_orders?.length ? (
          <div className="admin-table-wrap">
            <table className="admin-table">
              <thead>
                <tr>
                  <th>Mã đơn</th>
                  <th>Người dùng</th>
                  <th>Gói / Nạp lẻ</th>
                  <th>Số tiền</th>
                  <th>Credit</th>
                  <th>Cổng</th>
                  <th>Trạng thái</th>
                  <th>Thời gian</th>
                  <th>Thao tác</th>
                </tr>
              </thead>
              <tbody>
                {analytics.recent_orders.slice(0, 15).map(ord => {
                  const matchedPendingRef = (analytics.refund_requests ?? []).find(
                    r => r.order_code === ord.order_code && r.status === "pending",
                  );
                  const userWallet = (analytics.wallets ?? []).find(w => w.user_id === ord.user_id);
                  return (
                    <tr key={ord.order_code}>
                      <td className="admin-mono">{ord.order_code}</td>
                      <td>{ord.user_email || `#${ord.user_id}`}</td>
                      <td>{ord.title}</td>
                      <td className="admin-num">{formatVnd(ord.amount_vnd)}</td>
                      <td className="admin-num">+{ord.credits_grant.toLocaleString("vi-VN")}</td>
                      <td>{ord.provider}</td>
                      <td>
                        <span
                          className={`admin-badge ${
                            ord.status === "paid"
                              ? "ok"
                              : ord.status === "pending"
                                ? "warn"
                                : "lavender"
                          }`}
                        >
                          {ord.status === "paid"
                            ? "Đã thanh toán"
                            : ord.status === "pending"
                              ? "Chờ CK"
                              : ord.status === "refunded"
                                ? "Đã hoàn tiền"
                                : ord.status === "cancelled"
                                  ? "Đã hủy"
                                  : ord.status === "expired"
                                    ? "Hết hạn"
                                    : ord.status}
                        </span>
                      </td>
                      <td>{formatDateTime(ord.paid_at || ord.created_at)}</td>
                      <td>
                        {ord.status === "paid" ? (
                          <button
                            type="button"
                            className="admin-btn admin-btn-sm"
                            onClick={() =>
                              matchedPendingRef
                                ? setRefundModal({ mode: "approve", refund: matchedPendingRef })
                                : setRefundModal({
                                    mode: "direct",
                                    order: ord,
                                    currentBalance: userWallet?.credits_balance ?? 0,
                                  })
                            }
                          >
                            {matchedPendingRef ? "Duyệt hoàn" : "Hoàn tiền"}
                          </button>
                        ) : ord.provider === "payos" && (ord.status === "pending" || ord.status === "expired") ? (
                          <button
                            type="button"
                            className="admin-btn admin-btn-sm"
                            disabled={syncingOrderCode !== null}
                            onClick={() => void handleSyncSinglePayos(ord.order_code)}
                          >
                            {syncingOrderCode === ord.order_code ? "Đang kiểm tra…" : "Kiểm tra PayOS"}
                          </button>
                        ) : (
                          <span className="admin-cell-sub">—</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="admin-empty">Chưa có đơn nạp credit hoặc nâng cấp gói tự phục vụ nào.</div>
        )}
      </section>

      {/* Recent Piano Practice Sessions */}
      <section className="admin-card">
        <div className="admin-card-head">
          <div>
            <h2>Hoạt động luyện tập Piano gần đây</h2>
            <p>
              {practice?.unique_learners ?? 0} học viên · Tổng thời lượng{" "}
              {formatDuration(practice?.total_practice_sec ?? 0)}
            </p>
          </div>
        </div>

        {practice?.recent_sessions?.length ? (
          <div className="admin-table-wrap">
            <table className="admin-table">
              <thead>
                <tr>
                  <th>Học viên</th>
                  <th>Bản nhạc</th>
                  <th>Chế độ</th>
                  <th>Điểm số</th>
                  <th>Đúng nốt / Nhịp</th>
                  <th>Thời lượng</th>
                  <th>Thời gian</th>
                </tr>
              </thead>
              <tbody>
                {practice.recent_sessions.map(s => (
                  <tr key={s.id}>
                    <td>{s.user_email || "Khách"}</td>
                    <td>
                      <span className="admin-cell-title">{s.song_title || s.project_id || "Bài luyện"}</span>
                    </td>
                    <td>
                      <span className="admin-badge lavender">
                        {s.mode === "wait" ? "Chờ đúng phím" : "Giữ nhịp"} · {formatHandLabel(s.practice_hand)}
                      </span>
                    </td>
                    <td className="admin-num">
                      <span className={`admin-badge ${s.score_total >= 80 ? "ok" : s.score_total >= 55 ? "warn" : "danger"}`}>
                        {s.score_total}/100
                      </span>
                    </td>
                    <td className="admin-num">
                      {s.pitch_accuracy}% / {s.timing_accuracy}%
                    </td>
                    <td className="admin-num">{formatDuration(s.duration_sec)}</td>
                    <td className="admin-num">{formatDateTime(s.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="admin-empty">Chưa có phiên luyện tập nào được lưu từ người dùng.</div>
        )}
      </section>

      <AdminRefundModal
        key={refundModalKey}
        modal={refundModal}
        busy={refundBusy}
        onClose={() => setRefundModal(null)}
        onCopyText={(text, label) => void handleCopyText(text, label)}
        onSubmit={handleSubmitRefund}
      />
    </AdminShell>
  );
}

export default AdminOverviewScreen;

