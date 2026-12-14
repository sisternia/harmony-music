import type { RefObject } from "react";
import { formatClock } from "@/components/common";
import type { ReviewStatus, SongscriptionSegment } from "../../api";
import { getWordPlaybackState } from "../../utils/lyricsPlayback";
import {
  computeReviewStats,
  getEffectiveEventType,
  getEffectiveReviewStatus,
} from "../../utils/lyricsUtils";
import type { ReviewFilter, YtPanelTab } from "./types";

type ReviewStats = ReturnType<typeof computeReviewStats>;

interface SongscriptionLyricsPanelProps {
  ytPanelTab: YtPanelTab;
  reviewFilter: ReviewFilter;
  searchQuery: string;
  draftSegments: SongscriptionSegment[];
  filteredSegments: SongscriptionSegment[];
  reviewStats: ReviewStats;
  categoryCounts: { adlib: number; overlap: number; multiStream: boolean };
  undoCount: number;
  redoCount: number;
  listScrollRef: RefObject<HTMLDivElement | null>;
  playing: boolean;
  autoFollow: boolean;
  showChords: boolean;
  showWordHighlight: boolean;
  highlightTime: number;
  playingSegmentIds: Set<number>;
  ytEditingSegId: number | null;
  segIndexById: Map<number, number>;
  karaokeWordsBySegId: Map<number, SongscriptionSegment["words"]>;
  savingAll: boolean;
  dirty: boolean;
  retranscribingTarget: "all" | number | null;
  onSelectTab: (tab: YtPanelTab) => void;
  onChangeReviewFilter: (filter: ReviewFilter) => void;
  onChangeSearchQuery: (q: string) => void;
  onUndo: () => void;
  onRedo: () => void;
  onDisableAutoFollow: () => void;
  onInsertFirstLine: () => void;
  onResetFilters: () => void;
  onSelectAndSeekLine: (seg: SongscriptionSegment, autoPlay: boolean) => void;
  onToggleEditLine: (segId: number, isCurrentlyEditing: boolean) => void;
  onUpdateLineText: (segId: number, text: string) => void;
  onMarkLineReviewStatus: (segId: number, status: ReviewStatus, advanceToNextFlagged: boolean) => void;
  onRetranscribeLine: (segId: number, language?: string) => void;
  onSaveAll: () => void;
  onSplitLine: (realIdx: number) => void;
  onMergeWithNext: (realIdx: number) => void;
  onDeleteLine: (realIdx: number) => void;
}

