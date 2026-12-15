import { useRef, useState } from 'react';
import { formatClock, formatHandLabel } from '@/components/common';
import type { PracticeHistoryResponse, PracticeSessionRecord } from '../../studio/api';
import type { CoachSummary, LoopRange, WeakSpot } from '../hooks/usePianoCoach';
import type { PlaybackAudio } from '../hooks/usePianoPlayback';
import { exportPianoCoverVideo, type VideoAspect } from '../utils/exportPianoVideo';
import type { PianoExploreMeta, PianoSong } from '../utils/transcription';

function gradeBadge(score: number): { label: string; tone: 'ok' | 'warn' | 'danger' } {
  if (score >= 90) return { label: 'Xuất sắc · S', tone: 'ok' };
  if (score >= 78) return { label: 'Rất tốt · A', tone: 'ok' };
  if (score >= 60) return { label: 'Đạt yêu cầu · B', tone: 'warn' };
  return { label: 'Cần luyện thêm · C', tone: 'danger' };
}

export function CoachReportModal({
  open,
  summary,
  history,
  saving,
  exploreMeta,
  leaderboardEntry,
  onClose,
  onRetry,
  onDrillSpot,
}: {
  open: boolean;
  summary: CoachSummary | null;
  history: PracticeHistoryResponse | null;
  saving: boolean;
  exploreMeta?: PianoExploreMeta | null;
  leaderboardEntry?: {
    item_id: string;
    item_title: string;
    rank: number;
    total_players: number;
    is_new_best: boolean;
    score_total: number;
    best_score: number;
  } | null;
  onClose: () => void;
  onRetry: () => void;
  onDrillSpot: (spot: WeakSpot) => void;
}) {
  if (!open || !summary) return null;
  const badge = gradeBadge(summary.scoreTotal);
  const sessions: PracticeSessionRecord[] = history?.sessions ?? [];

  return (
    <div className="piano-modal-backdrop" role="dialog" aria-modal="true" aria-label="Báo cáo AI Piano Coach" onClick={onClose}>
      <div className="piano-modal-card" onClick={e => e.stopPropagation()}>
        <div className="piano-modal-head">
          <div>
            <span className="piano-modal-eyebrow">AI PIANO COACH · BÁO CÁO LUYỆN TẬP</span>
            <h3>Kết quả lượt đàn vừa xong</h3>
          </div>
          <button type="button" className="piano-modal-x" onClick={onClose} aria-label="Đóng">×</button>
        </div>

        <div className="coach-score-hero">
          <div className={`coach-score-ring tone-${badge.tone}`}>
            <strong>{summary.scoreTotal}</strong>
            <span>/100</span>
          </div>
          <div className="coach-score-meta">
            <span className={`coach-grade-pill tone-${badge.tone}`}>{badge.label}</span>
            <p className="coach-score-sub">
              {summary.mode === 'wait' ? 'Wait Mode (Chờ đúng nốt)' : 'Flow Challenge (Theo nhịp)'} ·{' '}
              {formatHandLabel(summary.practiceHand)} ·{' '}
              {Math.round(summary.speed * 100)}% tốc độ
            </p>
            <div className="coach-kpis">
              <div><b>{summary.pitchAccuracy}%</b><span>Cao độ</span></div>
              <div><b>{summary.avgTimingMs > 0 ? `${Math.round(summary.avgTimingMs)}ms` : '—'}</b><span>Lệch nhịp TB</span></div>
              <div><b>{summary.hits}</b><span>Nốt đúng</span></div>
              <div><b>{summary.maxStreak}</b><span>Chuỗi cao nhất</span></div>
            </div>
          </div>
        </div>

        {exploreMeta && (
          <div
            className={`coach-explore-banner ${leaderboardEntry ? 'is-ranked' : ''}`}
            role="status"
          >
            <strong>
              {saving
                ? `Đang cập nhật Bảng xếp hạng "${exploreMeta.title}"…`
                : leaderboardEntry
                  ? `Bảng xếp hạng "${exploreMeta.title}": Hạng #${leaderboardEntry.rank} / ${leaderboardEntry.total_players} người chơi${leaderboardEntry.is_new_best ? ' · Kỷ lục cá nhân mới!' : ''}`
                  : `Đăng nhập để lưu điểm lên Bảng xếp hạng "${exploreMeta.title}"`}
            </strong>
            <span>
              {leaderboardEntry
                ? `Kỷ lục tốt nhất của bạn cho bài này: ${leaderboardEntry.best_score}/100 điểm.`
                : 'Kết quả luyện tập bài mẫu luôn miễn phí cho mọi tài khoản.'}
            </span>
          </div>
        )}

        {summary.weakSpots.length > 0 && (
          <div className="coach-section">
            <div className="coach-section-title">Đoạn cần luyện thêm</div>
            <div className="coach-drill-list">
              {summary.weakSpots.map((spot, idx) => (
                <div className="coach-drill-item" key={`${spot.start}-${idx}`}>
                  <div>
                    <strong>Đoạn {spot.label}</strong>
                    <span>{spot.misses} lỗi bấm / lỡ nhịp</span>
                  </div>
                  <button
                    type="button"
                    className="coach-btn-primary"
                    onClick={() => onDrillSpot(spot)}
                  >
                    Luyện chậm 75%
                  </button>
                </div>
              ))}
            </div>
          </div>
        )}

        <div className="coach-section">
          <div className="coach-section-title">
            Lịch sử luyện tập {saving ? '(đang lưu…)' : history ? `(${history.summary.total_sessions} lượt · Cao nhất ${history.summary.best_score}/100)` : ''}
          </div>
          {sessions.length > 0 ? (
            <div className="coach-history-list">
              {sessions.slice(0, 5).map(item => (
                <div className="coach-history-row" key={item.id}>
                  <span className="coach-hist-score">{item.score_total}/100</span>
                  <span className="coach-hist-meta">
                    {item.mode === 'wait' ? 'Wait' : 'Flow'} · {item.practice_hand === 'both' ? '2 tay' : item.practice_hand === 'R' ? 'Tay phải' : 'Tay trái'} · {Math.round(item.speed * 100)}% · {item.pitch_accuracy}%
                  </span>
                  <span className="coach-hist-date">{item.created_at.slice(5, 16).replace('T', ' ')}</span>
                </div>
              ))}
            </div>
          ) : (
            <p className="coach-empty-note">Lượt luyện tập sẽ được lưu tự động vào hồ sơ của bạn.</p>
          )}
        </div>

        <div className="piano-modal-actions">
          <button type="button" className="coach-btn-ghost" onClick={onClose}>Đóng</button>
          <button type="button" className="coach-btn-primary" onClick={onRetry}>↺ Luyện lại lượt mới</button>
        </div>
      </div>
    </div>
  );
}

