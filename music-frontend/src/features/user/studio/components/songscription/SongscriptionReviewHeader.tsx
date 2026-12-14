import type { RefObject } from "react";
import { formatClock } from "@/components/common";
import type { RetranscribeLineResult, SongscriptionItem, SongscriptionSegment } from "../../api";
import {
  computeReviewStats,
  exportTranscriptFiles,
  type ExportPolicy,
} from "../../utils/lyricsUtils";

type ReviewStats = ReturnType<typeof computeReviewStats>;
type Exporters = ReturnType<typeof exportTranscriptFiles>;

interface SongscriptionReviewHeaderProps {
  activeItem: SongscriptionItem;
  audioDuration: number;
  avgConfidence: number | null;
  multiStream: boolean;
  dirty: boolean;
  savingAll: boolean;
  reviewStats: ReviewStats;
  retranscribingTarget: "all" | number | null;
  aiRefineResults: RetranscribeLineResult[];
  aiRefineImprovedCount: number;
  aiRefineOpen: boolean;
  aiRefineMenuRef: RefObject<HTMLDivElement | null>;
  exportMenuOpen: boolean;
  exportMenuRef: RefObject<HTMLDivElement | null>;
  exportPolicy: ExportPolicy;
  exporters: Exporters;
  moreMenuOpen: boolean;
  moreMenuRef: RefObject<HTMLDivElement | null>;
  copied: boolean;
  realigning: boolean;
  youtubeVideoId: string | null;
  draftSegments: SongscriptionSegment[];
  formError: string;
  ytLinkEditorOpen: boolean;
  ytLinkDraft: string;
  savingYtLink: boolean;
  onSaveAll: () => void;
  onNextFlagged: () => void;
  onRetranscribeAllFlagged: () => void;
  onToggleAiRefineOpen: () => void;
  onDismissAiRefine: () => void;
  onCloseAiRefine: () => void;
  onJumpToRefinedLine: (segId: number) => void;
  onUndoAiRefineLine: (res: RetranscribeLineResult) => void;
  onToggleExportMenu: () => void;
  onCloseExportMenu: () => void;
  onChangeExportPolicy: (pol: ExportPolicy) => void;
  onToggleMoreMenu: () => void;
  onCopyScript: () => void;
  onRealignFromEditor: () => void;
  onToggleYoutubeEditor: () => void;
  onRetryOverwrite: () => void;
  onDismissError: () => void;
  onChangeYtLinkDraft: (val: string) => void;
  onSaveYoutubeLink: () => void;
  onCloseYoutubeEditor: () => void;
}

