import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, type ProjectSummary } from "../api";
import { estimateJobCreditsLocal, probeAudioFileDuration } from "../utils/credits";
import { loadAuthSession, subscribeAuthSession, type AuthUserSession } from "../../../auth/api";
import { songStatus } from "../../../../components/studio/NewSong";
import { useT } from "../../../../i18n";
import PianoKeyboard from "../../piano/screen/PianoKeyboard";
import { requestPianoPractice } from "../../piano/utils/projectMidiSong";
import { ExploreScreen } from "../../explore";
import { ComposeScreen } from "../../compose";
import { ProfilePage } from "../../profile";
import { AdminOverviewScreen } from "../../../admin/overview";
import { AdminUsersScreen } from "../../../admin/users";
import { AdminJobsScreen } from "../../../admin/jobs";
import { AdminContentScreen } from "../../../admin/content";
import { Songscription } from "./Songscription";
import { formatDateTime } from "@/components/common";
import { ConfirmModal } from "@/components/ui/ConfirmModal";
import Navbar from "../../../../components/layout/Navbar";
import Icon from "../../../../components/ui/Icon";
import { colors } from "../../../../theme/colors";
import "../../../../styles/library-home.css";
import "../styles/songscription-youtube.css";

const logo = "/images/harmony-auralis-logo.png";
const notes = ["♪", "♫", "♬", "♩", "♭", "♯", "𝄞", "♫", "♪", "♬", "♭", "♩", "♫", "♯", "♬", "♪"];
const AUDIO = /\.(mp3|wav|flac|m4a|ogg|opus|aac)$/i;
const MIDI = /\.(mid|midi)$/i;
const STARTER_CLASSICS = [
  { id: "pd-canon-in-d", title: "Canon in D", level: "Nhập môn" },
  { id: "pd-fur-elise", title: "Für Elise", level: "Nhập môn" },
  { id: "pd-gymnopedie-1", title: "Gymnopédie No. 1", level: "Trung cấp" },
] as const;
type View = "new" | "projects";
type ProjectFilter = "all" | "busy" | "ready" | "favorites" | "draft";
type ProjectSort = "recent" | "oldest" | "title";

type DerivedProjectStatus = {
  key: Exclude<ProjectFilter, "all" | "favorites">;
  label: string;
  tone: "running" | "done" | "warn" | "error";
};

function deriveProjectStatus(project: ProjectSummary): DerivedProjectStatus {
  if (project.busy || project.transcribe?.state === "running" || project.transcribe?.state === "queued") {
    return { key: "busy", label: "Đang xử lý", tone: "running" };
  }
  if (project.transcribe?.state === "error") {
    return { key: "draft", label: "Thất bại", tone: "error" };
  }
  if (project.takes > 0) {
    return { key: "ready", label: "Đã có bản phối", tone: "done" };
  }
  return { key: "draft", label: project.has_source ? "Sẵn sàng phối" : "Chưa xử lý", tone: "warn" };
}

