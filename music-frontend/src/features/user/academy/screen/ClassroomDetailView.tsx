import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { formatDateOnly, formatDateTime } from "@/components/common";
import { ConfirmModal } from "@/components/ui/ConfirmModal";
import { loadAuthSession } from "../../../auth/api";
import { requestPianoPractice } from "../../piano/utils/projectMidiSong";
import type { ProjectSummary } from "../../studio/api";
import {
  ACADEMY_HAND_SIZE_LABELS,
  ACADEMY_LEVEL_LABELS,
  ACADEMY_PRACTICE_HAND_LABELS,
  academyApi,
  type AcademyAssignment,
  type AcademyStudent,
} from "../api";
import { ClassroomGradebook } from "../components/ClassroomGradebook";
import { CreateAssignmentModal } from "../components/CreateAssignmentModal";

type Props = {
  classroomId: number;
  projects: ProjectSummary[];
  navigate: (to: string) => void;
};

type DetailTab = "assignments" | "gradebook" | "students";

export function ClassroomDetailView({ classroomId, projects, navigate }: Props) {
  const qc = useQueryClient();
  const auth = loadAuthSession();
  const [tab, setTab] = useState<DetailTab>("assignments");
  const [createAssignOpen, setCreateAssignOpen] = useState(false);
  const [notice, setNotice] = useState<{ text: string; isError?: boolean } | null>(null);
  const [busyAction, setBusyAction] = useState(false);
  const [deleteClassConfirm, setDeleteClassConfirm] = useState(false);
  const [leaveClassConfirm, setLeaveClassConfirm] = useState(false);
  const [deleteAssignTarget, setDeleteAssignTarget] = useState<AcademyAssignment | null>(null);
  const [removeStudentTarget, setRemoveStudentTarget] = useState<AcademyStudent | null>(null);

  const notify = (text: string, isError = false) => {
    setNotice({ text, isError });
  };

  const detailQuery = useQuery({
    queryKey: ["academy-classroom", classroomId],
    queryFn: () => academyApi.classroomDetail(classroomId),
    retry: false,
  });

  const isTeacher = detailQuery.data?.role === "teacher";

  const gradebookQuery = useQuery({
    queryKey: ["academy-gradebook", classroomId],
    queryFn: () => academyApi.gradebook(classroomId),
    enabled: Boolean(isTeacher && tab === "gradebook"),
    retry: false,
  });

  const refreshClassroom = async () => {
    await Promise.all([
      qc.invalidateQueries({ queryKey: ["academy-classroom", classroomId] }),
      qc.invalidateQueries({ queryKey: ["academy-gradebook", classroomId] }),
      qc.invalidateQueries({ queryKey: ["academy-overview"] }),
    ]);
  };

  const copyInviteCode = async (code: string) => {
    try {
      await navigator.clipboard.writeText(code);
      notify(`Đã sao chép mã mời lớp học: ${code}`);
    } catch {
      notify(`Mã mời lớp học: ${code}`);
    }
  };

  const copyInviteLink = async (code: string) => {
    const link = `${window.location.origin}/academy?join=${encodeURIComponent(code)}`;
    try {
      await navigator.clipboard.writeText(link);
      notify("Đã sao chép đường link mời học viên vào lớp.");
    } catch {
      notify(`Link mời lớp học: ${link}`);
    }
  };

  const handleRegenerateInvite = async () => {
    if (busyAction) return;
    setBusyAction(true);
    try {
      const res = await academyApi.patchClassroom(classroomId, { regenerate_invite: true });
      await refreshClassroom();
      notify(`Đã tạo mã mời mới: ${res.classroom.invite_code}. Mã cũ không còn hiệu lực.`);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Không thể đổi mã mời.", true);
    } finally {
      setBusyAction(false);
    }
  };

  const handleDeleteClassroom = async () => {
    if (busyAction) return;
    setBusyAction(true);
    try {
      await academyApi.deleteClassroom(classroomId);
      await qc.invalidateQueries({ queryKey: ["academy-overview"] });
      setDeleteClassConfirm(false);
      navigate("/academy");
    } catch (err) {
      notify(err instanceof Error ? err.message : "Không thể xóa lớp học.", true);
    } finally {
      setBusyAction(false);
    }
  };

  const handleLeaveClassroom = async () => {
    if (busyAction || !auth?.user_id) return;
    setBusyAction(true);
    try {
      await academyApi.removeStudent(classroomId, auth.user_id);
      await qc.invalidateQueries({ queryKey: ["academy-overview"] });
      setLeaveClassConfirm(false);
      navigate("/academy");
    } catch (err) {
      notify(err instanceof Error ? err.message : "Không thể rời lớp học.", true);
    } finally {
      setBusyAction(false);
    }
  };

  const handleDeleteAssignment = async () => {
    if (!deleteAssignTarget || busyAction) return;
    setBusyAction(true);
    try {
      await academyApi.deleteAssignment(deleteAssignTarget.id);
      setDeleteAssignTarget(null);
      await refreshClassroom();
      notify("Đã xóa bài tập khỏi lớp học.");
    } catch (err) {
      notify(err instanceof Error ? err.message : "Không thể xóa bài tập.", true);
    } finally {
      setBusyAction(false);
    }
  };

  const handleRemoveStudent = async () => {
    if (!removeStudentTarget || busyAction) return;
    setBusyAction(true);
    try {
      await academyApi.removeStudent(classroomId, removeStudentTarget.student_id);
      setRemoveStudentTarget(null);
      await refreshClassroom();
      notify(`Đã gỡ học viên ${removeStudentTarget.student_name} khỏi lớp.`);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Không thể gỡ học viên.", true);
    } finally {
      setBusyAction(false);
    }
  };

  const openAssignmentOnPiano = (assignment: AcademyAssignment) => {
    requestPianoPractice({ assignmentId: assignment.id });
    navigate(`/piano?assignment=${assignment.id}`);
  };

  if (detailQuery.isLoading) {
    return (
      <div className="ac-page">
        <button type="button" className="ac-back-link" onClick={() => navigate("/academy")}>
          ← Tất cả lớp học
        </button>
        <div className="ac-empty">
          <h3>Đang tải thông tin lớp học…</h3>
        </div>
      </div>
    );
  }

  if (detailQuery.isError || !detailQuery.data) {
    const errMsg = detailQuery.error instanceof Error ? detailQuery.error.message : "Không thể truy cập lớp học này.";
    return (
      <div className="ac-page">
        <button type="button" className="ac-back-link" onClick={() => navigate("/academy")}>
          ← Quay lại danh sách lớp học
        </button>
        <div className="ac-empty">
          <h3>Không thể mở lớp học</h3>
          <p>{errMsg}</p>
          <button type="button" className="ac-btn ac-btn-primary" onClick={() => navigate("/academy")}>
            Về trang Lớp học
          </button>
        </div>
      </div>
    );
  }

  const { classroom, students, assignments } = detailQuery.data;

  return (
    <div className="ac-page">
      <header className="ac-header">
        <div className="ac-header-copy">
          <button type="button" className="ac-back-link" onClick={() => navigate("/academy")}>
            ← Tất cả lớp học
          </button>
          <div className="ac-tags-row">
            <span className="ac-pill ac-pill-accent">
              {ACADEMY_LEVEL_LABELS[classroom.level_tag] ?? classroom.level_tag}
            </span>
            <span className="ac-pill">Giáo viên: {classroom.teacher_name}</span>
            <span className="ac-pill">{isTeacher ? "Quyền giáo viên" : "Học viên"}</span>
          </div>
          <h1 className="ac-title">{classroom.name}</h1>
          {classroom.description && <p className="ac-subtitle">{classroom.description}</p>}
        </div>

        <div className="ac-header-actions">
          {isTeacher ? (
            <>
              <button
                type="button"
                className="ac-btn ac-btn-primary"
                onClick={() => setCreateAssignOpen(true)}
              >
                + Giao bài tập
              </button>
              <button
                type="button"
                className="ac-btn ac-btn-danger"
                onClick={() => setDeleteClassConfirm(true)}
              >
                Xóa lớp
              </button>
            </>
          ) : (
            <button
              type="button"
              className="ac-btn"
              onClick={() => setLeaveClassConfirm(true)}
            >
              Rời lớp học
            </button>
          )}
        </div>
      </header>

      {notice && (
        <div className={`ac-toast ${notice.isError ? "is-error" : ""}`} role="status">
          <span>{notice.text}</span>
          <button
            type="button"
            className="ac-btn ac-btn-ghost ac-btn-sm"
            onClick={() => setNotice(null)}
            aria-label="Ẩn thông báo"
          >
            ×
          </button>
        </div>
      )}

      {isTeacher && (
        <div className="ac-invite-bar">
          <div className="ac-invite-bar-left">
            <span className="ac-section-meta">Mã mời học viên (tham gia miễn phí):</span>
            <span className="ac-invite-code">{classroom.invite_code}</span>
          </div>
          <div className="ac-invite-bar-actions">
            <button
              type="button"
              className="ac-btn ac-btn-sm"
              onClick={() => void copyInviteCode(classroom.invite_code)}
            >
              Sao chép mã
            </button>
            <button
              type="button"
              className="ac-btn ac-btn-sm"
              onClick={() => void copyInviteLink(classroom.invite_code)}
            >
              Sao chép link mời
            </button>
            <button
              type="button"
              className="ac-btn ac-btn-ghost ac-btn-sm"
              disabled={busyAction}
              onClick={() => void handleRegenerateInvite()}
            >
              Đổi mã mời
            </button>
          </div>
        </div>
      )}

      <nav className="ac-tabs" role="tablist" aria-label="Các mục trong lớp học">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "assignments"}
          className={`ac-tab ${tab === "assignments" ? "active" : ""}`}
          onClick={() => setTab("assignments")}
        >
          Bài tập &amp; Bản phối
          <span className="ac-tab-count">{assignments.length}</span>
        </button>

        {isTeacher && (
          <button
            type="button"
            role="tab"
            aria-selected={tab === "gradebook"}
            className={`ac-tab ${tab === "gradebook" ? "active" : ""}`}
            onClick={() => setTab("gradebook")}
          >
            Bảng điểm AI Coach
          </button>
        )}

        <button
          type="button"
          role="tab"
          aria-selected={tab === "students"}
          className={`ac-tab ${tab === "students" ? "active" : ""}`}
          onClick={() => setTab("students")}
        >
          Học viên
          <span className="ac-tab-count">{students.length}</span>
        </button>
      </nav>

      {tab === "assignments" && (
        <section className="ac-section">
          {assignments.length === 0 ? (
            <div className="ac-empty">
              <h3>Chưa có bài tập nào trong lớp</h3>
              <p>
                {isTeacher
                  ? "Chọn một bản phối đã hoàn tất từ Studio để giao cho lớp học. Học viên mở ra sẽ có sẵn phổ nhạc đánh số ngón và AI Piano Coach tự động chấm điểm."
                  : "Giáo viên chưa giao bài tập nào cho lớp này. Khi có bài mới, bạn sẽ thấy ngay tại đây."}
              </p>
              {isTeacher && (
                <button
                  type="button"
                  className="ac-btn ac-btn-primary"
                  onClick={() => setCreateAssignOpen(true)}
                >
                  + Giao bài tập đầu tiên
                </button>
              )}
            </div>
          ) : (
            <div className="ac-assignment-list">
              {assignments.map(asn => {
                const prog = asn.my_progress;
                const stats = asn.stats;
                return (
                  <article key={asn.id} className="ac-assignment-card">
                    <div className="ac-assignment-main">
                      <div className="ac-assignment-title-row">
                        <h3 className="ac-assignment-title">{asn.title}</h3>
                        {prog && (
                          <span
                            className={`ac-pill ${
                              prog.passed ? "ac-pill-ok" : prog.attempts > 0 ? "ac-pill-warn" : ""
                            }`}
                          >
                            {prog.passed
                              ? `Đạt yêu cầu · ${prog.best_score}/100`
                              : prog.attempts > 0
                                ? `Đang luyện · Cao nhất ${prog.best_score}/100`
                                : "Chưa tập"}
                          </span>
                        )}
                      </div>

                      <div className="ac-tags-row">
                        {asn.difficulty_level && (
                          <span className="ac-pill ac-pill-lavender">
                            {ACADEMY_LEVEL_LABELS[asn.difficulty_level] ?? asn.difficulty_level}
                          </span>
                        )}
                        <span className="ac-pill">
                          {ACADEMY_HAND_SIZE_LABELS[asn.hand_size] ?? asn.hand_size}
                          {asn.include_fingering ? " · Số ngón 1–5" : ""}
                        </span>
                        <span className="ac-pill">{ACADEMY_PRACTICE_HAND_LABELS[asn.practice_hand]}</span>
                        <span className="ac-pill ac-pill-accent">
                          Mục tiêu ≥ {asn.target_score}đ · {asn.target_tempo_pct}% tốc độ
                        </span>
                        {asn.due_at && <span className="ac-pill">Hạn nộp: {asn.due_at}</span>}
                      </div>

                      {asn.instructions && (
                        <p className="ac-assignment-instructions">{asn.instructions}</p>
                      )}

                      {prog?.teacher_feedback && (
                        <div className="ac-feedback-box">
                          <strong>Nhận xét của giáo viên:</strong> {prog.teacher_feedback}
                          {prog.teacher_feedback_at ? ` (${formatDateTime(prog.teacher_feedback_at)})` : ""}
                        </div>
                      )}
                    </div>

                    <div className="ac-assignment-side">
                      <button
                        type="button"
                        className="ac-btn ac-btn-primary"
                        onClick={() => openAssignmentOnPiano(asn)}
                      >
                        Luyện tập trên Piano 88 phím →
                      </button>

                      {isTeacher && stats && (
                        <div className="ac-progress-mini">
                          <b>
                            {stats.passed_students}/{stats.total_students}
                          </b>{" "}
                          học viên đạt · {stats.total_attempts} lượt luyện
                          {stats.avg_score != null ? ` · TB ${stats.avg_score}/100` : ""}
                        </div>
                      )}

                      {!isTeacher && prog && prog.attempts > 0 && (
                        <div className="ac-progress-mini">
                          Đã luyện <b>{prog.attempts}</b> lượt · Tốc độ tốt nhất{" "}
                          <b>{Math.round((prog.best_speed ?? 1) * 100)}%</b>
                        </div>
                      )}

                      {isTeacher && (
                        <button
                          type="button"
                          className="ac-btn ac-btn-ghost ac-btn-sm"
                          onClick={() => setDeleteAssignTarget(asn)}
                        >
                          Xóa bài tập
                        </button>
                      )}
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>
      )}

      {tab === "gradebook" && isTeacher && (
        gradebookQuery.isLoading ? (
          <div className="ac-empty">
            <h3>Đang tổng hợp bảng điểm AI Piano Coach…</h3>
          </div>
        ) : gradebookQuery.data ? (
          <ClassroomGradebook
            gradebook={gradebookQuery.data}
            onFeedbackSaved={() => void refreshClassroom()}
            onNotify={notify}
          />
        ) : (
          <div className="ac-empty">
            <h3>Không tải được bảng điểm</h3>
            <p>
              {gradebookQuery.error instanceof Error
                ? gradebookQuery.error.message
                : "Hãy thử tải lại trang."}
            </p>
          </div>
        )
      )}

      {tab === "students" && (
        <section className="ac-section">
          <div className="ac-section-head">
            <h2 className="ac-section-title">Danh sách học viên ({students.length})</h2>
            <span className="ac-section-meta">
              Học viên tham gia bằng mã mời {classroom.invite_code} được luyện bài miễn phí.
            </span>
          </div>

          {students.length === 0 ? (
            <div className="ac-empty">
              <h3>Lớp học chưa có học viên nào</h3>
              <p>
                Gửi mã mời <strong>{classroom.invite_code}</strong> hoặc đường link mời để học viên tham gia lớp.
              </p>
            </div>
          ) : (
            <div className="ac-roster-list">
              {students.map(stu => (
                <div key={stu.id} className="ac-roster-row">
                  <div className="ac-roster-person">
                    <span className="ac-avatar">
                      {(stu.student_name || stu.student_email || "H").trim()[0].toUpperCase()}
                    </span>
                    <div>
                      <span className="ac-stu-name">{stu.student_name}</span>
                      <span className="ac-stu-email">
                        {stu.student_email} · Tham gia {formatDateOnly(stu.joined_at)}
                      </span>
                    </div>
                  </div>
                  {isTeacher && (
                    <button
                      type="button"
                      className="ac-btn ac-btn-ghost ac-btn-sm"
                      onClick={() => setRemoveStudentTarget(stu)}
                    >
                      Gỡ khỏi lớp
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      {createAssignOpen && (
        <CreateAssignmentModal
          classroomId={classroomId}
          projects={projects}
          onClose={() => setCreateAssignOpen(false)}
          onCreated={asn => {
            setCreateAssignOpen(false);
            void refreshClassroom();
            notify(`Đã giao bài tập "${asn.title}" cho cả lớp.`);
          }}
        />
      )}

      <ConfirmModal
        open={deleteClassConfirm}
        tone="danger"
        title="Xóa lớp học này?"
        message={`Toàn bộ danh sách học viên, bài tập đã giao và bảng điểm AI Coach trong lớp "${classroom.name}" sẽ bị xóa vĩnh viễn.`}
        confirmLabel="Xóa lớp học"
        busy={busyAction}
        onClose={() => setDeleteClassConfirm(false)}
        onConfirm={() => void handleDeleteClassroom()}
      />

      <ConfirmModal
        open={leaveClassConfirm}
        tone="danger"
        title="Rời khỏi lớp học?"
        message={`Bạn sẽ không còn nhìn thấy bài tập của lớp "${classroom.name}". Bạn luôn có thể tham gia lại bằng mã mời sau này.`}
        confirmLabel="Rời lớp"
        busy={busyAction}
        onClose={() => setLeaveClassConfirm(false)}
        onConfirm={() => void handleLeaveClassroom()}
      />

      <ConfirmModal
        open={Boolean(deleteAssignTarget)}
        tone="danger"
        title="Xóa bài tập?"
        message={`Xóa bài tập "${deleteAssignTarget?.title ?? ""}" và toàn bộ lượt nộp điểm liên quan?`}
        confirmLabel="Xóa bài tập"
        busy={busyAction}
        onClose={() => setDeleteAssignTarget(null)}
        onConfirm={() => void handleDeleteAssignment()}
      />

      <ConfirmModal
        open={Boolean(removeStudentTarget)}
        tone="danger"
        title="Gỡ học viên khỏi lớp?"
        message={`Gỡ "${removeStudentTarget?.student_name ?? ""}" khỏi danh sách lớp học này?`}
        confirmLabel="Gỡ học viên"
        busy={busyAction}
        onClose={() => setRemoveStudentTarget(null)}
        onConfirm={() => void handleRemoveStudent()}
      />
    </div>
  );
}

