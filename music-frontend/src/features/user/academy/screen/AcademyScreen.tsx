import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { loadAuthSession } from "../../../auth/api";
import type { ProjectSummary } from "../../studio/api";
import { ACADEMY_LEVEL_LABELS, academyApi, type AcademyClassroom } from "../api";
import { CreateClassroomModal } from "../components/CreateClassroomModal";
import { JoinClassroomModal } from "../components/JoinClassroomModal";
import { ClassroomDetailView } from "./ClassroomDetailView";
import "../styles/academy.css";

type Props = {
  path: string;
  projects: ProjectSummary[];
  navigate: (to: string) => void;
  onAuth: () => void;
};

function readInitialJoinCode(): string {
  if (typeof window === "undefined") return "";
  try {
    const params = new URLSearchParams(window.location.search);
    return (params.get("join") || "").trim().toUpperCase();
  } catch {
    return "";
  }
}

export function AcademyScreen({ path, projects, navigate, onAuth }: Props) {
  const qc = useQueryClient();
  const auth = loadAuthSession();
  const initialJoin = readInitialJoinCode();
  const [createOpen, setCreateOpen] = useState(false);
  const [joinOpen, setJoinOpen] = useState(() => Boolean(initialJoin));
  const [joinSeedCode, setJoinSeedCode] = useState(() => initialJoin);
  const [notice, setNotice] = useState<string>("");

  const detailMatch = path.match(/^\/academy\/(\d+)\/?$/);
  const detailId = detailMatch ? Number(detailMatch[1]) : null;

  const overviewQuery = useQuery({
    queryKey: ["academy-overview", auth?.user_id ?? "guest"],
    queryFn: academyApi.overview,
    enabled: Boolean(auth?.access) && detailId === null,
    retry: false,
  });

  if (!auth?.access) {
    return (
      <div className="ac-page">
        <header className="ac-header">
          <div className="ac-header-copy">
            <span className="ac-eyebrow">HARMONY AURALIS · HỌC VIỆN &amp; LỚP HỌC PIANO</span>
            <h1 className="ac-title">Lớp học Piano tương tác cùng AI Coach</h1>
            <p className="ac-subtitle">
              Giáo viên giao bản phối đánh số ngón theo cỡ bàn tay, học viên luyện đàn trực tuyến và bảng điểm tiến độ
              tự động cập nhật sau mỗi lượt tập.
            </p>
          </div>
        </header>
        <div className="ac-empty">
          <h3>Đăng nhập để tham gia hoặc quản lý lớp học</h3>
          <p>
            Học viên chỉ cần tài khoản miễn phí để nhập mã mời từ giáo viên và luyện tập đầy đủ các bài tập AI Piano
            Coach.
          </p>
          <button type="button" className="ac-btn ac-btn-primary" onClick={onAuth}>
            Đăng nhập / Tạo tài khoản
          </button>
        </div>
      </div>
    );
  }

  if (detailId !== null) {
    return <ClassroomDetailView classroomId={detailId} projects={projects} navigate={navigate} />;
  }

  const data = overviewQuery.data;
  const canCreate = Boolean(data?.can_create_classroom);
  const teaching: AcademyClassroom[] = data?.teaching ?? [];
  const enrolled: AcademyClassroom[] = data?.enrolled ?? [];

  return (
    <div className="ac-page">
      <header className="ac-header">
        <div className="ac-header-copy">
          <span className="ac-eyebrow">HARMONY AURALIS · HỌC VIỆN &amp; LỚP HỌC PIANO</span>
          <h1 className="ac-title">Lớp học &amp; Bảng tiến độ AI Coach</h1>
          <p className="ac-subtitle">
            Giao bản phối 4 trình độ kèm đánh số ngón 1–5 cho cả lớp, theo dõi độ chuẩn nốt, độ đều nhịp và gửi nhận
            xét sư phạm trực tiếp cho từng học viên.
          </p>
        </div>

        <div className="ac-header-actions">
          <button
            type="button"
            className="ac-btn"
            onClick={() => {
              setJoinSeedCode("");
              setJoinOpen(true);
            }}
          >
            Tham gia lớp bằng mã
          </button>
          {canCreate ? (
            <button
              type="button"
              className="ac-btn ac-btn-primary"
              onClick={() => setCreateOpen(true)}
            >
              + Tạo lớp học mới
            </button>
          ) : (
            <button
              type="button"
              className="ac-btn ac-btn-primary"
              onClick={() => navigate("/profile?tab=billing&sku=academy_monthly")}
            >
              Nâng cấp gói Học viện
            </button>
          )}
        </div>
      </header>

      {notice && (
        <div className="ac-toast" role="status">
          <span>{notice}</span>
          <button
            type="button"
            className="ac-btn ac-btn-ghost ac-btn-sm"
            onClick={() => setNotice("")}
            aria-label="Đóng thông báo"
          >
            ×
          </button>
        </div>
      )}

      {!overviewQuery.isLoading && !canCreate && (
        <div className="ac-upgrade-banner">
          <div className="ac-upgrade-copy">
            <strong>Bạn là giáo viên hoặc trung tâm âm nhạc?</strong>
            <p>
              Gói <b>Học viện (Academy)</b> mở khóa quản lý tới 20 lớp học (100 học viên/lớp), giao bản phối 4 trình độ
              kèm đánh số ngón tự động, bảng điểm tiến độ AI Piano Coach và xuất báo cáo Excel/CSV. Học viên tham gia
              lớp bằng mã mời hoàn toàn miễn phí.
            </p>
          </div>
          <button
            type="button"
            className="ac-btn ac-btn-primary"
            onClick={() => navigate("/profile?tab=billing&sku=academy_monthly")}
          >
            Xem gói Học viện →
          </button>
        </div>
      )}

      {overviewQuery.isLoading ? (
        <div className="ac-empty">
          <h3>Đang tải danh sách lớp học…</h3>
        </div>
      ) : overviewQuery.isError ? (
        <div className="ac-empty">
          <h3>Không tải được dữ liệu lớp học</h3>
          <p>
            {overviewQuery.error instanceof Error
              ? overviewQuery.error.message
              : "Vui lòng kiểm tra kết nối máy chủ và thử lại."}
          </p>
          <button
            type="button"
            className="ac-btn"
            onClick={() => void overviewQuery.refetch()}
          >
            Thử lại
          </button>
        </div>
      ) : (
        <>
          {(canCreate || teaching.length > 0) && (
            <section className="ac-section">
              <div className="ac-section-head">
                <h2 className="ac-section-title">Lớp đang giảng dạy ({teaching.length})</h2>
                <span className="ac-section-meta">
                  Tối đa {data?.entitlements?.max_classrooms ?? 20} lớp · {data?.entitlements?.max_students_per_classroom ?? 100} học viên/lớp
                </span>
              </div>

              {teaching.length === 0 ? (
                <div className="ac-empty">
                  <h3>Bạn chưa tạo lớp học nào</h3>
                  <p>
                    Tạo lớp học đầu tiên để nhận mã mời (HA-XXXXXX), giao bản phối kèm đánh số ngón và theo dõi điểm
                    luyện đàn của học viên.
                  </p>
                  <button
                    type="button"
                    className="ac-btn ac-btn-primary"
                    onClick={() => setCreateOpen(true)}
                  >
                    + Tạo lớp học đầu tiên
                  </button>
                </div>
              ) : (
                <div className="ac-grid">
                  {teaching.map(cls => (
                    <article
                      key={cls.id}
                      className="ac-card ac-card-clickable"
                      onClick={() => navigate(`/academy/${cls.id}`)}
                    >
                      <div className="ac-card-top">
                        <h3 className="ac-card-title">{cls.name}</h3>
                        <span className="ac-pill ac-pill-accent">
                          {ACADEMY_LEVEL_LABELS[cls.level_tag] ?? cls.level_tag}
                        </span>
                      </div>
                      {cls.description && <p className="ac-card-desc">{cls.description}</p>}

                      <div className="ac-metrics-row">
                        <div className="ac-metric">
                          <strong>{cls.student_count ?? 0}</strong>
                          <span>Học viên</span>
                        </div>
                        <div className="ac-metric">
                          <strong>{cls.assignment_count ?? 0}</strong>
                          <span>Bài tập</span>
                        </div>
                        <div className="ac-metric">
                          <strong>{cls.avg_score != null ? `${cls.avg_score}` : "—"}</strong>
                          <span>Điểm TB</span>
                        </div>
                      </div>

                      <div className="ac-card-foot">
                        <span className="ac-invite-code">{cls.invite_code}</span>
                        <span>Mở bảng điểm →</span>
                      </div>
                    </article>
                  ))}
                </div>
              )}
            </section>
          )}

          <section className="ac-section">
            <div className="ac-section-head">
              <h2 className="ac-section-title">Lớp đang theo học ({enrolled.length})</h2>
              <span className="ac-section-meta">Điểm luyện AI Piano Coach sẽ tự động nộp về giáo viên của bạn</span>
            </div>

            {enrolled.length === 0 ? (
              <div className="ac-empty">
                <h3>Bạn chưa tham gia lớp học nào</h3>
                <p>
                  Nếu giáo viên của bạn sử dụng Harmony Auralis, hãy nhập mã mời (VD: HA-XXXXXX) để mở toàn bộ bài tập
                  đã giao.
                </p>
                <button
                  type="button"
                  className="ac-btn"
                  onClick={() => {
                    setJoinSeedCode("");
                    setJoinOpen(true);
                  }}
                >
                  Nhập mã mời tham gia lớp
                </button>
              </div>
            ) : (
              <div className="ac-grid">
                {enrolled.map(cls => (
                  <article
                    key={cls.id}
                    className="ac-card ac-card-clickable"
                    onClick={() => navigate(`/academy/${cls.id}`)}
                  >
                    <div className="ac-card-top">
                      <h3 className="ac-card-title">{cls.name}</h3>
                      <span className="ac-pill ac-pill-lavender">
                        {ACADEMY_LEVEL_LABELS[cls.level_tag] ?? cls.level_tag}
                      </span>
                    </div>
                    {cls.description && <p className="ac-card-desc">{cls.description}</p>}

                    <div className="ac-metrics-row">
                      <div className="ac-metric">
                        <strong>
                          {cls.passed_count ?? 0}/{cls.assignment_count ?? 0}
                        </strong>
                        <span>Bài đã đạt</span>
                      </div>
                      <div className="ac-metric">
                        <strong>{cls.my_avg_score != null ? `${cls.my_avg_score}` : "—"}</strong>
                        <span>Điểm TB</span>
                      </div>
                      <div className="ac-metric">
                        <strong>{cls.my_attempts ?? 0}</strong>
                        <span>Lượt tập</span>
                      </div>
                    </div>

                    <div className="ac-card-foot">
                      <span>GV: {cls.teacher_name}</span>
                      <span>Vào làm bài →</span>
                    </div>
                  </article>
                ))}
              </div>
            )}
          </section>
        </>
      )}

      {createOpen && (
        <CreateClassroomModal
          onClose={() => setCreateOpen(false)}
          onCreated={cls => {
            setCreateOpen(false);
            void qc.invalidateQueries({ queryKey: ["academy-overview"] });
            navigate(`/academy/${cls.id}`);
          }}
        />
      )}

      {joinOpen && (
        <JoinClassroomModal
          initialCode={joinSeedCode}
          onClose={() => setJoinOpen(false)}
          onJoined={(cls, already) => {
            setJoinOpen(false);
            if (typeof window !== "undefined" && window.location.search.includes("join=")) {
              window.history.replaceState({}, "", "/academy");
            }
            void qc.invalidateQueries({ queryKey: ["academy-overview"] });
            setNotice(
              already
                ? `Bạn đã là thành viên của lớp "${cls.name}".`
                : `Đã tham gia lớp "${cls.name}" thành công!`,
            );
            navigate(`/academy/${cls.id}`);
          }}
        />
      )}
    </div>
  );
}

