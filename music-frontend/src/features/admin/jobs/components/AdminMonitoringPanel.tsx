import {
  formatDateTime,
  formatDuration,
  labelBackend,
  labelJobKind,
  type SemanticTone,
} from "@/components/common";
import { StatusBadge } from "@/components/ui/StatusBadge";
import type { AdminMonitoringSnapshot } from "../api";

interface AdminMonitoringPanelProps {
  data: AdminMonitoringSnapshot | undefined;
  loading: boolean;
  busyAlertId: number | null;
  ackAllBusy: boolean;
  testBusy: boolean;
  onAckAlert: (alertId: number) => Promise<void>;
  onAckAll: () => Promise<void>;
  onSendTestAlert: () => Promise<void>;
}

const CATEGORY_LABELS: Record<string, string> = {
  gpu_slow: "GPU chậm bất thường",
  gpu_error_spike: "Lỗi GPU đột biến",
  job_failure: "Lỗi tác vụ AI",
  http_5xx: "Lỗi HTTP 500",
  http_slow: "API phản hồi chậm",
  test: "Kiểm thử cảnh báo",
};

function severityTone(sev: string): SemanticTone {
  if (sev === "critical") return "danger";
  if (sev === "warning") return "warn";
  return "accent";
}

function severityLabel(sev: string): string {
  if (sev === "critical") return "Nghiêm trọng";
  if (sev === "warning") return "Cảnh báo";
  return "Thông tin";
}

function formatUptime(sec: number): string {
  if (!Number.isFinite(sec) || sec <= 0) return "0 giây";
  const hours = Math.floor(sec / 3600);
  const mins = Math.floor((sec % 3600) / 60);
  if (hours >= 24) {
    const days = Math.floor(hours / 24);
    const remH = hours % 24;
    return `${days} ngày ${remH} giờ`;
  }
  if (hours > 0) return `${hours} giờ ${mins} phút`;
  return formatDuration(sec);
}

