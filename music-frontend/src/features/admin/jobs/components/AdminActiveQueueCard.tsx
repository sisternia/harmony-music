import { getJobStatusMeta, labelBackend, labelJobKind } from "@/components/common";
import type { StudioJob } from "../api";

interface AdminActiveQueueCardProps {
  activeJobs: StudioJob[];
  cancelBusyId: string | null;
  onCancelJob: (jobId: string) => Promise<void>;
}

export function AdminActiveQueueCard({
  activeJobs,
  cancelBusyId,
  onCancelJob,
}: AdminActiveQueueCardProps) {
  return (
    <section className="admin-card">
      <div className="admin-card-head">
        <div>
          <h2>Hàng đợi tác vụ AI đang chạy</h2>
          <p>Tự động cập nhật tiến độ mỗi 2,5 giây khi có tác vụ hoạt động</p>
        </div>
        <span className={`admin-badge ${activeJobs.length > 0 ? "accent" : "ok"}`}>
          {activeJobs.length > 0 ? `${activeJobs.length} tác vụ đang chạy` : "Hàng đợi trống"}
        </span>
      </div>

      {activeJobs.length > 0 ? (
        <div className="admin-queue-list">
          {activeJobs.map(job => {
            const st = getJobStatusMeta(job.state);
            const pct =
              job.progress != null ? Math.round(Math.max(0, Math.min(1, job.progress)) * 100) : null;
            return (
              <div key={job.id} className="admin-queue-row">
                <div className="admin-queue-info">
                  <div className="admin-queue-title">
                    <span>{labelJobKind(job.kind)}</span>
                    <span className={`admin-badge ${st.tone}`}>{st.text}</span>
                    <span className="admin-cell-sub">
                      {labelBackend(job.compute_backend, { technical: true })}
                    </span>
                  </div>
                  <span className="admin-cell-sub">
                    {job.message || "Đang xử lý..."}
                    {job.project ? ` · Dự án ${job.project}` : ""}
                    {pct != null ? ` · ${pct}%` : ""}
                  </span>
                  {pct != null && (
                    <div className="admin-progress-bar">
                      <div className="admin-progress-fill" style={{ width: `${pct}%` }} />
                    </div>
                  )}
                </div>
                <button
                  type="button"
                  className="admin-btn admin-btn-sm admin-btn-danger"
                  disabled={cancelBusyId === job.id}
                  onClick={() => void onCancelJob(job.id)}
                >
                  {cancelBusyId === job.id ? "Đang dừng..." : "Dừng tác vụ"}
                </button>
              </div>
            );
          })}
        </div>
      ) : (
        <div className="admin-empty">Hiện không có tác vụ AI nào đang chờ hoặc đang thực thi.</div>
      )}
    </section>
  );
}

