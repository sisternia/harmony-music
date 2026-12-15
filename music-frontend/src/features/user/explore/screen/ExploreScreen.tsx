import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { formatClock } from "@/components/common";
import { ConfirmModal } from "@/components/ui/ConfirmModal";
import { loadAuthSession } from "../../../auth/api";
import { requestPianoPractice } from "../../piano/utils/projectMidiSong";
import type { HandSize, ProjectSummary } from "../../studio/api";
import {
  EXPLORE_GENRES,
  EXPLORE_GENRE_LABELS,
  EXPLORE_LEVEL_LABELS,
  exploreApi,
  type ExploreItem,
  type ExploreSort,
  type ExploreSourceFilter,
} from "../api";
import { ExploreDetailModal } from "../components/ExploreDetailModal";
import { PublishArrangementModal } from "../components/PublishArrangementModal";
import "../styles/explore.css";

type Props = {
  projects: ProjectSummary[];
  navigate: (to: string) => void;
  onAuth: () => void;
};

export function ExploreScreen({ projects, navigate, onAuth }: Props) {
  const qc = useQueryClient();
  const auth = loadAuthSession();
  const [source, setSource] = useState<ExploreSourceFilter>("all");
  const [genre, setGenre] = useState<string>("all");
  const [level, setLevel] = useState<string>("all");
  const [sort, setSort] = useState<ExploreSort>("featured");
  const [search, setSearch] = useState("");
  const [detailItem, setDetailItem] = useState<ExploreItem | null>(null);
  const [publishOpen, setPublishOpen] = useState(false);
  const [unpublishTarget, setUnpublishTarget] = useState<ExploreItem | null>(null);
  const [cloningId, setCloningId] = useState<string | null>(null);
  const [busyDelete, setBusyDelete] = useState(false);
  const [notice, setNotice] = useState<{ text: string; isError?: boolean } | null>(null);

  const listQuery = useQuery({
    queryKey: ["explore-items", auth?.user_id ?? "guest", source, genre, level, sort, search.trim()],
    queryFn: () =>
      exploreApi.list({
        q: search.trim(),
        genre,
        level,
        source,
        sort,
      }),
    staleTime: 10_000,
  });

  const refreshExplore = async () => {
    await Promise.all([
      qc.invalidateQueries({ queryKey: ["explore-items"] }),
      qc.invalidateQueries({ queryKey: ["explore-detail"] }),
    ]);
  };

  const handlePlay = (item: ExploreItem, handSize?: HandSize) => {
    setDetailItem(null);
    requestPianoPractice({ exploreId: item.id, handSize });
    const qs = new URLSearchParams({ explore: item.id });
    if (handSize) qs.set("hand", handSize);
    navigate(`/piano?${qs.toString()}`);
  };

  const handleToggleLike = async (item: ExploreItem) => {
    if (!auth?.access) {
      onAuth();
      return;
    }
    try {
      await exploreApi.toggleLike(item.id);
      await refreshExplore();
    } catch (err) {
      setNotice({ text: err instanceof Error ? err.message : "Không thể cập nhật lượt thích.", isError: true });
    }
  };

  const handleClone = async (item: ExploreItem) => {
    if (!auth?.access) {
      onAuth();
      return;
    }
    if (cloningId) return;
    setCloningId(item.id);
    setNotice(null);
    try {
      const res = await exploreApi.cloneToStudio(item.id);
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["projects"] }),
        refreshExplore(),
      ]);
      setDetailItem(null);
      navigate(`/p/${encodeURIComponent(res.project_id)}`);
    } catch (err) {
      setNotice({ text: err instanceof Error ? err.message : "Không thể lưu bản phối về Studio.", isError: true });
    } finally {
      setCloningId(null);
    }
  };

  const handleUnpublish = async () => {
    if (!unpublishTarget || busyDelete) return;
    setBusyDelete(true);
    try {
      await exploreApi.unpublish(unpublishTarget.id);
      setUnpublishTarget(null);
      await refreshExplore();
      setNotice({ text: "Đã gỡ bản phối khỏi Thư viện Khám phá." });
    } catch (err) {
      setNotice({ text: err instanceof Error ? err.message : "Không thể gỡ bản phối.", isError: true });
    } finally {
      setBusyDelete(false);
    }
  };

  const items = listQuery.data?.items ?? [];
  const stats = listQuery.data?.stats;

  return (
    <div className="ex-page">
      <header className="ex-header">
        <div className="ex-header-copy">
          <span className="ex-eyebrow">HARMONY AURALIS · KHÁM PHÁ &amp; BÀI MẪU MIỄN PHÍ</span>
          <h1 className="ex-title">Thư viện Khám phá &amp; Bảng xếp hạng Piano Coach</h1>
          <p className="ex-subtitle">
            Bấm tập ngay các kiệt tác Cổ điển Public Domain kèm số ngón 1–5 trong 3 giây, lưu về Studio để chuyển soạn 4
            trình độ hoặc chia sẻ bản phối của riêng bạn với cộng đồng.
          </p>
        </div>

        <div className="ex-header-actions">
          <button
            type="button"
            className="ex-btn ex-btn-primary"
            onClick={() => {
              if (!auth?.access) {
                onAuth();
                return;
              }
              setPublishOpen(true);
            }}
          >
            + Đăng bản phối của tôi
          </button>
        </div>
      </header>

      {notice && (
        <div className={`ex-toast ${notice.isError ? "is-error" : ""}`} role="status">
          <span>{notice.text}</span>
          <button
            type="button"
            className="ex-btn ex-btn-ghost ex-btn-sm"
            onClick={() => setNotice(null)}
            aria-label="Đóng thông báo"
          >
            ×
          </button>
        </div>
      )}

      <div className="ex-toolbar">
        <div className="ex-toolbar-row">
          <div className="ex-seg" role="tablist" aria-label="Nguồn bản phối">
            <button
              type="button"
              role="tab"
              aria-selected={source === "all"}
              className={source === "all" ? "active" : ""}
              onClick={() => setSource("all")}
            >
              Tất cả{stats ? ` (${stats.total_items})` : ""}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={source === "classic"}
              className={source === "classic" ? "active" : ""}
              onClick={() => setSource("classic")}
            >
              Bài mẫu Cổ điển{stats ? ` (${stats.classic_count})` : ""}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={source === "community"}
              className={source === "community" ? "active" : ""}
              onClick={() => setSource("community")}
            >
              Cộng đồng{stats ? ` (${stats.community_count})` : ""}
            </button>
          </div>

          <div className="ex-controls">
            <input
              type="search"
              className="ex-search"
              value={search}
              onChange={e => setSearch(e.target.value)}
              placeholder="Tìm tên bài, nhạc sĩ, tác giả..."
              aria-label="Tìm kiếm bản phối"
            />
            <select
              className="ex-select"
              value={level}
              onChange={e => setLevel(e.target.value)}
              aria-label="Lọc theo trình độ"
            >
              <option value="all">Mọi trình độ</option>
              <option value="beginner">Nhập môn</option>
              <option value="intermediate">Trung cấp</option>
              <option value="concert">Biểu diễn</option>
              <option value="vocal_accompaniment">Đệm hát</option>
            </select>
            <select
              className="ex-select"
              value={sort}
              onChange={e => setSort(e.target.value as ExploreSort)}
              aria-label="Sắp xếp"
            >
              <option value="featured">Nổi bật</option>
              <option value="popular">Chơi nhiều nhất</option>
              <option value="likes">Yêu thích nhất</option>
              <option value="newest">Mới đăng nhất</option>
            </select>
          </div>
        </div>

        <div className="ex-genre-strip" role="group" aria-label="Thể loại âm nhạc">
          {EXPLORE_GENRES.map(g => (
            <button
              key={g.id}
              type="button"
              className={`ex-chip ${genre === g.id ? "active" : ""}`}
              onClick={() => setGenre(g.id)}
            >
              {g.label}
            </button>
          ))}
        </div>
      </div>

      {listQuery.isLoading ? (
        <div className="ex-empty">
          <h3>Đang tải Thư viện Khám phá…</h3>
        </div>
      ) : listQuery.isError ? (
        <div className="ex-empty">
          <h3>Không tải được danh sách bản phối</h3>
          <p>{listQuery.error instanceof Error ? listQuery.error.message : "Vui lòng thử lại sau."}</p>
          <button type="button" className="ex-btn ex-btn-sm" onClick={() => void listQuery.refetch()}>
            Thử lại
          </button>
        </div>
      ) : items.length === 0 ? (
        <div className="ex-empty">
          <h3>Chưa tìm thấy bản phối phù hợp</h3>
          <p>
            {source === "community"
              ? "Hãy là người đầu tiên chia sẻ bản phối của bạn lên Thư viện Khám phá!"
              : "Thử đổi từ khóa tìm kiếm hoặc chọn thể loại khác."}
          </p>
          {source === "community" ? (
            <button
              type="button"
              className="ex-btn ex-btn-primary ex-btn-sm"
              onClick={() => {
                if (!auth?.access) onAuth();
                else setPublishOpen(true);
              }}
            >
              + Đăng bản phối đầu tiên
            </button>
          ) : (
            <button
              type="button"
              className="ex-btn ex-btn-sm"
              onClick={() => {
                setSource("all");
                setGenre("all");
                setLevel("all");
                setSearch("");
              }}
            >
              Đặt lại bộ lọc
            </button>
          )}
        </div>
      ) : (
        <div className="ex-grid">
          {items.map(item => (
            <article key={item.id} className={`ex-card ${item.kind === "classic" ? "is-classic" : ""}`}>
              <div className="ex-card-head">
                <div className="ex-badges">
                  <span className={`ex-pill ${item.kind === "classic" ? "ex-pill-accent" : "ex-pill-lavender"}`}>
                    {item.kind === "classic" ? "Bài mẫu Cổ điển" : "Cộng đồng"}
                  </span>
                  <span className="ex-pill">{EXPLORE_GENRE_LABELS[item.genre] ?? item.genre}</span>
                  {item.difficulty_level && (
                    <span className="ex-pill ex-pill-ok">
                      {EXPLORE_LEVEL_LABELS[item.difficulty_level] ?? item.difficulty_level}
                    </span>
                  )}
                </div>

                <h2 className="ex-card-title" onClick={() => setDetailItem(item)}>
                  {item.title}
                </h2>
                <div className="ex-card-author">
                  {item.composer ? `${item.composer} · ` : ""}
                  {item.kind === "classic" ? "Public Domain · Số ngón 1–5" : `Đăng bởi ${item.author_name}`}
                </div>
                {item.description && <p className="ex-card-desc">{item.description}</p>}
              </div>

              <div>
                <div className="ex-meta-strip">
                  {item.key_label && <span>{item.key_label}</span>}
                  <span>♩ {item.bpm}</span>
                  <span>{formatClock(item.duration_sec)}</span>
                  <span>▶ {item.plays_count}</span>
                  {item.top_score != null && (
                    <span>
                      Top: <b>{item.top_score}/100</b>
                    </span>
                  )}
                </div>

                <div className="ex-card-foot">
                  <div className="ex-card-foot-left">
                    <button
                      type="button"
                      className="ex-btn ex-btn-primary ex-btn-sm"
                      onClick={() => handlePlay(item)}
                    >
                      ▶ Tập ngay
                    </button>
                    {item.allow_clone && (
                      <button
                        type="button"
                        className="ex-btn ex-btn-sm"
                        disabled={cloningId === item.id}
                        onClick={() => void handleClone(item)}
                        title="Lưu bản phối vào Studio để chỉnh sửa MIDI và chuyển soạn 4 trình độ (0 credit)"
                      >
                        {cloningId === item.id ? "Đang lưu…" : "Lưu Studio"}
                      </button>
                    )}
                  </div>

                  <div className="ex-card-foot-right">
                    <button
                      type="button"
                      className="ex-btn ex-btn-ghost ex-btn-icon"
                      onClick={() => setDetailItem(item)}
                      title="Xem bảng xếp hạng AI Piano Coach & chi tiết"
                    >
                      BXH{item.player_count ? ` (${item.player_count})` : ""}
                    </button>
                    <button
                      type="button"
                      className={`ex-btn ex-btn-icon ${item.liked_by_me ? "ex-btn-liked" : ""}`}
                      onClick={() => void handleToggleLike(item)}
                      aria-label="Thích bản phối"
                    >
                      {item.liked_by_me ? "♥" : "♡"} {item.likes_count}
                    </button>
                    {item.is_mine && item.kind === "community" && (
                      <button
                        type="button"
                        className="ex-btn ex-btn-ghost ex-btn-icon"
                        onClick={() => setUnpublishTarget(item)}
                        title="Gỡ khỏi Thư viện Khám phá"
                      >
                        Gỡ
                      </button>
                    )}
                  </div>
                </div>
              </div>
            </article>
          ))}
        </div>
      )}

      {detailItem && (
        <ExploreDetailModal
          item={detailItem}
          cloning={cloningId === detailItem.id}
          onClose={() => setDetailItem(null)}
          onPlay={handlePlay}
          onClone={it => void handleClone(it)}
          onToggleLike={it => void handleToggleLike(it)}
        />
      )}

      {publishOpen && (
        <PublishArrangementModal
          projects={projects}
          onClose={() => setPublishOpen(false)}
          onPublished={item => {
            setPublishOpen(false);
            setSource("community");
            void refreshExplore();
            setNotice({ text: `Đã đăng "${item.title}" lên Thư viện Khám phá!` });
          }}
        />
      )}

      <ConfirmModal
        open={Boolean(unpublishTarget)}
        tone="danger"
        title="Gỡ bản phối khỏi Thư viện Khám phá?"
        message={`Bản phối "${unpublishTarget?.title ?? ""}" sẽ không còn hiển thị công khai (dự án gốc trong Studio của bạn vẫn được giữ nguyên).`}
        confirmLabel="Gỡ công khai"
        busy={busyDelete}
        onClose={() => setUnpublishTarget(null)}
        onConfirm={() => void handleUnpublish()}
      />
    </div>
  );
}

