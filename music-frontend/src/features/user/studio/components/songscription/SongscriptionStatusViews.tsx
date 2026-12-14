import type { SongscriptionItem } from "../../api";
import { PIPELINE_STAGES, STAGE_LABELS, resolveStageIndex } from "../../utils/lyricsUtils";

interface SongscriptionStatusViewsProps {
  isLoading: boolean;
  errorMessage?: string;
  activeItem: SongscriptionItem | null;
  onBackToLibrary: () => void;
  onCancelJob: (jobId: string, sessionId: string) => Promise<void>;
  onRetry: (sessionId: string) => void;
}

export function SongscriptionStatusViews({
  isLoading,
  errorMessage,
  activeItem,
  onBackToLibrary,
  onCancelJob,
  onRetry,
}: SongscriptionStatusViewsProps) {
  if (isLoading && !activeItem) {
    return (
      <div className="songscription-empty">
        <span className="songscription-pulse" aria-hidden="true" />
        <h2>Đang tải phiên Songscription…</h2>
        <p>Đang nạp dữ liệu lời bài hát và trục thời gian đã lưu.</p>
      </div>
    );
  }

  if (!activeItem) {
    return (
      <div className="songscription-error-card" role="alert">
        <h2>Không tìm thấy phiên Songscription</h2>
        <p>{errorMessage || "Phiên này có thể đã bị xóa hoặc đường dẫn không tồn tại."}</p>
        <button type="button" className="ss-secondary-btn" onClick={onBackToLibrary}>
          ← Quay lại thư viện Songscription
        </button>
      </div>
    );
  }

  if (activeItem.state === "queued" || activeItem.state === "running") {
    const stageIdx = resolveStageIndex(activeItem.message, activeItem.progress);
    const stageLabel = activeItem.message
      ? STAGE_LABELS[activeItem.message] ?? activeItem.message
      : activeItem.state === "queued"
        ? "Đang chờ trong hàng đợi GPU…"
        : "Đang xử lý…";

    return (
      <div className="songscription-running-card" aria-busy="true">
        <div className="songscription-running-head">
          <span className="songscription-pulse" aria-hidden="true" />
          <div>
            <h2>{activeItem.title}</h2>
            <p>{stageLabel}</p>
          </div>
          {activeItem.job && (
            <button
              type="button"
              className="songscription-stop-btn"
              onClick={() => void onCancelJob(activeItem.job!, activeItem.id)}
            >
              ■ Dừng
            </button>
          )}
        </div>

        <div className="songscription-progress-track">
          <div
            className={`songscription-progress-fill ${activeItem.progress == null ? "indeterminate" : ""}`}
            style={
              activeItem.progress != null
                ? { width: `${Math.max(4, Math.round(activeItem.progress * 100))}%` }
                : undefined
            }
          />
        </div>

        <div className="songscription-stage-steps">
          {PIPELINE_STAGES.slice(0, 5).map((st, idx) => (
            <span
              key={st.key}
              className={`songscription-step-pill ${idx < stageIdx ? "done" : idx === stageIdx ? "current" : ""}`}
            >
              {idx < stageIdx ? "✓ " : ""}
              {st.short}
            </span>
          ))}
        </div>

        {activeItem.log && activeItem.log.length > 0 && (
          <details className="songscription-log" open>
            <summary>Nhật ký xử lý trực tiếp ({activeItem.log.length})</summary>
            <pre>{activeItem.log.join("\n")}</pre>
          </details>
        )}
      </div>
    );
  }

  return (
    <div className="songscription-empty songscription-error-box" role="alert">
      <h2>{activeItem.state === "cancelled" ? "Tác vụ đã dừng" : "Không thể hoàn tất trích xuất lời"}</h2>
      <p>{activeItem.error || "Đã xảy ra lỗi trong quá trình xử lý âm thanh."}</p>
      <div className="songscription-error-actions">
        <button
          type="button"
          className="upload-submit"
          onClick={() => onRetry(activeItem.id)}
        >
          ↻ Thử lại ngay
        </button>
      </div>
    </div>
  );
}

