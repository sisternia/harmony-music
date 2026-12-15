import { useState } from "react";
import { formatDateTime } from "@/components/common";
import {
  academyApi,
  type AcademyAssignment,
  type AcademyGradebook,
  type AcademyGradebookCell,
  type AcademyGradebookStudentRow,
} from "../api";

type Props = {
  gradebook: AcademyGradebook;
  onFeedbackSaved: () => void;
  onNotify: (msg: string, isError?: boolean) => void;
};

type SelectedCell = {
  student: AcademyGradebookStudentRow;
  assignment: AcademyAssignment;
  cell: AcademyGradebookCell;
};

export function ClassroomGradebook({ gradebook, onFeedbackSaved, onNotify }: Props) {
  const [selected, setSelected] = useState<SelectedCell | null>(null);
  const [feedbackDraft, setFeedbackDraft] = useState("");
  const [savingFeedback, setSavingFeedback] = useState(false);
  const [exportingCsv, setExportingCsv] = useState(false);

  const openCell = (student: AcademyGradebookStudentRow, assignment: AcademyAssignment, cell: AcademyGradebookCell) => {
    if (cell.status === "not_started") return;
    setSelected({ student, assignment, cell });
    setFeedbackDraft(cell.teacher_feedback || "");
  };

  const handleSaveFeedback = async () => {
    if (!selected || savingFeedback) return;
    const targetSubId = selected.cell.latest_submission_id ?? selected.cell.best_submission_id;
    if (!targetSubId) return;
    setSavingFeedback(true);
    try {
      await academyApi.saveFeedback(targetSubId, feedbackDraft.trim());
      onNotify("Đã lưu nhận xét sư phạm cho học viên.");
      setSelected(null);
      onFeedbackSaved();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Không thể lưu nhận xét.", true);
    } finally {
      setSavingFeedback(false);
    }
  };

  const handleExportCsv = async () => {
    if (exportingCsv) return;
    setExportingCsv(true);
    try {
      await academyApi.downloadGradebookCsv(gradebook.classroom.id, gradebook.classroom.name);
      onNotify("Đã tải xuống báo cáo bảng điểm CSV (UTF-8 cho Excel).");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Không thể xuất tệp CSV.", true);
    } finally {
      setExportingCsv(false);
    }
  };

  const { summary, assignments, students } = gradebook;

  return (
    <div className="ac-section">
      <div className="ac-kpi-strip">
        <div className="ac-kpi-card">
          <span className="ac-kpi-label">Tỷ lệ hoàn thành lớp</span>
          <strong className="ac-kpi-val">{summary.completion_rate}%</strong>
          <span className="ac-kpi-sub">
            {summary.passed_cells}/{summary.total_cells} bài tập đạt mục tiêu
          </span>
        </div>
        <div className="ac-kpi-card">
          <span className="ac-kpi-label">Điểm AI Coach trung bình</span>
          <strong className="ac-kpi-val">{summary.avg_score != null ? `${summary.avg_score}/100` : "—"}</strong>
          <span className="ac-kpi-sub">Tính trên điểm cao nhất từng bài</span>
        </div>
        <div className="ac-kpi-card">
          <span className="ac-kpi-label">Tổng lượt luyện tập</span>
          <strong className="ac-kpi-val">{summary.total_submissions}</strong>
          <span className="ac-kpi-sub">{summary.total_students} học viên đang học</span>
        </div>
        <div className="ac-kpi-card">
          <span className="ac-kpi-label">Tổng thời lượng trên đàn</span>
          <strong className="ac-kpi-val">{summary.total_practice_minutes} phút</strong>
          <span className="ac-kpi-sub">{summary.total_assignments} bài tập đã giao</span>
        </div>
      </div>

      <div className="ac-gradebook-toolbar">
        <span className="ac-section-meta">
          Bấm vào từng ô điểm để xem chi tiết cao độ, lệch nhịp, ô nhịp cần luyện lại và gửi nhận xét cho học viên.
        </span>
        <button
          type="button"
          className="ac-btn ac-btn-sm"
          disabled={exportingCsv}
          onClick={() => void handleExportCsv()}
        >
          {exportingCsv ? "Đang xuất CSV…" : "Xuất báo cáo CSV"}
        </button>
      </div>

      {students.length === 0 ? (
        <div className="ac-empty">
          <h3>Chưa có học viên nào trong lớp</h3>
          <p>
            Hãy chia sẻ mã mời <strong>{gradebook.classroom.invite_code}</strong> cho học viên để bắt đầu theo dõi tiến
            độ luyện tập AI Piano Coach tự động.
          </p>
        </div>
      ) : assignments.length === 0 ? (
        <div className="ac-empty">
          <h3>Chưa có bài tập nào được giao</h3>
          <p>Bấm &ldquo;Giao bài tập&rdquo; để chọn bản phối từ Studio và mở bảng điểm tiến độ cho cả lớp.</p>
        </div>
      ) : (
        <div className="ac-table-wrap">
          <table className="ac-table">
            <thead>
              <tr>
                <th>Học viên</th>
                <th>Hoàn thành</th>
                <th>Điểm TB</th>
                <th>Luyện tập</th>
                {assignments.map(asn => (
                  <th key={asn.id}>
                    <div>{asn.title}</div>
                    <small>
                      Mục tiêu ≥ {asn.target_score}đ · {asn.target_tempo_pct}%
                    </small>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {students.map(row => (
                <tr key={row.student_id}>
                  <td>
                    <span className="ac-stu-name">{row.student_name}</span>
                    <span className="ac-stu-email">{row.student_email}</span>
                  </td>
                  <td>
                    <strong>
                      {row.passed_count}/{row.total_assignments}
                    </strong>{" "}
                    <span className="ac-stu-email">({row.completion_rate}%)</span>
                  </td>
                  <td>
                    <strong>{row.avg_best_score != null ? `${row.avg_best_score}` : "—"}</strong>
                  </td>
                  <td>
                    <div>{row.total_attempts} lượt</div>
                    <span className="ac-stu-email">{row.practice_minutes} phút</span>
                  </td>
                  {row.cells.map(cell => {
                    const asn = assignments.find(a => a.id === cell.assignment_id);
                    if (!asn) return null;
                    if (cell.status === "not_started") {
                      return (
                        <td key={cell.assignment_id}>
                          <span className="ac-cell-btn status-not_started">Chưa tập</span>
                        </td>
                      );
                    }
                    const spd = Math.round((cell.best_speed ?? 1) * 100);
                    return (
                      <td key={cell.assignment_id}>
                        <button
                          type="button"
                          className={`ac-cell-btn status-${cell.status}`}
                          onClick={() => openCell(row, asn, cell)}
                        >
                          <span className="ac-cell-score">
                            {cell.best_score}/100 · {cell.status === "passed" ? "Đạt" : "Đang luyện"}
                          </span>
                          <span className="ac-cell-sub">
                            {spd}% · {cell.attempts} lượt{cell.teacher_feedback ? " · Đã nhận xét" : ""}
                          </span>
                        </button>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {selected && (
        <div
          className="ac-modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="Chi tiết bài nộp AI Piano Coach"
          onClick={() => { if (!savingFeedback) setSelected(null); }}
        >
          <div className="ac-modal" onClick={e => e.stopPropagation()}>
            <div className="ac-modal-head">
              <div>
                <span className="ac-eyebrow">CHI TIẾT TIẾN ĐỘ AI PIANO COACH</span>
                <h3>{selected.student.student_name}</h3>
              </div>
              <button
                type="button"
                className="ac-modal-close"
                disabled={savingFeedback}
                onClick={() => setSelected(null)}
                aria-label="Đóng"
              >
                ×
              </button>
            </div>

            <div className="ac-modal-body">
              <div className="ac-tags-row">
                <span className="ac-pill">{selected.assignment.title}</span>
                <span className={`ac-pill ${selected.cell.status === "passed" ? "ac-pill-ok" : "ac-pill-warn"}`}>
                  {selected.cell.status === "passed" ? "Đạt mục tiêu" : "Chưa đạt mục tiêu"}
                </span>
                {selected.cell.last_submitted_at && (
                  <span className="ac-pill">Nộp gần nhất: {formatDateTime(selected.cell.last_submitted_at)}</span>
                )}
              </div>

              <div className="ac-detail-kpis">
                <div className="ac-detail-kpi">
                  <b>{selected.cell.best_score}/100</b>
                  <span>Điểm cao nhất</span>
                </div>
                <div className="ac-detail-kpi">
                  <b>{selected.cell.best_pitch_accuracy ?? 0}%</b>
                  <span>Độ chuẩn nốt</span>
                </div>
                <div className="ac-detail-kpi">
                  <b>{Math.round((selected.cell.best_speed ?? 1) * 100)}%</b>
                  <span>Tốc độ đàn</span>
                </div>
                <div className="ac-detail-kpi">
                  <b>{selected.cell.avg_timing_ms != null ? `${Math.round(selected.cell.avg_timing_ms)}ms` : "—"}</b>
                  <span>Lệch nhịp TB</span>
                </div>
              </div>

              {selected.cell.weak_spots.length > 0 && (
                <div className="ac-field">
                  <label>Đoạn nhạc học viên hay vấp ({selected.cell.weak_spots.length} đoạn)</label>
                  <div className="ac-weak-list">
                    {selected.cell.weak_spots.map((spot, idx) => (
                      <span key={`${spot.start}-${idx}`} className="ac-pill ac-pill-warn">
                        Đoạn {spot.label} · {spot.misses} lỗi
                      </span>
                    ))}
                  </div>
                </div>
              )}

              <div className="ac-field">
                <label htmlFor="ac-teacher-fb">Nhận xét sư phạm gửi học viên</label>
                <textarea
                  id="ac-teacher-fb"
                  className="ac-textarea"
                  value={feedbackDraft}
                  onChange={e => setFeedbackDraft(e.target.value)}
                  placeholder="VD: Giữ cổ tay thả lỏng ở đoạn điệp khúc, tập riêng tay trái ở 75% tốc độ trước khi ghép 2 tay..."
                  maxLength={1000}
                />
                <small>Nhận xét sẽ hiển thị trực tiếp ngay dưới bài tập trong giao diện của học viên.</small>
              </div>
            </div>

            <div className="ac-modal-foot">
              <button type="button" className="ac-btn" disabled={savingFeedback} onClick={() => setSelected(null)}>
                Đóng
              </button>
              <button
                type="button"
                className="ac-btn ac-btn-primary"
                disabled={savingFeedback}
                onClick={() => void handleSaveFeedback()}
              >
                {savingFeedback ? "Đang lưu…" : "Lưu nhận xét"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