export function SongscriptionLyricsPanel({
  ytPanelTab,
  reviewFilter,
  searchQuery,
  draftSegments,
  filteredSegments,
  reviewStats,
  categoryCounts,
  undoCount,
  redoCount,
  listScrollRef,
  playing,
  autoFollow,
  showChords,
  showWordHighlight,
  highlightTime,
  playingSegmentIds,
  ytEditingSegId,
  segIndexById,
  karaokeWordsBySegId,
  savingAll,
  dirty,
  retranscribingTarget,
  onSelectTab,
  onChangeReviewFilter,
  onChangeSearchQuery,
  onUndo,
  onRedo,
  onDisableAutoFollow,
  onInsertFirstLine,
  onResetFilters,
  onSelectAndSeekLine,
  onToggleEditLine,
  onUpdateLineText,
  onMarkLineReviewStatus,
  onRetranscribeLine,
  onSaveAll,
  onSplitLine,
  onMergeWithNext,
  onDeleteLine,
}: SongscriptionLyricsPanelProps) {
  return (
    <aside className="ss-yt-panel-col" aria-label="Danh sách lời bài hát đồng bộ">
      <div className="ss-yt-tabs" role="tablist" aria-label="Chế độ bảng lời">
        <button
          type="button"
          role="tab"
          className={`ss-yt-tab ${ytPanelTab === "lyrics" ? "active" : ""}`}
          aria-selected={ytPanelTab === "lyrics"}
          onClick={() => onSelectTab("lyrics")}
        >
          <span>Lời hát</span>
          <span className="ss-yt-tab-count">{draftSegments.length}</span>
        </button>
        <button
          type="button"
          role="tab"
          className={`ss-yt-tab ${ytPanelTab === "review" ? "active" : ""}`}
          aria-selected={ytPanelTab === "review"}
          onClick={() => onSelectTab("review")}
        >
          <span>Rà soát</span>
          <span className="ss-yt-tab-count">{reviewStats.needsReview}</span>
        </button>
        <button
          type="button"
          role="tab"
          className={`ss-yt-tab ${ytPanelTab === "plain" ? "active" : ""}`}
          aria-selected={ytPanelTab === "plain"}
          onClick={() => onSelectTab("plain")}
        >
          <span>Văn bản</span>
        </button>
      </div>

      {ytPanelTab !== "plain" && (
        <div className="ss-yt-panel-tools">
          <div className="ss-yt-panel-search-row">
            <input
              className="songscription-search ss-search-input"
              value={searchQuery}
              onChange={e => onChangeSearchQuery(e.target.value)}
              placeholder="Tìm câu hát, hợp âm…"
              aria-label="Tìm câu hát"
            />
            <div className="ss-undo-group">
              <button
                type="button"
                disabled={!undoCount}
                onClick={onUndo}
                title="Hoàn tác (Ctrl+Z)"
                aria-label="Hoàn tác"
              >
                ↶
              </button>
              <button
                type="button"
                disabled={!redoCount}
                onClick={onRedo}
                title="Làm lại (Ctrl+Shift+Z)"
                aria-label="Làm lại"
              >
                ↷
              </button>
            </div>
          </div>

          {ytPanelTab === "review" && (
            <div className="ss-yt-filter-strip" role="tablist" aria-label="Bộ lọc rà soát">
              {(
                [
                  ["all", "Tất cả", reviewStats.total],
                  ["needs_review", "Cần kiểm tra", reviewStats.needsReview],
                  ["adlib", "Ad-lib", categoryCounts.adlib],
                  ["overlap", "Chồng giọng", categoryCounts.overlap],
                  ["edited", "Đã sửa", reviewStats.edited],
                ] as [ReviewFilter, string, number][]
              ).map(([key, label, count]) => (
                <button
                  key={key}
                  type="button"
                  role="tab"
                  className="ss-yt-filter-pill"
                  aria-selected={reviewFilter === key}
                  onClick={() => onChangeReviewFilter(key)}
                >
                  {label} ({count})
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      <div
        className={`ss-yt-panel-scroll ${ytPanelTab === "plain" ? "is-plain" : ""}`}
        ref={listScrollRef}
        onWheel={() => {
          if (playing && autoFollow) onDisableAutoFollow();
        }}
      >
        {!draftSegments.length ? (
          <div className="songscription-no-lyrics">
            <p>Chưa có dòng lời nào cho bài hát này.</p>
            <button type="button" className="ss-secondary-btn" onClick={onInsertFirstLine}>
              ＋ Thêm dòng lời
            </button>
          </div>
        ) : ytPanelTab === "plain" ? (
          <div className="songscription-plain-text">
            {draftSegments
              .map(s => (s.section ? `[${s.section}]\n${s.text.trim()}` : s.text.trim()))
              .filter(Boolean)
              .join("\n")}
          </div>
        ) : !filteredSegments.length ? (
          <div className="songscription-no-lyrics">
            <p>Không có câu hát nào khớp bộ lọc.</p>
            <button type="button" className="ss-secondary-btn" onClick={onResetFilters}>
              Xem tất cả ({draftSegments.length})
            </button>
          </div>
        ) : (
          filteredSegments.map(seg => {
            const realIdx = segIndexById.get(seg.id) ?? -1;
            const karaokeWords = karaokeWordsBySegId.get(seg.id) ?? seg.words ?? [];
            const isPlayingRow = playingSegmentIds.has(seg.id);
            const isEditingRow = seg.id === ytEditingSegId;
            const status = getEffectiveReviewStatus(seg);
            const evType = getEffectiveEventType(seg);

            return (
              <div
                key={seg.id}
                data-seg-id={seg.id}
                className={`ss-yt-row ${isPlayingRow ? "is-playing" : ""} ${isEditingRow ? "is-selected" : ""} event-${evType} ${seg.is_adlib ? "is-adlib" : ""}`}
                aria-current={isPlayingRow ? "true" : undefined}
              >
                <div className="ss-yt-row-head">
                  <span className={`ss-yt-dot status-${status}`} aria-hidden="true" />
                  <div
                    className="ss-yt-row-content"
                    role="button"
                    tabIndex={0}
                    onClick={() => onSelectAndSeekLine(seg, true)}
                    onKeyDown={e => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        onSelectAndSeekLine(seg, true);
                      }
                    }}
                  >
                    <div className="ss-yt-row-meta">
                      <span className="ss-yt-row-time">{formatClock(seg.start)}</span>
                      {seg.section && <span>[{seg.section}]</span>}
                      {showChords && seg.chord && <span className="line-chord-tag">{seg.chord}</span>}
                      {evType === "vocable" && (
                        <span className="ss-event-pill vocable">Vocalise</span>
                      )}
                      {evType === "humming" && (
                        <span className="ss-event-pill humming">Humming</span>
                      )}
                      {evType === "unknown_vocal" && (
                        <span className="ss-event-pill unknown">Nghi có vocal</span>
                      )}
                      {evType === "lyric" && seg.is_adlib === true && (
                        <span className="ss-event-pill adlib">Ad-lib</span>
                      )}
                    </div>
                    <div className="ss-yt-row-text">
                      {showWordHighlight &&
                      evType !== "humming" &&
                      evType !== "unknown_vocal" &&
                      karaokeWords.length > 0
                        ? karaokeWords.map((w, wi) => {
                            const nextWordStart =
                              wi + 1 < karaokeWords.length ? karaokeWords[wi + 1].start : null;
                            const wordState = getWordPlaybackState(w, highlightTime, nextWordStart);
                            return (
                              <span key={wi} className={`ss-lyric-word word-${wordState}`}>
                                {w.word}
                              </span>
                            );
                          })
                        : seg.text || (
                            <em className="ss-empty-line-hint">
                              {evType === "unknown_vocal"
                                ? "(Nghi có giọng hát — nhấp để nghe đối chiếu)"
                                : "(Dòng trống)"}
                            </em>
                          )}
                    </div>
                  </div>
                  <button
                    type="button"
                    className="ss-yt-row-edit-btn"
                    aria-label={isEditingRow ? "Đóng chỉnh sửa câu này" : "Chỉnh sửa câu này"}
                    title={isEditingRow ? "Đóng chỉnh sửa" : "Chỉnh sửa câu này"}
                    onClick={() => onToggleEditLine(seg.id, isEditingRow)}
                  >
                    {isEditingRow ? "▴" : "✎"}
                  </button>
                </div>

                {isEditingRow && (
                  <div className="ss-inline-editor">
                    <div className="ss-inline-text-wrap">
                      <input
                        className="ss-inline-text-input"
                        value={seg.text}
                        onChange={e => onUpdateLineText(seg.id, e.target.value)}
                        aria-label={`Sửa câu hát ${seg.id}`}
                      />
                    </div>
                    <div className="ss-inline-footer">
                      <div className="ss-inline-review-btns">
                        <button
                          type="button"
                          className="ss-confirm-line-btn"
                          disabled={savingAll}
                          onClick={() => onMarkLineReviewStatus(seg.id, "verified", true)}
                        >
                          ✓ Đã kiểm tra
                        </button>
                        <button
                          type="button"
                          className="ss-ai-reread-line-btn"
                          disabled={savingAll || retranscribingTarget !== null}
                          onClick={() => onRetranscribeLine(seg.id, seg.language ?? undefined)}
                        >
                          {retranscribingTarget === seg.id ? "⏳ Đang đọc…" : "✦ AI đọc lại"}
                        </button>
                        {dirty && (
                          <button
                            type="button"
                            className="ss-save-inline-btn"
                            disabled={savingAll}
                            onClick={onSaveAll}
                          >
                            Lưu
                          </button>
                        )}
                      </div>
                      <div className="ss-inline-struct-btns">
                        <button type="button" onClick={() => onSplitLine(realIdx)}>
                          ✂ Tách
                        </button>
                        <button
                          type="button"
                          disabled={realIdx >= draftSegments.length - 1}
                          onClick={() => onMergeWithNext(realIdx)}
                        >
                          ⊕ Gộp
                        </button>
                        <button
                          type="button"
                          className="danger"
                          disabled={draftSegments.length <= 1}
                          onClick={() => onDeleteLine(realIdx)}
                        >
                          × Xóa
                        </button>
                      </div>
                    </div>
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>
    </aside>
  );
}

