import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";

import { AdminShell, useAdminSession, useAdminToast } from "@/components/admin/AdminShell";
import {
  formatDateTime,
  formatDuration,
  formatUsd,
  getJobStatusMeta,
  labelBackend as labelBackendBase,
  labelJobKind,
} from "@/components/common";
import { jobsApi } from "../api";
import { AdminActiveQueueCard } from "../components/AdminActiveQueueCard";
import { AdminMonitoringPanel } from "../components/AdminMonitoringPanel";
import "../styles/jobs.css";

const labelBackend = (backend: string | null | undefined) =>
  labelBackendBase(backend, { technical: true });

export function AdminJobsScreen({
  navigate,
  onAuth,
}: {
  navigate: (to: string) => void;
  onAuth: () => void;
}) {
  const qc = useQueryClient();
  const { authUser, isAdmin } = useAdminSession();
  const { toast, showToast } = useAdminToast();

  const [jobStatusFilter, setJobStatusFilter] = useState("all");
  const [jobSearch, setJobSearch] = useState("");
  const [cancelBusyId, setCancelBusyId] = useState<string | null>(null);
  const [ackAlertBusyId, setAckAlertBusyId] = useState<number | null>(null);
  const [ackAllBusy, setAckAllBusy] = useState(false);
  const [testAlertBusy, setTestAlertBusy] = useState(false);

  const jobsQuery = useQuery({
    queryKey: ["admin-jobs", authUser?.user_id],
    queryFn: jobsApi.listJobs,
    enabled: isAdmin,
    refetchInterval: q =>
      q.state.data?.some(j => j.state === "queued" || j.state === "running") ? 2500 : false,
    retry: false,
  });

  const analyticsQuery = useQuery({
    queryKey: ["admin-usage", authUser?.user_id],
    queryFn: jobsApi.getAnalytics,
    enabled: isAdmin,
    staleTime: 10_000,
    retry: false,
  });

  const monitoringQuery = useQuery({
    queryKey: ["admin-monitoring", authUser?.user_id],
    queryFn: () => jobsApi.getMonitoring(40),
    enabled: isAdmin,
    refetchInterval: 10_000,
    retry: false,
  });

  const activeJobs = useMemo(
    () => (jobsQuery.data ?? []).filter(j => j.state === "queued" || j.state === "running"),
    [jobsQuery.data],
  );

  const filteredLogs = useMemo(() => {
    const logs = analyticsQuery.data?.recent_logs ?? [];
    const q = jobSearch.trim().toLowerCase();
    return logs.filter(log => {
      if (jobStatusFilter !== "all" && log.status !== jobStatusFilter) return false;
      if (!q) return true;
      return (
        (log.user_email || "").toLowerCase().includes(q) ||
        log.job_kind.toLowerCase().includes(q) ||
        log.project_id.toLowerCase().includes(q) ||
        log.job_id.toLowerCase().includes(q)
      );
    });
  }, [analyticsQuery.data?.recent_logs, jobStatusFilter, jobSearch]);

  const handleCancelJob = async (jobId: string) => {
    setCancelBusyId(jobId);
    try {
      await jobsApi.cancelJob(jobId);
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["admin-jobs"] }),
        qc.invalidateQueries({ queryKey: ["admin-usage"] }),
        qc.invalidateQueries({ queryKey: ["admin-projects"] }),
      ]);
      showToast("Đã gửi yêu cầu dừng tác vụ và hoàn credit tự động.");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Không thể dừng tác vụ.", "error");
    } finally {
      setCancelBusyId(null);
    }
  };

  const handleAckAlert = async (alertId: number) => {
    setAckAlertBusyId(alertId);
    try {
      await jobsApi.ackAlert(alertId);
      await monitoringQuery.refetch();
      showToast(`Đã xác nhận xử lý cảnh báo #${alertId}.`);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Không thể xác nhận cảnh báo.", "error");
    } finally {
      setAckAlertBusyId(null);
    }
  };

  const handleAckAllAlerts = async () => {
    setAckAllBusy(true);
    try {
      const res = await jobsApi.ackAllAlerts();
      await monitoringQuery.refetch();
      showToast(`Đã xác nhận ${res.acknowledged_count} cảnh báo.`);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Không thể xác nhận tất cả cảnh báo.", "error");
    } finally {
      setAckAllBusy(false);
    }
  };

  const handleSendTestAlert = async () => {
    setTestAlertBusy(true);
    try {
      await jobsApi.sendTestAlert();
      await monitoringQuery.refetch();
      showToast("Đã gửi cảnh báo thử nghiệm tới nhật ký & webhook (nếu đã cấu hình).");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Không thể gửi cảnh báo thử nghiệm.", "error");
    } finally {
      setTestAlertBusy(false);
    }
  };

  return (
    <AdminShell
      title="Tác vụ & Nhật ký GPU"
      subtitle="Giám sát hàng đợi xử lý AI trực tiếp, lịch sử tiêu thụ GPU và cảnh báo bất thường runtime."
      navigate={navigate}
      onAuth={onAuth}
      authUser={authUser}
      isAdmin={isAdmin}
      toast={toast}
      onToast={showToast}
      onRefresh={async () => {
        await Promise.all([
          jobsQuery.refetch(),
          analyticsQuery.refetch(),
          monitoringQuery.refetch(),
        ]);
      }}
      errorBanner={
        analyticsQuery.isError
          ? {
              message: `Không thể tải nhật ký GPU từ Cover Studio (:8100): ${
                analyticsQuery.error instanceof Error ? analyticsQuery.error.message : "Lỗi kết nối."
              }`,
              onRetry: () => void analyticsQuery.refetch(),
            }
          : null
      }
    >
      <AdminMonitoringPanel
        data={monitoringQuery.data}
        loading={monitoringQuery.isPending}
        busyAlertId={ackAlertBusyId}
        ackAllBusy={ackAllBusy}
        testBusy={testAlertBusy}
        onAckAlert={handleAckAlert}
        onAckAll={handleAckAllAlerts}
        onSendTestAlert={handleSendTestAlert}
      />

      <AdminActiveQueueCard
        activeJobs={activeJobs}
        cancelBusyId={cancelBusyId}
        onCancelJob={handleCancelJob}
      />

      <section className="admin-card">
        <div className="admin-card-head">
          <div>
            <h2>Nhật ký thực thi GPU gần đây</h2>
            <p>Hiển thị tối đa 100 tác vụ gần nhất kèm chi phí ước tính và hoàn credit</p>
          </div>
        </div>

        <div className="admin-toolbar">
          <div className="admin-toolbar-group">
            <input
              className="admin-input"
              value={jobSearch}
              onChange={e => setJobSearch(e.target.value)}
              placeholder="Lọc theo email, loại tác vụ hoặc mã dự án..."
              aria-label="Tìm trong nhật ký GPU"
            />
            <select
              className="admin-select"
              value={jobStatusFilter}
              onChange={e => setJobStatusFilter(e.target.value)}
              aria-label="Lọc theo trạng thái tác vụ"
            >
              <option value="all">Tất cả trạng thái</option>
              <option value="done">Hoàn tất</option>
              <option value="running">Đang chạy</option>
              <option value="queued">Đang chờ</option>
              <option value="error">Lỗi</option>
              <option value="cancelled">Đã hủy</option>
            </select>
          </div>
          <span className="admin-cell-sub">{filteredLogs.length} bản ghi</span>
        </div>

        {filteredLogs.length ? (
          <div className="admin-table-wrap">
            <table className="admin-table">
              <thead>
                <tr>
                  <th>Thời gian</th>
                  <th>Người dùng</th>
                  <th>Tác vụ</th>
                  <th>Hạ tầng</th>
                  <th>Trạng thái</th>
                  <th>Thời lượng</th>
                  <th>Chi phí</th>
                  <th>Credit</th>
                </tr>
              </thead>
              <tbody>
                {filteredLogs.map(log => {
                  const st = getJobStatusMeta(log.status);
                  return (
                    <tr key={log.job_id}>
                      <td className="admin-num">{formatDateTime(log.created_at)}</td>
                      <td>
                        <div className="admin-cell-main">
                          <span className="admin-cell-title">{log.user_email || "Khách"}</span>
                          {log.project_id && <span className="admin-cell-sub">{log.project_id}</span>}
                        </div>
                      </td>
                      <td>{labelJobKind(log.job_kind)}</td>
                      <td>{labelBackend(log.compute_backend)}</td>
                      <td>
                        <span className={`admin-badge ${st.tone}`}>{st.text}</span>
                        {log.error && (
                          <span className="admin-error-detail" title={log.error}>
                            {log.error}
                          </span>
                        )}
                      </td>
                      <td className="admin-num">{formatDuration(log.duration_sec)}</td>
                      <td className="admin-num">{formatUsd(log.estimated_cost_usd)}</td>
                      <td className="admin-num">
                        {log.credits_refunded > 0
                          ? `Hoàn ${log.credits_refunded}`
                          : log.credits_charged > 0
                            ? `-${log.credits_charged}`
                            : "0"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="admin-empty">Không có nhật ký GPU nào phù hợp với bộ lọc.</div>
        )}
      </section>
    </AdminShell>
  );
}

export default AdminJobsScreen;

