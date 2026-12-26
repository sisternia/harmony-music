import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { formatClock } from "@/components/common";
import type { HandSize } from "../../studio/api";
import {
  EXPLORE_GENRE_LABELS,
  EXPLORE_LEVEL_LABELS,
  exploreApi,
  type ExploreItem,
} from "../api";

type Props = {
  item: ExploreItem;
  cloning: boolean;
  onClose: () => void;
  onPlay: (item: ExploreItem, handSize: HandSize) => void;
  onClone: (item: ExploreItem) => void;
  onToggleLike: (item: ExploreItem) => void;
};

export function ExploreDetailModal({
  item,
  cloning,
  onClose,
  onPlay,
  onClone,
  onToggleLike,
}: Props) {
  const [handSize, setHandSize] = useState<HandSize>(
    item.hand_size === "small" || item.hand_size === "large" ? item.hand_size : "medium",
  );

  const detailQuery = useQuery({
    queryKey: ["explore-detail", item.id],
    queryFn: () => exploreApi.detail(item.id),
    retry: false,
  });

  const liveItem = detailQuery.data?.item ?? item;
  const leaderboard = detailQuery.data?.leaderboard ?? [];
  const myBest = detailQuery.data?.my_best ?? null;

  return (
    <div
      className="ex-modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={`Chi tiết bản phối ${liveItem.title}`}
      onClick={onClose}
    >
      <div className="ex-modal" onClick={e => e.stopPropagation()}>
        <div className="ex-modal-head">
          <div>
            <span className="ex-eyebrow">
              {liveItem.kind === "classic" ? "BÀI MẪU CỔ ĐIỂN · PUBLIC DOMAIN" : "BẢN PHỐI CỘNG ĐỒNG"}
            </span>
            <h3>{liveItem.title}</h3>
          </div>
          <button type="button" className="ex-modal-close" onClick={onClose} aria-label="Đóng">
            ×
          </button>
        </div>

        <div className="ex-modal-body">
          <div className="ex-badges">
            <span className="ex-pill ex-pill-accent">
              {EXPLORE_GENRE_LABELS[liveItem.genre] ?? liveItem.genre}
            </span>
            {liveItem.difficulty_level && (
              <span className="ex-pill ex-pill-lavender">
                {EXPLORE_LEVEL_LABELS[liveItem.difficulty_level] ?? liveItem.difficulty_level}
              </span>
            )}
            {liveItem.composer && <span className="ex-pill">Tác giả: {liveItem.composer}</span>}
            {liveItem.kind === "community" && <span className="ex-pill">Đăng bởi: {liveItem.author_name}</span>}
          </div>

          {liveItem.description && <p className="ex-subtitle">{liveItem.description}</p>}

          <div className="ex-kpi-row">
            <div className="ex-kpi-box">
              <b>{liveItem.key_label || "—"}</b>
              <span>Giọng bài</span>
            </div>
            <div className="ex-kpi-box">
              <b>♩ {liveItem.bpm}</b>
              <span>Nhịp độ · {formatClock(liveItem.duration_sec)}</span>
            </div>
            <div className="ex-kpi-box">
              <b>{liveItem.difficulty_score != null ? `${liveItem.difficulty_score}/10` : "—"}</b>
              <span>Độ khó</span>
            </div>
            <div className="ex-kpi-box">
              <b>{liveItem.ergonomic_score != null ? `${Math.round(liveItem.ergonomic_score)}/100` : "—"}</b>
              <span>Thuận tay (1–5)</span>
            </div>
          </div>

          <div className="ex-hand-row">
            <span>Cỡ bàn tay đánh số ngón khi mở đàn:</span>
            <div className="ex-seg" role="group" aria-label="Chọn cỡ bàn tay">
              {(
                [
                  ["small", "Tay nhỏ"],
                  ["medium", "Tay vừa"],
                  ["large", "Tay lớn"],
                ] as const
              ).map(([val, lbl]) => (
                <button
                  key={val}
                  type="button"
                  className={handSize === val ? "active" : ""}
                  onClick={() => setHandSize(val)}
                >
                  {lbl}
                </button>
              ))}
            </div>
          </div>

          <div className="ex-lb-section">
            <div className="ex-lb-head">
              <h4>Bảng xếp hạng AI Piano Coach (Top 10)</h4>
              <span className="ex-card-author">
                {detailQuery.isLoading
                  ? "Đang tải…"
                  : `${detailQuery.data?.total_players ?? 0} người chơi đã ghi điểm`}
              </span>
            </div>

            {myBest && (
              <div className="ex-pill ex-pill-ok">
                Thành tích tốt nhất của bạn: Hạng #{myBest.rank} · {myBest.score_total}/100 điểm ({Math.round(myBest.speed * 100)}%)
              </div>
            )}

            {leaderboard.length === 0 ? (
              <div className="ex-empty">
                <p>Chưa có ai ghi điểm bài này. Bấm &ldquo;Luyện trên Đàn 88 phím&rdquo; để trở thành Top 1 đầu tiên!</p>
              </div>
            ) : (
              <div className="ex-lb-list">
                {leaderboard.map(entry => (
                  <div key={`${entry.user_id}-${entry.rank}`} className={`ex-lb-row ${entry.rank <= 3 ? "is-top" : ""}`}>
                    <div className="ex-lb-left">
                      <span className="ex-rank">#{entry.rank}</span>
                      <div>
                        <div className="ex-lb-name">{entry.display_name}</div>
                        <div className="ex-lb-sub">
                          {entry.mode === "flow" ? "Chấm điểm nhịp" : "Chờ bấm đúng"} ·{" "}
                          {Math.round(entry.speed * 100)}% tốc độ · Cao độ {entry.pitch_accuracy}% · Chuỗi {entry.max_streak}
                        </div>
                      </div>
                    </div>
                    <span className="ex-lb-score">{entry.score_total}/100</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        <div className="ex-modal-foot">
          <button
            type="button"
            className={`ex-btn ex-btn-sm ${liveItem.liked_by_me ? "ex-btn-liked" : ""}`}
            onClick={() => onToggleLike(liveItem)}
          >
            {liveItem.liked_by_me ? "♥" : "♡"} {liveItem.likes_count}
          </button>

          <div className="ex-modal-foot-right">
            {liveItem.allow_clone && (
              <button
                type="button"
                className="ex-btn ex-btn-sm"
                disabled={cloning}
                onClick={() => onClone(liveItem)}
                title="Lưu về Studio với 4 trình độ"
              >
                {cloning ? "Đang lưu…" : "Lưu Studio"}
              </button>
            )}
            <button
              type="button"
              className="ex-btn ex-btn-primary ex-btn-sm"
              onClick={() => onPlay(liveItem, handSize)}
              title="Luyện trên đàn 88 phím"
            >
              ▶ Tập ngay
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

