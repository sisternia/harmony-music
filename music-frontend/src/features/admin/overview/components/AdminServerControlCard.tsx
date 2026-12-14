import { useState } from "react";
import { formatDateTime as defaultFormatDateTime } from "@/components/common";
import { StatusBadge } from "@/components/ui/StatusBadge";
import type { ServerStatus } from "../api";

interface AdminServerControlCardProps {
  status: ServerStatus | undefined;
  loading: boolean;
  busy: boolean;
  formatDateTime?: (iso: string | null | undefined) => string;
  onSubmit: (payload: {
    is_closed: boolean;
    message: string;
    estimated_reopen: string;
    cancel_queued_jobs: boolean;
  }) => Promise<void>;
}

const DEFAULT_MSG =
  "Hệ thống Harmony Auralis đang tạm đóng để bảo trì và nâng cấp. Vui lòng quay lại sau!";

export function AdminServerControlCard({
  status,
  loading,
  busy,
  formatDateTime = defaultFormatDateTime,
  onSubmit,
}: AdminServerControlCardProps) {
  const isClosed = Boolean(status?.is_closed);
  const serverVersion = `${status?.updated_at ?? "init"}:${isClosed ? "1" : "0"}`;
  const [draft, setDraft] = useState<{ version: string; message: string; estimatedReopen: string } | null>(null);
  const [cancelQueued, setCancelQueued] = useState(false);
  const [confirmMode, setConfirmMode] = useState<"close" | "open" | null>(null);

  const effectiveMessage =
    draft && draft.version === serverVersion
      ? draft.message
      : (status?.message || DEFAULT_MSG);
  const effectiveReopen =
    draft && draft.version === serverVersion
      ? draft.estimatedReopen
      : (status?.estimated_reopen || "");

  const updateDraft = (patch: Partial<{ message: string; estimatedReopen: string }>) => {
    setDraft({
      version: serverVersion,
      message: patch.message ?? effectiveMessage,
      estimatedReopen: patch.estimatedReopen ?? effectiveReopen,
    });
  };

  const handleConfirmToggle = async (targetClosed: boolean) => {
    await onSubmit({
      is_closed: targetClosed,
      message: effectiveMessage.trim() || DEFAULT_MSG,
      estimated_reopen: effectiveReopen.trim(),
      cancel_queued_jobs: targetClosed ? cancelQueued : false,
    });
    setConfirmMode(null);
    setCancelQueued(false);
    setDraft(null);
  };

  const handleSaveNoticeOnly = async () => {
    await onSubmit({
      is_closed: isClosed,
      message: effectiveMessage.trim() || DEFAULT_MSG,
      estimated_reopen: effectiveReopen.trim(),
      cancel_queued_jobs: false,
    });
    setDraft(null);
  };

  const activeJobsCount = status?.active_jobs_count ?? 0;
  const queuedJobsCount = status?.queued_jobs_count ?? 0;

  return (
    <section
      className={`admin-card admin-server-card ${isClosed ? "is-closed" : "is-open"}`}
      aria-label="Điều khiển đóng mở máy chủ"
    >
      <div className="admin-server-head">
        <div className="admin-server-title-group">
          <div className="admin-server-title-row">
            <h2>Trạng thái máy chủ (Đóng / Mở Server)</h2>
            <StatusBadge tone={isClosed ? "danger" : "ok"} dot>
              {loading && !status
                ? "Đang kiểm tra..."
                : isClosed
                  ? "Đang tạm đóng (Bảo trì)"
                  : "Đang mở hoạt động"}
            </StatusBadge>
          </div>
          <p className="admin-server-desc">
            {isClosed
              ? "Trang giới thiệu (/) và cổng Đăng nhập (/auth) vẫn hiển thị bình thường. Khi bấm mở Studio hoặc đăng nhập bằng tài khoản người dùng thường, hệ thống sẽ hiện màn hình tạm đóng bảo trì; riêng tài khoản Quản trị vẫn vào trang Admin bình thường."
              : "Hệ thống đang phục vụ toàn bộ người dùng bình thường. Khi cần bảo trì, nâng cấp hoặc kiểm tra sự cố, bạn có thể tạm đóng máy chủ ngay tại đây mà không bị tự khóa quyền quản trị."}
          </p>
        </div>

        <div className="admin-server-cta">
          {isClosed ? (
            <button
              type="button"
              className="admin-btn admin-btn-ok"
              disabled={busy || loading}
              onClick={() => setConfirmMode("open")}
            >
              Mở lại server ngay
            </button>
          ) : (
            <button
              type="button"
              className="admin-btn admin-btn-danger"
              disabled={busy || loading}
              onClick={() => setConfirmMode("close")}
            >
              Đóng server (Bảo trì)
            </button>
          )}
        </div>
      </div>

      <div className="admin-server-fields">
        <label className="admin-server-field admin-server-field-wide">
          <span>Thông báo hiển thị cho người dùng khi đóng server</span>
          <textarea
            className="admin-input admin-server-textarea"
            rows={2}
            maxLength={500}
            value={effectiveMessage}
            onChange={e => updateDraft({ message: e.target.value })}
            placeholder={DEFAULT_MSG}
          />
        </label>

        <label className="admin-server-field">
          <span>Thời gian dự kiến mở lại (tùy chọn)</span>
          <input
            type="text"
            className="admin-input"
            maxLength={120}
            value={effectiveReopen}
            onChange={e => updateDraft({ estimatedReopen: e.target.value })}
            placeholder="Ví dụ: 22:00 hôm nay"
          />
        </label>
      </div>

      <div className="admin-server-foot">
        <div className="admin-server-meta">
          <span>
            Tác vụ AI đang xử lý: <strong>{activeJobsCount}</strong>
            {queuedJobsCount > 0 ? ` (${queuedJobsCount} đang chờ)` : ""}
          </span>
          {status?.updated_at && (
            <span>
              Cập nhật gần nhất: <strong>{formatDateTime(status.updated_at)}</strong>
              {status.updated_by ? ` bởi ${status.updated_by}` : ""}
            </span>
          )}
        </div>

        <div className="admin-server-foot-actions">
          {!isClosed && (
            <label className="admin-server-check">
              <input
                type="checkbox"
                checked={cancelQueued}
                onChange={e => setCancelQueued(e.target.checked)}
              />
              <span>Hủy tác vụ đang chờ khi đóng</span>
            </label>
          )}
          {isClosed && (
            <button
              type="button"
              className="admin-btn admin-btn-sm"
              disabled={busy}
              onClick={() => void handleSaveNoticeOnly()}
            >
              {busy ? "Đang lưu..." : "Cập nhật thông báo"}
            </button>
          )}
        </div>
      </div>

      {confirmMode && (
        <div className="admin-server-confirm" role="alertdialog" aria-label="Xác nhận thay đổi trạng thái server">
          <div className="admin-server-confirm-copy">
            <strong>
              {confirmMode === "close"
                ? "Xác nhận tạm đóng server với người dùng?"
                : "Xác nhận mở lại server hoạt động bình thường?"}
            </strong>
            <span>
              {confirmMode === "close"
                ? "Mọi người dùng thường và khách sẽ lập tức thấy trang thông báo bảo trì và không thể gọi API. Quản trị viên vẫn vào được trang quản trị."
                : "Toàn bộ người dùng và khách sẽ truy cập lại Harmony Auralis ngay lập tức."}
            </span>
          </div>
          <div className="admin-server-confirm-btns">
            <button
              type="button"
              className="admin-btn admin-btn-sm"
              disabled={busy}
              onClick={() => setConfirmMode(null)}
            >
              Hủy
            </button>
            <button
              type="button"
              className={`admin-btn admin-btn-sm ${confirmMode === "close" ? "admin-btn-danger" : "admin-btn-ok"}`}
              disabled={busy}
              onClick={() => void handleConfirmToggle(confirmMode === "close")}
            >
              {busy
                ? "Đang áp dụng..."
                : confirmMode === "close"
                  ? "Xác nhận đóng server"
                  : "Xác nhận mở lại server"}
            </button>
          </div>
        </div>
      )}
    </section>
  );
}