export function SongscriptionReviewHeader({
  activeItem,
  audioDuration,
  avgConfidence,
  multiStream,
  dirty,
  savingAll,
  reviewStats,
  retranscribingTarget,
  aiRefineResults,
  aiRefineImprovedCount,
  aiRefineOpen,
  aiRefineMenuRef,
  exportMenuOpen,
  exportMenuRef,
  exportPolicy,
  exporters,
  moreMenuOpen,
  moreMenuRef,
  copied,
  realigning,
  youtubeVideoId,
  draftSegments,
  formError,
  ytLinkEditorOpen,
  ytLinkDraft,
  savingYtLink,
  onSaveAll,
  onNextFlagged,
  onRetranscribeAllFlagged,
  onToggleAiRefineOpen,
  onDismissAiRefine,
  onCloseAiRefine,
  onJumpToRefinedLine,
  onUndoAiRefineLine,
  onToggleExportMenu,
  onCloseExportMenu,
  onChangeExportPolicy,
  onToggleMoreMenu,
  onCopyScript,
  onRealignFromEditor,
  onToggleYoutubeEditor,
  onRetryOverwrite,
  onDismissError,
  onChangeYtLinkDraft,
  onSaveYoutubeLink,
  onCloseYoutubeEditor,
}: SongscriptionReviewHeaderProps) {
  return (
    <>
      <div className="ss-review-header">
        <div className="ss-review-header-info">
          <h2>{activeItem.title}</h2>
          <div className="ss-meta-strip" aria-label="Thông tin bản lời">
            <span className="ss-meta-main">
              {activeItem.transcript?.alignment_method === "word"
                ? "Đồng bộ từng từ"
                : "Đồng bộ theo câu"}
              {activeItem.transcript?.language_name && ` · ${activeItem.transcript.language_name}`}
            </span>
            <span className="ss-meta-detail">
              {formatClock(audioDuration || activeItem.duration || 0)}
            </span>
            {avgConfidence !== null && (
              <span
                className="ss-meta-detail"
                title="Điểm xác suất ASR trung bình (chỉ tính trên các câu có điểm ASR, không phải độ chính xác đã kiểm định)"
              >
                Điểm ASR TB {Math.round(avgConfidence * 100)}%
              </span>
            )}
            {activeItem.transcript?.is_multilingual && (
              <span className="ss-meta-note">Đa ngôn ngữ</span>
            )}
            {multiStream && (
              <span className="ss-meta-note">Đa luồng</span>
            )}
            {activeItem.transcript?.multi_singer_separation?.available && (
              <span
                className="ss-meta-note"
                title={activeItem.transcript.multi_singer_separation.note || "Đã tách giọng chính và giọng bè / ad-lib"}
              >
                Lead / Backing
              </span>
            )}
          </div>
        </div>

        <div className="ss-header-actions">
          {dirty ? (
            <button
              type="button"
              className="ss-primary-btn"
              disabled={savingAll}
              onClick={onSaveAll}
            >
              {savingAll ? "Đang lưu…" : "✓ Lưu chỉnh sửa"}
            </button>
          ) : reviewStats.needsReview > 0 ? (
            <button
              type="button"
              className="ss-primary-btn"
              onClick={onNextFlagged}
            >
              Kiểm tra câu tiếp theo → ({reviewStats.needsReview})
            </button>
          ) : (
            <span className="ss-all-reviewed-pill">✓ Đã duyệt xong tất cả</span>
          )}

          {reviewStats.needsReview > 0 && (
            <button
              type="button"
              className="ss-secondary-btn ss-ai-reread-btn"
              disabled={retranscribingTarget !== null || savingAll}
              onClick={onRetranscribeAllFlagged}
              title="Dùng AI đa lượt (Beam x8 + giọng tách thuần + ngữ cảnh câu lân cận) để đọc lại chính xác tất cả các câu đang bị đánh dấu Cần kiểm tra"
            >
              {retranscribingTarget === "all"
                ? "⏳ AI đang đọc lại…"
                : `✦ AI đọc lại câu cần kiểm tra (${reviewStats.needsReview})`}
            </button>
          )}

          {aiRefineResults.length > 0 && (
            <div className="ss-refine-menu-wrap" ref={aiRefineMenuRef}>
              <div className={`ss-refine-trigger-group ${aiRefineOpen ? "is-open" : ""}`}>
                <button
                  type="button"
                  className="ss-refine-trigger-btn"
                  aria-haspopup="dialog"
                  aria-expanded={aiRefineOpen}
                  onClick={onToggleAiRefineOpen}
                  title="Xem bảng kết quả AI vừa đọc lại"
                >
                  <span>✦ Kết quả đọc lại</span>
                  <span className={`ss-refine-badge ${aiRefineImprovedCount > 0 ? "is-improved" : ""}`}>
                    {aiRefineImprovedCount > 0
                      ? `${aiRefineImprovedCount}/${aiRefineResults.length}`
                      : aiRefineResults.length}
                  </span>
                </button>
                <button
                  type="button"
                  className="ss-refine-dismiss-btn"
                  aria-label="Xóa thông báo kết quả AI đọc lại"
                  title="Xóa kết quả đọc lại"
                  onClick={onDismissAiRefine}
                >
                  ×
                </button>
              </div>

              {aiRefineOpen && (
                <div
                  className="ss-refine-popover"
                  role="dialog"
                  aria-label="Kết quả AI đọc lại"
                >
                  <div className="ss-refine-popover-head">
                    <div className="ss-refine-popover-title">
                      <strong>✦ Kết quả AI đọc lại</strong>
                      <span>
                        {aiRefineResults.length} câu · {aiRefineImprovedCount} cải thiện
                      </span>
                    </div>
                    <button
                      type="button"
                      className="ss-refine-popover-close"
                      aria-label="Thu gọn bảng kết quả"
                      title="Thu gọn"
                      onClick={onCloseAiRefine}
                    >
                      ×
                    </button>
                  </div>

                  <div className="ss-refine-popover-list">
                    {aiRefineResults.map(r => {
                      const seg = draftSegments.find(s => s.id === r.id);
                      const hasConf = r.old_confidence > 0 || r.new_confidence > 0;
                      return (
                        <div
                          key={r.id}
                          className={`ss-refine-card ${r.improved ? "is-improved" : ""}`}
                          title={r.variant || undefined}
                        >
                          <div className="ss-refine-card-top">
                            <button
                              type="button"
                              className="ss-refine-jump-btn"
                              onClick={() => onJumpToRefinedLine(r.id)}
                              title={`Đi tới câu #${r.id}`}
                            >
                              <span className="ss-refine-id">Câu #{r.id}</span>
                              {seg && (
                                <span className="ss-refine-time">{formatClock(seg.start)}</span>
                              )}
                            </button>
                            <div className="ss-refine-card-tags">
                              {hasConf && (
                                <span className="ss-refine-conf">
                                  {Math.round(r.old_confidence * 100)}% →{" "}
                                  <strong>{Math.round(r.new_confidence * 100)}%</strong>
                                </span>
                              )}
                              {r.auto_resolved ? (
                                <span className="ss-status-chip verified">✓ Đạt chuẩn</span>
                              ) : !r.changed ? (
                                <span className="ss-refine-kept-tag">Giữ nguyên</span>
                              ) : null}
                            </div>
                          </div>

                          <button
                            type="button"
                            className="ss-refine-diff"
                            onClick={() => onJumpToRefinedLine(r.id)}
                          >
                            {r.changed ? (
                              <>
                                <span className="ss-refine-old">{r.old_text}</span>
                                <span className="ss-refine-arrow" aria-hidden="true">→</span>
                                <span className="ss-refine-new">{r.new_text}</span>
                              </>
                            ) : (
                              <span className="ss-refine-same">{r.new_text}</span>
                            )}
                          </button>

                          {r.changed && (
                            <div className="ss-refine-card-actions">
                              <button
                                type="button"
                                className="ss-refine-undo-btn"
                                onClick={() => onUndoAiRefineLine(r)}
                              >
                                ↶ Hoàn tác
                              </button>
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>

                  <div className="ss-refine-popover-foot">
                    <span>Nhấp vào câu để đi tới dòng</span>
                    <button
                      type="button"
                      className="ss-link-btn"
                      onClick={onDismissAiRefine}
                    >
                      Xóa thông báo
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}

          <div className="ss-menu-wrap" ref={exportMenuRef}>
            <button
              type="button"
              className="ss-secondary-btn"
              aria-haspopup="menu"
              aria-expanded={exportMenuOpen}
              onClick={onToggleExportMenu}
            >
              Xuất lời bài hát ▾
            </button>
            {exportMenuOpen && (
              <>
                <div className="ss-sheet-backdrop" aria-hidden="true" onClick={onCloseExportMenu} />
                <div className="ss-dropdown-menu ss-export-menu" role="menu" aria-label="Định dạng xuất lời bài hát">
                  <div className="ss-sheet-head">
                    <span>Xuất lời bài hát</span>
                    <button type="button" className="ss-sheet-close" aria-label="Đóng" onClick={onCloseExportMenu}>
                      ✕
                    </button>
                  </div>
                  <div className="ss-export-policy-box" role="group" aria-label="Chính sách nội dung khi xuất">
                  <span className="ss-export-policy-title">Chính sách xuất TXT/LRC/SRT</span>
                  <div className="ss-export-policy-pills">
                    {(
                      [
                        ["main_only", "Chỉ lời chính"],
                        ["with_adlib", "Gồm ad-lib"],
                        ["merged_labeled", "Gộp có nhãn luồng"],
                        ["per_stream", "Riêng từng luồng"],
                      ] as [ExportPolicy, string][]
                    ).map(([pol, lbl]) => (
                      <button
                        key={pol}
                        type="button"
                        className={`ss-policy-pill ${exportPolicy === pol ? "on" : ""}`}
                        aria-pressed={exportPolicy === pol}
                        disabled={pol === "per_stream" && !exporters.multiStream}
                        onClick={() => onChangeExportPolicy(pol)}
                      >
                        {lbl}
                      </button>
                    ))}
                  </div>
                </div>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    exporters.exportTxt(true, exportPolicy);
                    onCloseExportMenu();
                  }}
                >
                  <strong>TXT — Văn bản lời bài hát</strong>
                  <small>Văn bản thuần UTF-8 theo chính sách đã chọn</small>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    exporters.exportLrc(exportPolicy);
                    onCloseExportMenu();
                  }}
                >
                  <strong>LRC — Lời đồng bộ theo câu</strong>
                  <small>Dấu thời gian [mm:ss.xx] cho trình phát nhạc</small>
                </button>
                {exporters.hasWordTimings && (
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      exporters.exportEnhancedLrc(exportPolicy);
                      onCloseExportMenu();
                    }}
                  >
                    <strong>Enhanced LRC — Đồng bộ từng chữ</strong>
                    <small>Kèm thẻ &lt;mm:ss.xx&gt; theo từng từ (không ép cho humming)</small>
                  </button>
                )}
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    exporters.exportSrt(exportPolicy);
                    onCloseExportMenu();
                  }}
                >
                  <strong>SRT — Phụ đề video</strong>
                  <small>Chuẩn SubRip (hiển thị câu chồng nhau tùy thuộc trình phát)</small>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    exporters.exportJson({
                      schema_version: activeItem.transcript?.schema_version ?? 2,
                      mode: activeItem.transcript?.mode,
                      alignment_method: activeItem.transcript?.alignment_method,
                      streams: activeItem.transcript?.streams,
                      multi_singer_separation: activeItem.transcript?.multi_singer_separation,
                      raw_asr_segments: activeItem.transcript?.raw_asr_segments,
                      diagnostics: activeItem.transcript?.diagnostics,
                    });
                    onCloseExportMenu();
                  }}
                >
                  <strong>JSON — Dữ liệu đầy đủ (bảo toàn 100%)</strong>
                  <small>Giữ đủ stream, event_type, overlap, raw ASR &amp; provenance</small>
                </button>
              </div>
              </>
            )}
          </div>

          <div className="ss-menu-wrap" ref={moreMenuRef}>
            <button
              type="button"
              className="ss-icon-menu-btn"
              aria-haspopup="menu"
              aria-expanded={moreMenuOpen}
              aria-label="Tác vụ khác"
              title="Tác vụ khác (Sao chép, Đồng bộ lại, Trích xuất lại)"
              onClick={onToggleMoreMenu}
            >
              ⋯
            </button>
            {moreMenuOpen && (
              <>
                <div className="ss-sheet-backdrop" aria-hidden="true" onClick={onToggleMoreMenu} />
                <div className="ss-dropdown-menu" role="menu" aria-label="Tác vụ bổ sung">
                  <div className="ss-sheet-head">
                    <span>Tác vụ khác</span>
                    <button type="button" className="ss-sheet-close" aria-label="Đóng" onClick={onToggleMoreMenu}>
                      ✕
                    </button>
                  </div>
                  <button type="button" role="menuitem" onClick={onCopyScript}>
                  <strong>{copied ? "✓ Đã sao chép" : "Sao chép toàn bộ lời"}</strong>
                  <small>Chép nhanh vào bộ nhớ tạm</small>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  disabled={realigning}
                  onClick={onRealignFromEditor}
                >
                  <strong>{realigning ? "Đang đồng bộ lại…" : "⇄ Đồng bộ lại dấu thời gian"}</strong>
                  <small>Giữ nguyên câu chữ đã sửa, căn lại thời gian (dùng cache giọng hát)</small>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={onToggleYoutubeEditor}
                >
                  <strong>{youtubeVideoId ? "📺 Đổi / gỡ link YouTube" : "📺 Gắn link YouTube"}</strong>
                  <small>
                    {youtubeVideoId
                      ? "Thay đổi hoặc tắt giao diện xem video YouTube"
                      : "Mở giao diện xem video YouTube đồng bộ bên cạnh lời hát"}
                  </small>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={onRetryOverwrite}
                >
                  <strong>↻ Chạy lại AI trích xuất</strong>
                  <small>Tạo lại bản lời mới từ âm thanh gốc (sẽ hỏi xác nhận nếu đã sửa)</small>
                </button>
              </div>
              </>
            )}
          </div>
        </div>
      </div>

      {formError && (
        <div className="ss-inline-alert" role="alert">
          <span>{formError}</span>
          <button type="button" onClick={onDismissError} aria-label="Đóng thông báo lỗi">
            ×
          </button>
        </div>
      )}

      {ytLinkEditorOpen && (
        <div className="ss-yt-link-box" role="region" aria-label="Gắn liên kết YouTube">
          <input
            type="url"
            value={ytLinkDraft}
            onChange={e => onChangeYtLinkDraft(e.target.value)}
            placeholder="Dán link YouTube (https://www.youtube.com/watch?v=... hoặc để trống để gỡ)"
            aria-label="Đường dẫn video YouTube"
            onKeyDown={e => {
              if (e.key === "Enter") {
                e.preventDefault();
                onSaveYoutubeLink();
              }
            }}
          />
          <button
            type="button"
            className="ss-primary-btn"
            disabled={savingYtLink}
            onClick={onSaveYoutubeLink}
          >
            {savingYtLink ? "Đang lưu…" : "Áp dụng"}
          </button>
          <button
            type="button"
            className="ss-secondary-btn"
            disabled={savingYtLink}
            onClick={onCloseYoutubeEditor}
          >
            Hủy
          </button>
        </div>
      )}
    </>
  );
}