export function VideoExportModal({
  open,
  song,
  audio,
  loopRange,
  isFreePlan,
  onClose,
}: {
  open: boolean;
  song: PianoSong;
  audio: PlaybackAudio;
  loopRange: LoopRange;
  isFreePlan: boolean;
  onClose: () => void;
}) {
  const [aspect, setAspect] = useState<VideoAspect>('9:16');
  const [clipMode, setClipMode] = useState<'highlight' | 'loop' | 'full'>(loopRange ? 'loop' : 'highlight');
  const [watermark, setWatermark] = useState(true);
  const [exporting, setExporting] = useState(false);
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState('');
  const [doneMsg, setDoneMsg] = useState('');
  const abortRef = useRef<AbortController | null>(null);

  if (!open) return null;

  const effectiveWatermark = isFreePlan ? true : watermark;
  const startSec = clipMode === 'loop' && loopRange ? loopRange.start : 0;
  const endSec =
    clipMode === 'loop' && loopRange
      ? loopRange.end
      : clipMode === 'highlight'
        ? Math.min(song.duration, 30)
        : song.duration;

  const startExport = async () => {
    setError('');
    setDoneMsg('');
    setProgress(0);
    setExporting(true);
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    try {
      const blob = await exportPianoCoverVideo({
        song,
        audio,
        aspect,
        startSec,
        endSec,
        watermark: effectiveWatermark,
        onProgress: setProgress,
        signal: ctrl.signal,
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      const safe = song.title.replace(/[^\p{L}\p{N}_-]+/gu, '_').slice(0, 48) || 'harmony-auralis';
      a.href = url;
      a.download = `${safe}_${aspect === '9:16' ? 'tiktok' : 'youtube'}.webm`;
      a.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 4000);
      setDoneMsg(`Đã xuất video ${aspect} (${formatClock(endSec - startSec)}) kèm âm thanh Piano!`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Xuất video thất bại.');
    } finally {
      setExporting(false);
      abortRef.current = null;
    }
  };

  return (
    <div
      className="piano-modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Xuất Video Piano Cover"
      onClick={() => { if (!exporting) onClose(); }}
    >
      <div className="piano-modal-card compact" onClick={e => e.stopPropagation()}>
        <div className="piano-modal-head">
          <div>
            <span className="piano-modal-eyebrow">1-CLICK VIRAL EXPORT · WEBM HD</span>
            <h3>Xuất Video Cover Piano</h3>
          </div>
          <button
            type="button"
            className="piano-modal-x"
            disabled={exporting}
            onClick={onClose}
            aria-label="Đóng"
          >
            ×
          </button>
        </div>

        <div className="coach-export-grid">
          <div className="coach-field">
            <label>Khung hình nền tảng</label>
            <div className="coach-seg">
              <button type="button" disabled={exporting} className={aspect === '9:16' ? 'on' : ''} onClick={() => setAspect('9:16')}>
                9:16 Dọc (TikTok / Reels)
              </button>
              <button type="button" disabled={exporting} className={aspect === '16:9' ? 'on' : ''} onClick={() => setAspect('16:9')}>
                16:9 Ngang (YouTube)
              </button>
            </div>
          </div>

          <div className="coach-field">
            <label>Độ dài đoạn xuất ({formatClock(endSec - startSec)})</label>
            <div className="coach-seg">
              <button type="button" disabled={exporting} className={clipMode === 'highlight' ? 'on' : ''} onClick={() => setClipMode('highlight')}>
                30s nổi bật
              </button>
              {loopRange && (
                <button type="button" disabled={exporting} className={clipMode === 'loop' ? 'on' : ''} onClick={() => setClipMode('loop')}>
                  Đoạn A–B
                </button>
              )}
              <button type="button" disabled={exporting} className={clipMode === 'full' ? 'on' : ''} onClick={() => setClipMode('full')}>
                Toàn bài ({formatClock(song.duration)})
              </button>
            </div>
          </div>

          <label className="coach-watermark-row">
            <input
              type="checkbox"
              checked={effectiveWatermark}
              disabled={isFreePlan || exporting}
              onChange={e => setWatermark(e.target.checked)}
            />
            <span>
              Gắn watermark <b>Harmony Auralis</b>{' '}
              {isFreePlan ? '(Gói Free mặc định bật · Nâng cấp Pro để gỡ)' : '(Gói Pro/Academy có thể tắt)'}
            </span>
          </label>
        </div>

        {exporting && (
          <div className="coach-export-progress">
            <div className="coach-progress-track">
              <div className="coach-progress-fill" style={{ width: `${progress}%` }} />
            </div>
            <span>Đang ghi hình &amp; thu tiếng đàn thời gian thực… {progress}%</span>
          </div>
        )}

        {doneMsg && <div className="coach-status-ok">✓ {doneMsg}</div>}
        {error && <div className="coach-status-err">{error}</div>}

        <div className="piano-modal-actions">
          {exporting ? (
            <button type="button" className="coach-btn-danger" onClick={() => abortRef.current?.abort()}>
              Hủy xuất
            </button>
          ) : (
            <>
              <button type="button" className="coach-btn-ghost" onClick={onClose}>Đóng</button>
              <button type="button" className="coach-btn-primary" onClick={() => void startExport()}>
                Bắt đầu xuất video
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