export function Library({
  path,
  navigate,
  youtubeSupported,
  commercialSafe = false,
  isVisible = true,
}: {
  path: string;
  navigate: (to: string) => void;
  youtubeSupported: boolean;
  commercialSafe?: boolean;
  isVisible?: boolean;
}) {
  const qc = useQueryClient();
  const t = useT();
  const [authUser, setAuthUser] = useState<AuthUserSession | null>(() => loadAuthSession());
  useEffect(() => {
    return subscribeAuthSession(() => setAuthUser(loadAuthSession()));
  }, []);
  const isAdminSession = (authUser?.role || "").toUpperCase() === "ADMIN";
  const projects = useQuery({
    queryKey: ["projects"],
    queryFn: api.projects,
    enabled: !isAdminSession,
    refetchInterval: q => (q.state.data?.some(p => p.busy) ? 2000 : false),
  });
  const view: View = path === "/projects" ? "projects" : "new";
  const [collapsed, setCollapsed] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [fileDuration, setFileDuration] = useState<number | null>(null);
  const [title, setTitle] = useState("");
  const [youtube, setYoutube] = useState("");
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<ProjectFilter>("all");
  const [sortBy, setSortBy] = useState<ProjectSort>("recent");
  const [busy, setBusy] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<ProjectSummary | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  const chooseFile = (candidate?: File) => {
    if (!candidate) return;
    if (commercialSafe && !MIDI.test(candidate.name)) {
      setError("Chế độ Commercial-Safe chỉ nhận tệp MIDI (.mid/.midi) hợp pháp tại đây. Để trích xuất lời từ âm thanh bản quyền, hãy mở mục Songscription.");
      return;
    }
    if (!AUDIO.test(candidate.name) && !MIDI.test(candidate.name)) {
      setError("Chỉ hỗ trợ file âm thanh hoặc MIDI.");
      return;
    }
    if (candidate.size > 100 * 1024 * 1024) {
      setError("File phải nhỏ hơn 100 MB.");
      return;
    }
    setFile(candidate);
    setFileDuration(null);
    if (AUDIO.test(candidate.name)) {
      void probeAudioFileDuration(candidate).then(dur => setFileDuration(dur));
    }
    setYoutube("");
    setTitle(candidate.name.replace(/\.[^.]+$/, ""));
    setError("");
  };

  const createProject = async () => {
    if (!file && !youtube.trim()) {
      setError(
        commercialSafe
          ? "Hãy chọn tệp MIDI (.mid/.midi) hợp pháp để bắt đầu."
          : "Hãy chọn file âm thanh, MIDI hoặc dán link YouTube.",
      );
      return;
    }
    if (!file && !youtubeSupported) {
      setError(
        commercialSafe
          ? "Chế độ Commercial-Safe đã tắt nhập link YouTube để đảm bảo tuân thủ bản quyền."
          : "Backend đang chạy phiên bản cũ. Hãy khởi động lại backend bằng lệnh python -m cover_studio rồi thử lại link YouTube.",
      );
      return;
    }
    setBusy(true);
    setError("");
    try {
      const form = new FormData();
      if (file) {
        form.append(MIDI.test(file.name) ? "midi" : "audio", file);
        form.append("title", title.trim() || file.name.replace(/\.[^.]+$/, ""));
      } else {
        form.append("youtube", youtube.trim());
      }
      const project = await api.createProject(form);
      await qc.invalidateQueries({ queryKey: ["projects"] });
      navigate(`/p/${encodeURIComponent(project.id)}`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  };

  const confirmDeleteProject = async () => {
    if (!deleteTarget || deleteBusy) return;
    setDeleteBusy(true);
    setError("");
    try {
      await api.deleteProject(deleteTarget.id);
      await qc.invalidateQueries({ queryKey: ["projects"] });
      setDeleteTarget(null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setDeleteBusy(false);
    }
  };

  const allProjects = useMemo(() => projects.data ?? [], [projects.data]);

  const projectCounts = useMemo(() => {
    const counts = { all: allProjects.length, busy: 0, ready: 0, favorites: 0, draft: 0 };
    for (const p of allProjects) {
      const st = deriveProjectStatus(p);
      counts[st.key] += 1;
      if (p.favorites > 0) counts.favorites += 1;
    }
    return counts;
  }, [allProjects]);

  const visibleProjects = useMemo(() => {
    const q = search.trim().toLowerCase();
    const filtered = allProjects.filter(project => {
      if (statusFilter === "favorites") {
        if (project.favorites <= 0) return false;
      } else if (statusFilter !== "all") {
        if (deriveProjectStatus(project).key !== statusFilter) return false;
      }
      if (!q) return true;
      return project.title.toLowerCase().includes(q);
    });
    const sorted = [...filtered];
    sorted.sort((a, b) => {
      if (sortBy === "title") return a.title.localeCompare(b.title, "vi");
      const ta = new Date(a.created || 0).getTime();
      const tb = new Date(b.created || 0).getTime();
      return sortBy === "oldest" ? ta - tb : tb - ta;
    });
    return sorted;
  }, [allProjects, search, statusFilter, sortBy]);

  const openProject = (project: ProjectSummary) => navigate(`/p/${encodeURIComponent(project.id)}`);
  const isSongscriptionRoute = !isAdminSession && (path === "/songscription" || path.startsWith("/songscription/"));
  const isExploreRoute = !isAdminSession && (path === "/explore" || path.startsWith("/explore/"));
  const isComposeRoute = !isAdminSession && (path === "/compose" || path.startsWith("/compose/"));
  const isAdminRoute = isAdminSession || path === "/admin" || path.startsWith("/admin/");
  const isProfileRoute = !isAdminSession && (path === "/profile" || path.startsWith("/profile/"));

  return (
    <div className={`auralis-workspace cover-home ${collapsed ? "sidebar-collapsed" : ""}`}>
      <Navbar
        path={path}
        navigate={navigate}
        projects={isAdminSession ? [] : allProjects}
        collapsed={collapsed}
        onToggle={() => setCollapsed(value => !value)}
        onAuth={() => navigate("/auth?mode=login")}
      />
      <main className="studio-main">
        {!isSongscriptionRoute ? (
          isAdminRoute ? (
            path === "/admin/account" ? (
              <ProfilePage navigate={navigate} onAuth={() => navigate("/auth?mode=login")} isAdminMode />
            ) : path === "/admin/users" ? (
              <AdminUsersScreen navigate={navigate} onAuth={() => navigate("/auth?mode=login")} />
            ) : path === "/admin/jobs" ? (
              <AdminJobsScreen navigate={navigate} onAuth={() => navigate("/auth?mode=login")} />
            ) : path === "/admin/content" ? (
              <AdminContentScreen navigate={navigate} onAuth={() => navigate("/auth?mode=login")} />
            ) : (
              <AdminOverviewScreen navigate={navigate} onAuth={() => navigate("/auth?mode=login")} />
            )
          ) : isProfileRoute ? (
            <ProfilePage navigate={navigate} onAuth={() => navigate("/auth?mode=login")} projects={allProjects} />
          ) : isExploreRoute ? (
            <ExploreScreen
              projects={allProjects}
              navigate={navigate}
              onAuth={() => navigate("/auth?mode=login")}
            />
          ) : isComposeRoute ? (
            <ComposeScreen
              navigate={navigate}
              onAuth={() => navigate("/auth?mode=login")}
            />
          ) : path === "/piano" ? (
            <PianoKeyboard workspace />
          ) : view === "new" ? (
          <div className="studio-new">
            <div className="studio-topline">
              <span>PHÒNG THU ÂM NHẠC CÁ NHÂN</span>
              <span>
                Âm nhạc, theo cách của bạn <i>✦</i>
              </span>
            </div>
            <div className="studio-welcome">
              <img src={logo} alt="Harmony Auralis" />
              <span className="studio-eyebrow">TỪ GIAI ĐIỆU ĐẾN BẢN NHẠC HOÀN CHỈNH</span>
              <h1>
                Hôm nay, bạn muốn
                <br />
                <em>chơi bản nhạc nào?</em>
              </h1>
              <p>Một bản thu. Một đường link. Cả thế giới âm nhạc của bạn.</p>
            </div>
            <div className="studio-import-stage">
              <svg className="studio-wave" viewBox="0 0 500 220" aria-hidden="true">
                {Array.from({ length: 56 }, (_, index) => {
                  const height = 22 + (Math.sin(index * 1.73) + 1) * 45 + (56 - index) * 1.5;
                  return (
                    <rect
                      key={index}
                      x={index * 9}
                      y={(220 - height) / 2}
                      width="5"
                      height={height}
                      rx="3"
                      style={{ animationDelay: `${-index * 35}ms` }}
                    />
                  );
                })}
              </svg>
              <div className="studio-notes-decoration" aria-hidden="true">
                {notes.map((note, index) => (
                  <span
                    key={index}
                    style={{
                      top: `${5 + ((index * 37) % 86)}%`,
                      fontSize: `${30 + (index % 5) * 8}px`,
                      animationDelay: `${-index * 1.8}s`,
                    }}
                  >
                    {note}
                  </span>
                ))}
              </div>
              <div className="transcription-entry">
                {commercialSafe && (
                  <div className="commercial-safe-banner" role="status">
                    <strong>Chế độ Thương mại</strong>
                    <span>
                      Đang bật luồng 100% hợp pháp thương mại: nhập tệp MIDI (.mid) để chỉnh sửa, chuyển soạn 4 trình độ, đánh số ngón và tập Piano. Dùng <b>Songscription</b> cho tệp âm thanh bản quyền.
                    </span>
                  </div>
                )}
                <div
                  className={`upload-zone ${dragging ? "dragging" : ""}`}
                  onDragOver={event => {
                    event.preventDefault();
                    setDragging(true);
                  }}
                  onDragLeave={() => setDragging(false)}
                  onDrop={event => {
                    event.preventDefault();
                    setDragging(false);
                    chooseFile(event.dataTransfer.files[0]);
                  }}
                >
                  <svg
                    className="upload-cloud"
                    viewBox="0 0 48 48"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.5"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    aria-hidden="true"
                  >
                    <path d="M15 34H12a8 8 0 0 1-1-16 14 14 0 0 1 26 3 7 7 0 0 1-1 13h-3" />
                    <path d="M24 39V24m-6 6 6-6 6 6" />
                  </svg>
                  <button type="button" onClick={() => fileInput.current?.click()}>
                    {file ? file.name : commercialSafe ? "Nhập file MIDI (.mid/.midi)" : "Nhập file âm thanh hoặc bản nhạc"}
                  </button>
                  <span>Hoặc kéo và thả file vào đây</span>
                  <small>{commercialSafe ? "Tệp MIDI hợp pháp (.mid, .midi) · tối đa 100 MB" : "Âm thanh hoặc MIDI · tối đa 100 MB"}</small>
                  <input
                    ref={fileInput}
                    type="file"
                    accept={commercialSafe ? ".mid,.midi" : ".mp3,.wav,.flac,.m4a,.ogg,.opus,.aac,.mid,.midi"}
                    onChange={event => {
                      chooseFile(event.target.files?.[0]);
                      event.target.value = "";
                    }}
                  />
                </div>
                {file && (
                  <input
                    className="upload-title"
                    value={title}
                    onChange={event => setTitle(event.target.value)}
                    aria-label="Tên bản nhạc"
                    placeholder="Tên bản nhạc"
                  />
                )}
                {!commercialSafe && (
                  <>
                    <div className="upload-divider">
                      <span>HOẶC</span>
                    </div>
                    <label className="youtube-field">
                      <span aria-hidden="true">▶</span>
                      <input
                        value={youtube}
                        onChange={event => {
                          setYoutube(event.target.value);
                          if (event.target.value) {
                            setFile(null);
                            setFileDuration(null);
                            setTitle("");
                          }
                        }}
                        placeholder="Dán link YouTube tại đây"
                        aria-label="Link YouTube"
                      />
                    </label>
                  </>
                )}
                <p>
                  {file && MIDI.test(file.name)
                    ? "Nhập tệp MIDI trực tiếp: Miễn phí (0 credit)."
                    : file
                      ? `Dự kiến chi phí tách nốt: ${estimateJobCreditsLocal("transcribe", { durationSec: fileDuration }).summaryText}.`
                      : youtube.trim()
                        ? `Dự kiến chi phí tách nốt: ${estimateJobCreditsLocal("transcribe").summaryText}.`
                        : commercialSafe
                          ? "Tải lên tệp MIDI để mở ngay trình chỉnh sửa nốt, chuyển soạn 4 trình độ, gợi ý ngón tay và xuất bản nhạc tức thì."
                          : "Tối đa 20 phút mỗi bài (tính credit theo bậc 4 phút). Phổ AI có thể chỉnh lại từng nốt dễ dàng."}
                </p>
                <button className="upload-submit" type="button" disabled={busy} onClick={() => void createProject()}>
                  {busy ? "Đang tải lên…" : commercialSafe ? "Mở trong Studio" : "Chuyển thành piano"}
                </button>
                {error && (
                  <div className="upload-error" role="alert">
                    {error}
                  </div>
                )}
              </div>
            </div>
            <div className="studio-starter-strip" aria-label="Bài mẫu Cổ điển miễn phí">
              <div className="studio-starter-head">
                <span>Hoặc thử ngay bài mẫu Cổ điển (miễn phí · có sẵn số ngón 1–5)</span>
                <button type="button" className="studio-starter-all" onClick={() => navigate("/explore")}>
                  Xem tất cả tại Khám phá →
                </button>
              </div>
              <div className="studio-starter-chips">
                <button
                  type="button"
                  className="studio-starter-chip"
                  onClick={() => navigate("/compose")}
                >
                  <span>✦ Viết nhạc với AI</span>
                </button>
                {STARTER_CLASSICS.map(item => (
                  <button
                    key={item.id}
                    type="button"
                    className="studio-starter-chip"
                    onClick={() => {
                      requestPianoPractice({ exploreId: item.id });
                      navigate(`/piano?explore=${encodeURIComponent(item.id)}`);
                    }}
                  >
                    <span>▶ {item.title}</span>
                    <small>{item.level}</small>
                  </button>
                ))}
              </div>
            </div>
            <div className="studio-process">
              <span>
                <b>01</b> Nhập bản nhạc
              </span>
              <i>⟶</i>
              <span>
                <b>02</b> Để AI lắng nghe
              </span>
              <i>⟶</i>
              <span>
                <b>03</b> Chơi &amp; sáng tạo
              </span>
            </div>
            <footer className="studio-page-footer">
              <span>THIẾT KẾ CHO CÁCH BẠN SÁNG TẠO ÂM NHẠC.</span>
              <span>Harmony Auralis</span>
            </footer>
          </div>
        ) : (
          /* Unified Library Layout — matches SongscriptionLibraryView 1:1 */
          <div className="songscription-studio ss-library-page">
            <header className="ss-lib-header">
              <div className="ss-lib-title-block">
                <span className="studio-eyebrow">HARMONY AURALIS · THƯ VIỆN BẢN NHẠC</span>
                <h1>
                  Dự án — <em>Những bản nhạc của bạn</em>
                </h1>
                <p className="ss-lib-subtitle">
                  Quản lý, tìm kiếm và mở lại toàn bộ các bản nhạc đã tải lên và chuyển soạn trên Harmony Auralis.
                </p>
              </div>

              <button
                type="button"
                className="ss-primary-btn ss-lib-create-btn"
                aria-label="Tạo bản nhạc mới"
                onClick={() => navigate("/studio")}
              >
                ＋ Tạo <span className="ss-lib-create-detail">bản nhạc </span>mới
              </button>
            </header>

            {allProjects.length > 0 && (
              <section className="ss-lib-toolbar" aria-label="Tìm kiếm và lọc thư viện bản nhạc">
                <div className="ss-lib-search-row">
                  <label className="ss-lib-search-wrap" htmlFor="projects-lib-search">
                    <span className="ss-lib-search-icon" aria-hidden="true">
                      ⌕
                    </span>
                    <input
                      id="projects-lib-search"
                      type="search"
                      value={search}
                      onChange={e => setSearch(e.target.value)}
                      aria-label="Tìm theo tên bản nhạc"
                      placeholder="Tìm bản nhạc…"
                    />
                  </label>

                  <label className="ss-lib-sort-wrap" htmlFor="projects-lib-sort">
                    <span>Sắp xếp</span>
                    <select
                      id="projects-lib-sort"
                      value={sortBy}
                      onChange={e => setSortBy(e.target.value as ProjectSort)}
                    >
                      <option value="recent">Mới nhất</option>
                      <option value="oldest">Cũ nhất</option>
                      <option value="title">Theo tên (A–Z)</option>
                    </select>
                  </label>
                </div>

                <div className="ss-lib-filter-chips" role="tablist" aria-label="Lọc theo trạng thái">
                  {(
                    [
                      ["all", "Tất cả", projectCounts.all],
                      ["busy", "Đang xử lý", projectCounts.busy],
                      ["ready", "Đã có bản phối", projectCounts.ready],
                      ["favorites", "Yêu thích", projectCounts.favorites],
                      ["draft", "Chưa phối", projectCounts.draft],
                    ] as [ProjectFilter, string, number][]
                  ).map(([key, label, count]) => (
                    <button
                      key={key}
                      type="button"
                      role="tab"
                      aria-selected={statusFilter === key}
                      className={`ss-filter-pill ${statusFilter === key ? "active" : ""}`}
                      onClick={() => setStatusFilter(key)}
                    >
                      <span>{label}</span>
                      <em>{count}</em>
                    </button>
                  ))}
                </div>
              </section>
            )}

            {error && (
              <div className="upload-error" role="alert">
                {error}
              </div>
            )}

            <section className="ss-lib-content" aria-live="polite">
              {projects.isPending ? (
                <div className="ss-lib-state-card">
                  <span className="songscription-pulse" aria-hidden="true" />
                  <h2>Đang tải danh sách bản nhạc…</h2>
                  <p>Hệ thống đang đọc các dự án đã lưu trong thư viện.</p>
                </div>
              ) : projects.isError ? (
                <div className="ss-lib-state-card is-error" role="alert">
                  <h2>Không thể tải danh sách bản nhạc</h2>
                  <p>{projects.error.message}</p>
                  <button type="button" className="ss-secondary-btn" onClick={() => void projects.refetch()}>
                    Thử tải lại
                  </button>
                </div>
              ) : allProjects.length === 0 ? (
                <div className="ss-lib-empty-card">
                  <div className="songscription-empty-badge" aria-hidden="true">
                    ♫
                  </div>
                  <h2>Chưa có bản nhạc nào</h2>
                  <p>
                    Tải lên tệp âm thanh, MIDI hoặc dán đường dẫn YouTube để tạo bản nhạc piano đầu tiên.
                  </p>
                  <button type="button" className="ss-primary-btn" onClick={() => navigate("/studio")}>
                    ＋ Tạo bản nhạc đầu tiên
                  </button>
                </div>
              ) : visibleProjects.length === 0 ? (
                <div className="ss-lib-state-card">
                  <h2>Không tìm thấy kết quả phù hợp</h2>
                  <p>Thử từ khóa khác hoặc bỏ bộ lọc trạng thái để xem toàn bộ {allProjects.length} bản nhạc.</p>
                  <button
                    type="button"
                    className="ss-secondary-btn"
                    onClick={() => {
                      setSearch("");
                      setStatusFilter("all");
                    }}
                  >
                    Hiển thị tất cả
                  </button>
                </div>
              ) : (
                <div className="ss-lib-list">
                  {visibleProjects.map(project => {
                    const status = deriveProjectStatus(project);
                    const dateLabel = formatDateTime(project.created);
                    const sourceLabel = project.audio ? "Âm thanh gốc" : "Tệp MIDI";

                    return (
                      <article key={project.id} className={`ss-lib-card status-${status.tone}`}>
                        <div className="ss-lib-card-main">
                          <div className="ss-lib-card-icon" aria-hidden="true">
                            {status.key === "busy" ? "◌" : status.tone === "error" ? "!" : "♫"}
                          </div>

                          <div className="ss-lib-card-body">
                            <div className="ss-lib-card-top">
                              <button
                                type="button"
                                className="ss-lib-card-title-btn"
                                onClick={() => openProject(project)}
                              >
                                <strong>{project.title}</strong>
                              </button>

                              <span className={`ss-status-badge tone-${status.tone}`}>{status.label}</span>
                            </div>

                            <div className="ss-lib-card-meta">
                              <span className="ss-lib-meta-primary">
                                {sourceLabel} · {songStatus(project, t)}
                              </span>
                              <span className="ss-meta-date">{dateLabel}</span>
                            </div>

                            <div className="ss-lib-card-stats">
                              <span>
                                <strong>{project.takes}</strong> bản phối
                                {project.favorites > 0 && ` · ★ ${project.favorites} yêu thích`}
                              </span>
                            </div>
                          </div>
                        </div>

                        <div className="ss-lib-card-actions">
                          <button
                            type="button"
                            className="ss-secondary-btn ss-lib-open-btn"
                            onClick={() => openProject(project)}
                          >
                            {status.key === "busy" ? "Xem tiến trình" : "Mở & chỉnh sửa"}
                          </button>

                          <button
                            type="button"
                            className="ss-icon-menu-btn ss-lib-delete-btn"
                            disabled={project.busy}
                            title={project.busy ? "Đang xử lý, chưa thể xóa" : `Xóa ${project.title}`}
                            aria-label={`Xóa ${project.title}`}
                            onClick={() => setDeleteTarget(project)}
                          >
                            <Icon name="trash" color={colors.danger} size={17} />
                          </button>
                        </div>
                      </article>
                    );
                  })}
                </div>
              )}
            </section>
          </div>
        )) : null}
        {!isAdminSession && (
          <div
            key="persistent-songscription-host"
            className={isSongscriptionRoute ? "ss-visible-host" : "ss-bg-dock"}
            aria-hidden={!isSongscriptionRoute || undefined}
          >
            <Songscription
              path={path}
              navigate={navigate}
              projects={allProjects}
              youtubeSupported={youtubeSupported}
              commercialSafe={commercialSafe}
              isActiveView={isVisible && isSongscriptionRoute}
            />
          </div>
        )}
      </main>
      <ConfirmModal
        open={Boolean(deleteTarget)}
        title="Xóa bản nhạc"
        tone="danger"
        icon={<Icon name="trash" color={colors.danger} size={18} />}
        message={deleteTarget ? t.confirmDeleteSong(deleteTarget.title, deleteTarget.takes) : null}
        confirmLabel="Xóa vĩnh viễn"
        busyLabel="Đang xóa…"
        busy={deleteBusy}
        onClose={() => setDeleteTarget(null)}
        onConfirm={confirmDeleteProject}
      />
    </div>
  );
}