export function AdminMonitoringPanel({
  data,
  loading,
  busyAlertId,
  ackAllBusy,
  testBusy,
  onAckAlert,
  onAckAll,
  onSendTestAlert,
}: AdminMonitoringPanelProps) {
  const unackTotal = data?.alerts_summary.unacknowledged_total ?? 0;
  const unackCrit = data?.alerts_summary.unacknowledged_critical ?? 0;
  const integrations = data?.integrations;
  const http = data?.http;
  const stalled = data?.stalled_jobs ?? [];
  const alerts = data?.alerts ?? [];

  return (
    <section className="admin-card" aria-label="Giám sát hệ thống và cảnh báo lỗi">
      <div className="admin-card-head">
        <div>
          <h2>Giám sát Runtime, Tracing &amp; Cảnh báo GPU</h2>
          <p>
            Theo dõi độ trễ API, chuẩn log JSON, kết nối Sentry/Logtail/Webhook và tự động phát hiện tác vụ GPU chạy quá ngưỡng SLA.
          </p>
        </div>
        <div className="admin-mon-head-actions">
          <StatusBadge
            tone={unackCrit > 0 ? "danger" : unackTotal > 0 ? "warn" : "ok"}
            dot
          >
            {unackTotal > 0
              ? `${unackTotal} cảnh báo chưa xử lý`
              : "Hệ thống ổn định"}
          </StatusBadge>
          <button
            type="button"
            className="admin-btn admin-btn-sm"
            disabled={testBusy || loading}
            onClick={() => void onSendTestAlert()}
          >
            {testBusy ? "Đang gửi..." : "Gửi cảnh báo thử"}
          </button>
          {unackTotal > 0 && (
            <button
              type="button"
              className="admin-btn admin-btn-sm admin-btn-ok"
              disabled={ackAllBusy}
              onClick={() => void onAckAll()}
            >
              {ackAllBusy ? "Đang xử lý..." : "Xác nhận tất cả"}
            </button>
          )}
        </div>
      </div>

      {integrations && (
        <div className="admin-mon-integrations">
          <StatusBadge tone={integrations.log_format === "json" ? "ok" : "lavender"} size="sm">
            Log: {integrations.log_format.toUpperCase()} ({integrations.log_level})
          </StatusBadge>
          <StatusBadge tone={integrations.sentry_enabled ? "ok" : "muted"} size="sm">
            Sentry: {integrations.sentry_enabled ? "Đang bật" : "Chưa gắn DSN"}
          </StatusBadge>
          <StatusBadge tone={integrations.logtail_enabled ? "ok" : "muted"} size="sm">
            Logtail: {integrations.logtail_enabled ? "Đang bật" : "Tắt"}
          </StatusBadge>
          <StatusBadge tone={integrations.webhook_enabled ? "ok" : "muted"} size="sm">
            Webhook cảnh báo: {integrations.webhook_enabled ? "Đang bật" : "Chưa cấu hình"}
          </StatusBadge>
          <StatusBadge tone="lavender" size="sm">
            Ngưỡng GPU spike: &gt;{integrations.gpu_anomaly_ratio}× TB
          </StatusBadge>
        </div>
      )}

      {http && (
        <div className="admin-mon-metrics-grid">
          <div className="admin-mon-stat">
            <span>Thời gian hoạt động</span>
            <strong>{formatUptime(data?.uptime_sec ?? 0)}</strong>
            <small>{http.total_requests.toLocaleString("vi-VN")} yêu cầu HTTP</small>
          </div>
          <div className="admin-mon-stat">
            <span>Độ trễ API (p50 / p95)</span>
            <strong>
              {http.latency_ms.p50} ms / {http.latency_ms.p95} ms
            </strong>
            <small>Cao nhất {http.latency_ms.max} ms · {http.slow_requests} lượt chậm</small>
          </div>
          <div className="admin-mon-stat">
            <span>Tỷ lệ lỗi 5xx</span>
            <strong>{http.error_rate_pct}%</strong>
            <small>
              2xx: {http.status_2xx} · 4xx: {http.status_4xx} · 5xx: {http.status_5xx}
            </small>
          </div>
          <div className="admin-mon-stat">
            <span>Bất thường GPU</span>
            <strong>{data?.jobs.gpu_anomalies_since_boot ?? 0}</strong>
            <small>
              {data?.jobs.failed_since_boot ?? 0} tác vụ lỗi · chuỗi lỗi: {data?.jobs.consecutive_failures ?? 0}
            </small>
          </div>
        </div>
      )}

      {stalled.length > 0 && (
        <div className="admin-notice error" role="alert">
          <span>
            Phát hiện <strong>{stalled.length} tác vụ GPU</strong> đang chạy vượt ngưỡng SLA:{" "}
            {stalled
              .map(s => `${labelJobKind(s.job_kind)} #${s.job_id} (${formatDuration(s.elapsed_sec)} > ${s.sla_sec}s)`)
              .join("; ")}
          </span>
        </div>
      )}

      {alerts.length > 0 ? (
        <div className="admin-table-wrap">
          <table className="admin-table">
            <thead>
              <tr>
                <th>Mức độ</th>
                <th>Loại &amp; Nội dung</th>
                <th>Ngữ cảnh (Job / Trace)</th>
                <th>Thời điểm</th>
                <th>Trạng thái</th>
              </tr>
            </thead>
            <tbody>
              {alerts.slice(0, 20).map(al => (
                <tr key={al.id} className={al.acknowledged ? "admin-alert-row-ack" : ""}>
                  <td>
                    <StatusBadge tone={severityTone(al.severity)} size="sm" dot>
                      {severityLabel(al.severity)}
                    </StatusBadge>
                  </td>
                  <td>
                    <div className="admin-cell-main">
                      {CATEGORY_LABELS[al.category] ?? al.category} — {al.title}
                    </div>
                    <div className="admin-cell-sub">{al.message}</div>
                  </td>
                  <td>
                    <div className="admin-cell-sub">
                      {al.job_id ? (
                        <>
                          Job <code className="admin-mono">{al.job_id}</code>
                          {al.job_kind ? ` · ${labelJobKind(al.job_kind)}` : ""}
                        </>
                      ) : al.request_id ? (
                        <>
                          Trace <code className="admin-mono">{al.request_id}</code>
                        </>
                      ) : (
                        al.service
                      )}
                    </div>
                    {(al.compute_backend || al.duration_sec != null) && (
                      <div className="admin-cell-sub">
                        {al.compute_backend ? labelBackend(al.compute_backend, { technical: true }) : ""}
                        {al.duration_sec != null
                          ? `${al.compute_backend ? " · " : ""}${formatDuration(al.duration_sec)}${
                              al.expected_max_sec != null ? ` / ngưỡng ${al.expected_max_sec}s` : ""
                            }`
                          : ""}
                      </div>
                    )}
                  </td>
                  <td className="admin-num">{formatDateTime(al.created_at)}</td>
                  <td>
                    {al.acknowledged ? (
                      <div className="admin-cell-sub">
                        Đã xử lý{al.acknowledged_by ? ` · ${al.acknowledged_by}` : ""}
                      </div>
                    ) : (
                      <button
                        type="button"
                        className="admin-btn admin-btn-sm"
                        disabled={busyAlertId === al.id}
                        onClick={() => void onAckAlert(al.id)}
                      >
                        {busyAlertId === al.id ? "Đang lưu..." : "Xác nhận"}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="admin-empty">
          {loading ? "Đang tải dữ liệu giám sát..." : "Chưa có cảnh báo bất thường nào được ghi nhận."}
        </div>
      )}
    </section>
  );
}

