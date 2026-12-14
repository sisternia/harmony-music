import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  api,
  type AdaptiveArrangeApplyResponse,
  type AdaptiveArrangeBatchResponse,
  type DifficultyLevel,
  type FingeredNoteTuple,
  type HandSize,
  type PlanEntitlements,
  type ProjectDetail,
  type Take,
} from "../api";
import { takeLabel } from "../../../../components/studio/CreatePanel";
import { usePlayerState } from "../../../../components/piano/PlayerBar";
import { useT } from "../../../../i18n";
import { formatTime } from "../utils/params";
import type { Player } from "../utils/player";
import { loadUserPreferences } from "../../profile/preferences";
import "../styles/adaptive-difficulty.css";

type TransposeMode = "keep" | "easy" | "manual";
type HandFilter = "both" | "R" | "L";

const LEVELS: {
  id: DifficultyLevel;
  label: string;
  tag: string;
  desc: string;
  highlights: [string, string];
  defaultAutoTranspose: boolean;
}[] = [
  {
    id: "beginner",
    label: "Nhập môn",
    tag: "Cơ bản",
    desc: "Ưu tiên dễ bấm, giữ rõ giai điệu chính và lược bớt hợp âm dày.",
    highlights: ["Tự đưa về C / Am", "Tay trái ≤ quãng 8"],
    defaultAutoTranspose: true,
  },
  {
    id: "intermediate",
    label: "Trung cấp",
    tag: "Vừa tay",
    desc: "Cân bằng giữa âm thanh đầy đặn và độ vừa sức khi luyện tập.",
    highlights: ["Giữ giọng gốc", "Tối đa 5 nốt/lần"],
    defaultAutoTranspose: false,
  },
  {
    id: "concert",
    label: "Biểu diễn",
    tag: "Đầy đủ",
    desc: "Giữ trọn hòa âm dày và câu lót trong tầm với tự nhiên của bàn tay.",
    highlights: ["Giữ trọn hòa âm", "Tối ưu thế ngón"],
    defaultAutoTranspose: false,
  },
  {
    id: "vocal_accompaniment",
    label: "Đệm hát",
    tag: "Đàn & hát",
    desc: "Mở khoảng trống cho giọng hát, nhấn rõ nền hòa âm và nhịp đệm.",
    highlights: ["Nhường giai điệu chính", "Rõ nền đệm"],
    defaultAutoTranspose: false,
  },
];

const HAND_SIZES: { id: HandSize; label: string; spanHint: string; badge: string }[] = [
  { id: "small", label: "Nhỏ", spanHint: "≤ quãng 8", badge: "Cỡ tay nhỏ" },
  { id: "medium", label: "Vừa", spanHint: "quãng 8–9", badge: "Cỡ tay vừa" },
  { id: "large", label: "Lớn", spanHint: "quãng 9–10", badge: "Cỡ tay lớn" },
];

const AXES_META: { key: "note_density" | "polyphony" | "hand_span" | "hand_leaps" | "black_keys"; label: string }[] = [
  { key: "note_density", label: "Mật độ nốt (nốt/giây)" },
  { key: "polyphony", label: "Độ dày hợp âm" },
  { key: "hand_span", label: "Độ giãn bàn tay" },
  { key: "hand_leaps", label: "Tốc độ chuyển quãng" },
  { key: "black_keys", label: "Tỷ lệ phím đen" },
];

const PITCH_NAMES = ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B"];
const fmtPitch = (p: number) => `${PITCH_NAMES[((p % 12) + 12) % 12]}${Math.floor(p / 12) - 1}`;

function formatSpanVi(semitones: number): string {
  if (semitones <= 0) return "1 phím";
  const named: Record<number, string> = {
    5: "Quãng 4",
    7: "Quãng 5",
    8: "Quãng 6b",
    9: "Quãng 6",
    10: "Quãng 7b",
    11: "Quãng 7",
    12: "Quãng 8",
    13: "Quãng 9b",
    14: "Quãng 9",
    15: "Quãng 10b",
    16: "Quãng 10",
  };
  const interval = named[semitones];
  return interval ? `${interval} (${semitones} phím)` : `${semitones} nửa cung`;
}

function FingeredRollCanvas({
  notes,
  duration,
  player,
  handFilter,
  winSeconds,
  onWinSecondsChange,
  onSeek,
}: {
  notes: FingeredNoteTuple[];
  duration: number;
  player: Player;
  handFilter: HandFilter;
  winSeconds: number;
  onWinSecondsChange: (next: number) => void;
  onSeek: (sec: number) => void;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [hoverInfo, setHoverInfo] = useState<string | null>(null);
  const viewRef = useRef({ winStart: 0, winSec: winSeconds, manualOffset: false });
  const visibleNotes = useMemo(
    () => (handFilter === "both" ? notes : notes.filter((n) => n[4] === handFilter)),
    [notes, handFilter],
  );

  const pitchBounds = useMemo(() => {
    if (!visibleNotes.length) return { minPitch: 36, maxPitch: 88 };
    let lo = 108;
    let hi = 21;
    for (const n of visibleNotes) {
      if (n[2] < lo) lo = n[2];
      if (n[2] > hi) hi = n[2];
    }
    const minPitch = Math.max(24, Math.min(48, lo - 4));
    const maxPitch = Math.min(104, Math.max(76, hi + 4));
    return { minPitch, maxPitch: Math.max(minPitch + 24, maxPitch) };
  }, [visibleNotes]);

  useEffect(() => {
    viewRef.current.winSec = Math.min(Math.max(duration, 6), winSeconds);
  }, [duration, winSeconds]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const styles = getComputedStyle(document.documentElement);
    const bg = styles.getPropertyValue("--roll-bg").trim() || styles.getPropertyValue("--panel-2").trim();
    const rulerBg = styles.getPropertyValue("--panel").trim();
    const gridColor = styles.getPropertyValue("--line").trim();
    const gridStrong = styles.getPropertyValue("--line-strong").trim();
    const rhColor = styles.getPropertyValue("--piano-right").trim();
    const lhColor = styles.getPropertyValue("--piano-left").trim();
    const playheadColor = styles.getPropertyValue("--playhead").trim();
    const onAccent = styles.getPropertyValue("--on-accent").trim();
    const textMuted = styles.getPropertyValue("--text-2").trim();
    const activeEdge = styles.getPropertyValue("--text").trim();

    const RULER_W = 38;
    const TOP_PAD = 18;
    const BOT_PAD = 12;

    let raf = 0;
    const draw = () => {
      raf = requestAnimationFrame(draw);
      const position = player.position();
      const dpr = window.devicePixelRatio || 1;
      const cssW = Math.max(520, canvas.clientWidth || 760);
      const cssH = 236;
      const targetW = Math.round(cssW * dpr);
      const targetH = Math.round(cssH * dpr);
      if (canvas.width !== targetW || canvas.height !== targetH) {
        canvas.width = targetW;
        canvas.height = targetH;
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      const plotW = cssW - RULER_W;
      const plotH = cssH - TOP_PAD - BOT_PAD;
      const winSec = Math.min(Math.max(duration, 6), winSeconds);
      const maxStart = Math.max(0, duration - winSec);
      let winStart = viewRef.current.winStart;
      if (player.playing || !viewRef.current.manualOffset) {
        winStart = Math.max(0, Math.min(maxStart, position - winSec * 0.22));
        viewRef.current.manualOffset = false;
      } else {
        winStart = Math.max(0, Math.min(maxStart, winStart));
      }
      const winEnd = winStart + winSec;
      viewRef.current.winStart = winStart;
      viewRef.current.winSec = winSec;

      const { minPitch, maxPitch } = pitchBounds;
      const pitchRange = Math.max(1, maxPitch - minPitch);
      const toX = (t: number) => RULER_W + ((t - winStart) / winSec) * plotW;
      const toY = (p: number) => TOP_PAD + ((maxPitch - p) / pitchRange) * plotH;

      // Plot background
      ctx.fillStyle = bg;
      ctx.fillRect(0, 0, cssW, cssH);

      // Horizontal octave guide lines
      for (let p = 24; p <= 96; p += 12) {
        if (p < minPitch || p > maxPitch) continue;
        const y = Math.round(toY(p)) + 0.5;
        ctx.strokeStyle = p === 60 ? gridStrong : gridColor;
        ctx.lineWidth = p === 60 ? 1.2 : 1;
        ctx.beginPath();
        ctx.moveTo(RULER_W, y);
        ctx.lineTo(cssW, y);
        ctx.stroke();
      }

      // Vertical time grid
      const stepSec = winSec <= 8 ? 1 : winSec <= 14 ? 2 : 4;
      ctx.font = "600 10px system-ui, sans-serif";
      ctx.textBaseline = "top";
      for (let s = Math.ceil(winStart / stepSec) * stepSec; s <= Math.floor(winEnd); s += stepSec) {
        const x = Math.round(toX(s)) + 0.5;
        ctx.strokeStyle = gridColor;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(x, TOP_PAD);
        ctx.lineTo(x, cssH - BOT_PAD);
        ctx.stroke();
        ctx.fillStyle = textMuted;
        ctx.fillText(formatTime(s), x + 4, 3);
      }

      // Note bars + legible finger numbers
      const barH = Math.max(11, Math.min(15, Math.floor(plotH / pitchRange) + 8));
      ctx.font = "700 10px system-ui, sans-serif";
      ctx.textBaseline = "middle";
      ctx.textAlign = "center";
      for (const [onset, dur, pitch, , hand, finger] of visibleNotes) {
        if (onset + dur < winStart || onset > winEnd) continue;
        const rawX = toX(onset);
        const x = Math.max(RULER_W, rawX);
        const rightX = Math.min(cssW, toX(onset + dur));
        const w = Math.max(14, rightX - x);
        const clampedP = Math.max(minPitch, Math.min(maxPitch, pitch));
        const y = toY(clampedP) - barH / 2;
        const sounding = position >= onset && position <= onset + dur;

        ctx.fillStyle = hand === "R" ? rhColor : lhColor;
        ctx.beginPath();
        ctx.roundRect(x, y, w, barH, 4);
        ctx.fill();

        if (sounding) {
          ctx.strokeStyle = activeEdge;
          ctx.lineWidth = 1.6;
          ctx.stroke();
        }
        if (w >= 13) {
          ctx.fillStyle = onAccent;
          ctx.fillText(String(finger), x + Math.min(w / 2, 9), y + barH / 2 + 0.5);
        }
      }
      ctx.textAlign = "left";

      // Playhead
      const px = toX(position);
      if (px >= RULER_W && px <= cssW) {
        ctx.strokeStyle = playheadColor;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(px, TOP_PAD);
        ctx.lineTo(px, cssH - BOT_PAD);
        ctx.stroke();
      }

      // Left octave ruler
      ctx.fillStyle = rulerBg;
      ctx.fillRect(0, 0, RULER_W, cssH);
      ctx.strokeStyle = gridColor;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(RULER_W - 0.5, 0);
      ctx.lineTo(RULER_W - 0.5, cssH);
      ctx.stroke();

      ctx.font = "600 10px system-ui, sans-serif";
      ctx.textBaseline = "middle";
      ctx.fillStyle = textMuted;
      for (let p = 24; p <= 96; p += 12) {
        if (p < minPitch || p > maxPitch) continue;
        const y = toY(p);
        ctx.fillText(fmtPitch(p), 6, y);
      }
    };

    draw();
    return () => cancelAnimationFrame(raf);
  }, [visibleNotes, duration, player, winSeconds, pitchBounds]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const onWheel = (e: WheelEvent) => {
      if (e.ctrlKey || e.metaKey) {
        e.preventDefault();
        const next = Math.max(6, Math.min(20, Math.round(winSeconds * (e.deltaY > 0 ? 1.2 : 0.85))));
        if (next !== winSeconds) onWinSecondsChange(next);
        return;
      }
      const delta = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.shiftKey ? e.deltaY : 0;
      if (!delta) return;
      e.preventDefault();
      const maxStart = Math.max(0, duration - viewRef.current.winSec);
      viewRef.current.manualOffset = true;
      viewRef.current.winStart = Math.max(0, Math.min(maxStart, viewRef.current.winStart + (delta / 600) * viewRef.current.winSec));
    };
    canvas.addEventListener("wheel", onWheel, { passive: false });
    return () => canvas.removeEventListener("wheel", onWheel);
  }, [duration, winSeconds, onWinSecondsChange]);

  const RULER_W = 38;

  return (
    <div className="adaptive-canvas-wrap">
      <canvas
        ref={canvasRef}
        className="adaptive-canvas"
        onMouseMove={(e) => {
          const rect = e.currentTarget.getBoundingClientRect();
          const localX = e.clientX - rect.left - RULER_W;
          if (localX < 0) {
            setHoverInfo(null);
            return;
          }
          const plotW = Math.max(1, rect.width - RULER_W);
          const { winStart, winSec } = viewRef.current;
          const tSec = winStart + (localX / plotW) * winSec;
          const yNorm = (e.clientY - rect.top - 18) / Math.max(1, rect.height - 30);
          const targetPitch = pitchBounds.maxPitch - yNorm * (pitchBounds.maxPitch - pitchBounds.minPitch);
          let best: FingeredNoteTuple | null = null;
          let bestDist = 3.2;
          for (const n of visibleNotes) {
            if (tSec >= n[0] - 0.12 && tSec <= n[0] + Math.max(n[1], 0.25) + 0.12) {
              const d = Math.abs(n[2] - targetPitch);
              if (d < bestDist) {
                bestDist = d;
                best = n;
              }
            }
          }
          setHoverInfo(
            best
              ? `${fmtPitch(best[2])} · ${best[4] === "R" ? "Tay phải" : "Tay trái"} · Ngón ${best[5]} · ${formatTime(best[0])}`
              : null,
          );
        }}
        onMouseLeave={() => setHoverInfo(null)}
        onClick={(e) => {
          const rect = e.currentTarget.getBoundingClientRect();
          const localX = Math.max(0, e.clientX - rect.left - RULER_W);
          const plotW = Math.max(1, rect.width - RULER_W);
          const { winStart, winSec } = viewRef.current;
          const frac = Math.max(0, Math.min(1, localX / plotW));
          viewRef.current.manualOffset = false;
          onSeek(winStart + frac * winSec);
        }}
      />
      <div className="adaptive-canvas-hint">
        {hoverInfo ? (
          <strong className="adaptive-hover-readout">{hoverInfo}</strong>
        ) : (
          <span>Di chuột lên thanh nốt để xem cao độ &amp; số ngón · Nhấp vào vị trí bất kỳ để nghe thử</span>
        )}
      </div>
    </div>
  );
}

export function AdaptiveDifficultyStudio({
  pid,
  project,
  selectedTake,
  player,
  entitlements,
  onOpenBilling,
  onSelectTake,
  onProjectUpdated,
  onOpenScore,
  onPracticePiano,
}: {
  pid: string;
  project: ProjectDetail;
  selectedTake: Take | null;
  player: Player;
  entitlements?: PlanEntitlements;
  onOpenBilling?: () => void;
  onSelectTake: (tid: string) => void;
  onProjectUpdated: (detail: ProjectDetail) => void;
  onOpenScore: (tid: string) => void;
  onPracticePiano: (tid: string) => void;
}) {
  usePlayerState(player);
  const t = useT();
  const doneTakes = useMemo(() => project.takes.filter((tk) => tk.state === "done"), [project.takes]);
  const [targetKind, setTargetKind] = useState<"take" | "source">(doneTakes.length > 0 ? "take" : "source");
  const effectiveTakeId =
    targetKind === "take"
      ? selectedTake?.state === "done"
        ? selectedTake.id
        : (doneTakes[0]?.id ?? null)
      : null;

  const initPrefs = loadUserPreferences();
  const [level, setLevel] = useState<DifficultyLevel>(initPrefs.defaultDifficultyLevel);
  const [handSize, setHandSize] = useState<HandSize>(initPrefs.defaultHandSize);
  const [transposeMode, setTransposeMode] = useState<TransposeMode>(
    initPrefs.defaultAutoTransposeEasyKey ? "easy" : "keep",
  );
  const [manualTranspose, setManualTranspose] = useState<number>(0);
  const [auditionMode, setAuditionMode] = useState<"after" | "before">("after");
  const [handFilter, setHandFilter] = useState<HandFilter>("both");
  const [rollWindowSec, setRollWindowSec] = useState<number>(10);
  const [showDetails, setShowDetails] = useState<boolean>(false);
  const [customName, setCustomName] = useState("");
  const [saving, setSaving] = useState(false);
  const [batchSaving, setBatchSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [savedResult, setSavedResult] = useState<AdaptiveArrangeApplyResponse | null>(null);
  const [batchResult, setBatchResult] = useState<AdaptiveArrangeBatchResponse | null>(null);
  const [academyUpsellOpen, setAcademyUpsellOpen] = useState(false);
  const canBatchFourLevels = Boolean(entitlements?.batch_four_levels);

  const autoTransposeEasy = transposeMode === "easy";
  const effectiveManualTranspose = transposeMode === "manual" ? manualTranspose : 0;

  const preview = useQuery({
    queryKey: [
      "adaptive-preview",
      pid,
      targetKind,
      effectiveTakeId,
      level,
      handSize,
      autoTransposeEasy,
      effectiveManualTranspose,
    ],
    queryFn: () =>
      api.previewAdaptiveDifficulty(pid, {
        target: targetKind,
        take_id: effectiveTakeId,
        level,
        hand_size: handSize,
        auto_transpose_easy_key: autoTransposeEasy,
        transpose_semitones: effectiveManualTranspose,
        include_fingering: true,
      }),
    enabled: targetKind === "source" ? !!project.source : !!effectiveTakeId,
    staleTime: 60_000,
  });

  const data = preview.data;

  useEffect(() => {
    if (!data) return;
    player.setNotes(auditionMode === "after" ? data.after.notes : data.before.notes);
  }, [data, auditionMode, player]);

  const handleSelectLevel = (next: DifficultyLevel) => {
    setLevel(next);
    setSavedResult(null);
    const spec = LEVELS.find((l) => l.id === next);
    setTransposeMode(spec?.defaultAutoTranspose ? "easy" : "keep");
    setManualTranspose(0);
  };

  const handleSaveTake = async () => {
    setSaving(true);
    setSaveError(null);
    setBatchResult(null);
    try {
      const res = await api.applyAdaptiveDifficulty(pid, {
        target: targetKind,
        take_id: effectiveTakeId,
        level,
        hand_size: handSize,
        auto_transpose_easy_key: autoTransposeEasy,
        transpose_semitones: effectiveManualTranspose,
        include_fingering: true,
        name: customName.trim() || undefined,
      });
      setSavedResult(res);
      setCustomName("");
      onProjectUpdated(res.project);
      onSelectTake(res.created_take_id);
    } catch (e) {
      setSaveError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };

  const handleBatchSaveAllFour = async () => {
    if (!canBatchFourLevels) {
      setAcademyUpsellOpen((v) => !v);
      return;
    }
    setBatchSaving(true);
    setSaveError(null);
    setSavedResult(null);
    setAcademyUpsellOpen(false);
    try {
      const res = await api.applyAdaptiveDifficultyBatch(pid, {
        target: targetKind,
        take_id: effectiveTakeId,
        hand_size: handSize,
        include_fingering: true,
      });
      setBatchResult(res);
      onProjectUpdated(res.project);
      if (res.created_takes[0]?.id) {
        onSelectTake(res.created_takes[0].id);
      }
    } catch (e) {
      setSaveError(e instanceof Error ? e.message : String(e));
    } finally {
      setBatchSaving(false);
    }
  };

  const handBadge = HAND_SIZES.find((h) => h.id === handSize)?.badge ?? "Cỡ tay vừa";
  const currentLevelLabel = LEVELS.find((l) => l.id === level)?.label ?? "Trung cấp";
  const lhCounts = data?.after.difficulty.fingering.left_hand_counts ?? {};
  const rhCounts = data?.after.difficulty.fingering.right_hand_counts ?? {};
  const maxFingerCount = Math.max(
    1,
    ...[1, 2, 3, 4, 5].flatMap((f) => [lhCounts[String(f)] ?? 0, rhCounts[String(f)] ?? 0]),
  );

  const sourceSelectValue = targetKind === "source" ? "__source__" : (effectiveTakeId ?? "");
  const difficultyDiff = data
    ? Number((data.after.difficulty.difficulty_score - data.before.difficulty.difficulty_score).toFixed(1))
    : 0;
  const ergonomicDiff = data ? data.delta.ergonomic_delta : 0;

  return (
    <div className="adaptive-wrap">
      {/* Unified Action Topbar: Source + Audition A/B + Primary Save CTA */}
      <div className="adaptive-topbar" role="toolbar" aria-label="Điều khiển chuyển soạn trình độ và ngón tay">
        <div className="adaptive-topbar-left">
          <select
            className="adaptive-source-select"
            value={sourceSelectValue}
            aria-label="Chọn nguồn chuyển soạn"
            onChange={(e) => {
              const val = e.target.value;
              setSavedResult(null);
              if (val === "__source__") {
                setTargetKind("source");
              } else {
                setTargetKind("take");
                onSelectTake(val);
              }
            }}
          >
            {doneTakes.map((tk) => (
              <option key={tk.id} value={tk.id}>
                {takeLabel(tk, t)} ({tk.notes ?? 0} nốt)
              </option>
            ))}
            {project.source && <option value="__source__">MIDI gốc</option>}
          </select>

          <div className="segmented small" role="group" aria-label="Nghe thử trước và sau">
            <button
              type="button"
              className={auditionMode === "before" ? "on" : ""}
              onClick={() => setAuditionMode("before")}
            >
              Nghe gốc
            </button>
            <button
              type="button"
              className={auditionMode === "after" ? "on" : ""}
              onClick={() => setAuditionMode("after")}
            >
              Nghe bản mới
            </button>
          </div>

          <button
            type="button"
            className="btn small"
            disabled={!data}
            onClick={() => player.toggle()}
          >
            {player.playing ? "Tạm dừng" : "Nghe thử"}
          </button>

          {preview.isFetching && <span className="spinner small" aria-label="Đang tính toán…" />}
        </div>

        <div className="adaptive-topbar-right">
          <input
            type="text"
            className="adaptive-name-input"
            value={customName}
            onChange={(e) => setCustomName(e.target.value)}
            placeholder={`Tên bản phối (${currentLevelLabel})`}
            aria-label="Đặt tên bản phối mới"
          />
          <button
            type="button"
            className="btn small"
            disabled={!data || saving || batchSaving}
            onClick={() => void handleBatchSaveAllFour()}
            title={
              canBatchFourLevels
                ? "Tạo đồng loạt 4 trình độ và 4 bản nhạc có sẵn số ngón trong 1 chạm (Gói Học viện)"
                : "Quyền lợi riêng của gói Học viện"
            }
          >
            {batchSaving
              ? "Đang tạo 4 bản…"
              : canBatchFourLevels
                ? "Tạo trọn bộ 4 trình độ"
                : "Bộ 4 trình độ · Học viện"}
          </button>
          <button
            type="button"
            className="btn primary small"
            disabled={!data || saving || batchSaving}
            onClick={() => void handleSaveTake()}
          >
            {saving ? "Đang lưu…" : "Lưu bản phối + Sheet"}
          </button>
        </div>
      </div>

      {academyUpsellOpen && !canBatchFourLevels && (
        <div className="adaptive-banner-ok" role="status">
          <span>
            <b>Tính năng gói Học viện:</b> Tạo đồng loạt trọn bộ 4 trình độ (Nhập môn, Trung cấp, Biểu diễn, Đệm hát) và
            4 bản nhạc đánh số ngón chỉ với 1 chạm. Nạp lẻ credit không mở khóa quyền lợi gói này.
          </span>
          {onOpenBilling && (
            <button type="button" className="btn small primary" onClick={onOpenBilling}>
              Nâng cấp gói Học viện →
            </button>
          )}
        </div>
      )}

      {saveError && <div className="alert">{saveError}</div>}

      {batchResult && (
        <div className="adaptive-banner-ok" role="status">
          <span>
            Đã tạo trọn bộ <b>{batchResult.count} trình độ &amp; 4 bản nhạc</b> đánh số ngón ({handBadge}):{" "}
            {batchResult.created_takes.map((item) => item.name).join(" · ")}.
          </span>
          {batchResult.created_takes[0] && (
            <div className="adaptive-topbar-right">
              <button
                type="button"
                className="btn small primary"
                onClick={() => onOpenScore(batchResult.created_takes[0].id)}
              >
                Mở bản nhạc đầu tiên
              </button>
              <button
                type="button"
                className="btn small"
                onClick={() => onPracticePiano(batchResult.created_takes[0].id)}
              >
                Tập trên Piano
              </button>
            </div>
          )}
        </div>
      )}

      {savedResult && (
        <div className="adaptive-banner-ok" role="status">
          <span>
            Đã tạo bản phối <b>{currentLevelLabel}</b> kèm Sheet đánh số ngón (1–5) — Độ khó{" "}
            {savedResult.summary.difficulty.difficulty_score}/10 ({savedResult.summary.target_key.label_vi}).
          </span>
          <div className="adaptive-topbar-right">
            <button
              type="button"
              className="btn small primary"
              onClick={() => onOpenScore(savedResult.created_take_id)}
            >
              Mở bản nhạc
            </button>
            <button
              type="button"
              className="btn small"
              onClick={() => onPracticePiano(savedResult.created_take_id)}
            >
              Tập trên Piano
            </button>
          </div>
        </div>
      )}

      {/* Step 1: 4 Difficulty Level Cards */}
      <section className="adaptive-section">
        <div className="adaptive-step-head">
          <span className="adaptive-step-num">1</span>
          <h3 className="adaptive-step-title">Chọn trình độ chuyển soạn</h3>
        </div>
        <div className="adaptive-levels" role="radiogroup" aria-label="Chọn trình độ chuyển soạn">
          {LEVELS.map((item) => {
            const active = level === item.id;
            return (
              <button
                key={item.id}
                type="button"
                role="radio"
                aria-checked={active}
                className={`adaptive-level-card ${active ? "active" : ""}`}
                onClick={() => handleSelectLevel(item.id)}
              >
                <div className="adaptive-level-head">
                  <span className="adaptive-level-name">{item.label}</span>
                  <span className="adaptive-level-grade">{active ? "Đang chọn" : item.tag}</span>
                </div>
                <span className="adaptive-level-desc">{item.desc}</span>
                <div className="adaptive-level-chips">
                  {item.highlights.map((chip) => (
                    <span key={chip} className="adaptive-mini-chip">
                      {chip}
                    </span>
                  ))}
                </div>
              </button>
            );
          })}
        </div>
      </section>

      {/* Step 2: Hand Size + Key & Transposition (unified, zero contradiction) */}
      <section className="adaptive-config-panel">
        <div className="adaptive-config-block">
          <div className="adaptive-config-head">
            <span className="adaptive-step-num">2</span>
            <span className="adaptive-config-title">Cỡ bàn tay</span>
            <span className="adaptive-config-sub">Dùng để gợi ý số ngón 1–5 thoải mái nhất</span>
          </div>
          <div className="adaptive-hand-grid" role="radiogroup" aria-label="Chọn cỡ bàn tay">
            {HAND_SIZES.map((hs) => (
              <button
                key={hs.id}
                type="button"
                role="radio"
                aria-checked={handSize === hs.id}
                className={`adaptive-hand-btn ${handSize === hs.id ? "on" : ""}`}
                onClick={() => setHandSize(hs.id)}
              >
                <strong>{hs.label}</strong>
                <span>{hs.spanHint}</span>
              </button>
            ))}
          </div>
        </div>

        <div className="adaptive-config-divider" aria-hidden="true" />

        <div className="adaptive-config-block">
          <div className="adaptive-config-head">
            <span className="adaptive-config-title">Giọng bài hát &amp; Dịch tông</span>
            {data && (
              <span className="adaptive-key-inline">
                <span className="adaptive-pill">{data.detected_key.label_vi}</span>
                <span className="muted" aria-hidden="true">
                  →
                </span>
                <span className="adaptive-pill accent">
                  {data.target_key.label_vi}
                  {data.transpose_semitones !== 0
                    ? ` (${data.transpose_semitones > 0 ? "+" : ""}${data.transpose_semitones} bán âm)`
                    : " · giữ nguyên"}
                </span>
              </span>
            )}
          </div>

          <div className="adaptive-transpose-row">
            <div className="segmented small" role="group" aria-label="Chế độ dịch tông">
              <button
                type="button"
                className={transposeMode === "keep" ? "on" : ""}
                onClick={() => {
                  setTransposeMode("keep");
                  setManualTranspose(0);
                }}
              >
                Giữ giọng gốc
              </button>
              <button
                type="button"
                className={transposeMode === "easy" ? "on" : ""}
                onClick={() => {
                  setTransposeMode("easy");
                  setManualTranspose(0);
                }}
              >
                Tự về C / Am
              </button>
              <button
                type="button"
                className={transposeMode === "manual" ? "on" : ""}
                onClick={() => setTransposeMode("manual")}
              >
                Tự chọn (±6)
              </button>
            </div>

            {transposeMode === "manual" ? (
              <div className="adaptive-manual-transpose">
                <button
                  type="button"
                  className="adaptive-step-btn"
                  disabled={manualTranspose <= -6}
                  onClick={() => setManualTranspose((v) => Math.max(-6, v - 1))}
                  aria-label="Giảm 1 bán âm"
                >
                  −
                </button>
                <input
                  type="range"
                  min={-6}
                  max={6}
                  step={1}
                  value={manualTranspose}
                  onChange={(e) => setManualTranspose(Number(e.target.value))}
                  aria-label="Số bán âm dịch tông"
                />
                <button
                  type="button"
                  className="adaptive-step-btn"
                  disabled={manualTranspose >= 6}
                  onClick={() => setManualTranspose((v) => Math.min(6, v + 1))}
                  aria-label="Tăng 1 bán âm"
                >
                  +
                </button>
                <span className="adaptive-transpose-val mono">
                  {manualTranspose > 0 ? `+${manualTranspose}` : manualTranspose} bán âm
                </span>
              </div>
            ) : (
              <span className="adaptive-transpose-note">
                {transposeMode === "easy"
                  ? "Tự động dịch sang giọng ít phím đen nhất cho người mới."
                  : "Giữ nguyên tông gốc của bản thu."}
              </span>
            )}
          </div>
        </div>
      </section>

      {preview.isError && <div className="alert">{(preview.error as Error).message}</div>}

      {preview.isLoading && !data ? (
        <div className="adaptive-card muted">
          <span className="spinner small" /> Đang phân tích giọng bài hát và tính toán thế ngón tay…
        </div>
      ) : data ? (
        <>
          {/* Step 3: Interactive Fingered Piano Roll Preview */}
          <div className="adaptive-roll-card">
            <div className="adaptive-roll-head">
              <div className="adaptive-roll-title-group">
                <span className="adaptive-step-num">3</span>
                <b>Xem trước phân tay &amp; số ngón (1–5)</b>
                <span className="adaptive-roll-count">
                  {data.after.note_count.toLocaleString("vi-VN")} nốt (
                  {data.delta.note_delta_pct > 0 ? "+" : ""}
                  {data.delta.note_delta_pct}%)
                </span>
              </div>

              <div className="adaptive-roll-tools">
                <div className="segmented small" role="group" aria-label="Lọc tay hiển thị">
                  <button
                    type="button"
                    className={handFilter === "both" ? "on" : ""}
                    onClick={() => setHandFilter("both")}
                  >
                    Cả 2 tay
                  </button>
                  <button
                    type="button"
                    className={handFilter === "R" ? "on" : ""}
                    onClick={() => setHandFilter("R")}
                  >
                    <span className="adaptive-legend-dot rh" />
                    Tay phải
                  </button>
                  <button
                    type="button"
                    className={handFilter === "L" ? "on" : ""}
                    onClick={() => setHandFilter("L")}
                  >
                    <span className="adaptive-legend-dot lh" />
                    Tay trái
                  </button>
                </div>

                <div className="adaptive-zoom-box" aria-label="Thu phóng khung thời gian">
                  <button
                    type="button"
                    onClick={() => setRollWindowSec((s) => Math.min(20, s + 2))}
                    title="Thu nhỏ (xem nhiều giây hơn)"
                  >
                    −
                  </button>
                  <span className="mono">{rollWindowSec}s</span>
                  <button
                    type="button"
                    onClick={() => setRollWindowSec((s) => Math.max(6, s - 2))}
                    title="Phóng to (đọc số ngón rõ hơn)"
                  >
                    +
                  </button>
                </div>
              </div>
            </div>

            <FingeredRollCanvas
              notes={data.after.fingered_notes}
              duration={Math.max(data.after.duration, 1)}
              player={player}
              handFilter={handFilter}
              winSeconds={rollWindowSec}
              onWinSecondsChange={setRollWindowSec}
              onSeek={(sec) => player.seek(sec)}
            />
          </div>

          {/* 4 Scannable Before → After Headline Cards */}
          <div className="adaptive-summary-grid">
            <div className="adaptive-summary-card">
              <div className="adaptive-summary-top">
                <span className="adaptive-kpi-label">Độ khó bản mới</span>
                <span className={`adaptive-delta-pill ${difficultyDiff <= 0 ? "ok" : "warn"}`}>
                  {difficultyDiff < 0
                    ? `Giảm ${Math.abs(difficultyDiff)}`
                    : difficultyDiff > 0
                      ? `Tăng ${difficultyDiff}`
                      : "Giữ nguyên"}
                </span>
              </div>
              <strong className="adaptive-summary-val">
                {data.after.difficulty.difficulty_score} <span>/ 10</span>
              </strong>
              <span className="adaptive-kpi-sub">
                Bản gốc {data.before.difficulty.difficulty_score}/10 · {data.after.difficulty.grade_label}
              </span>
            </div>

            <div className="adaptive-summary-card">
              <div className="adaptive-summary-top">
                <span className="adaptive-kpi-label">Thoải mái bàn tay</span>
                <span className={`adaptive-delta-pill ${ergonomicDiff >= 0 ? "ok" : "warn"}`}>
                  {ergonomicDiff > 0 ? `+${ergonomicDiff} điểm` : `${ergonomicDiff} điểm`}
                </span>
              </div>
              <strong className="adaptive-summary-val">
                {data.after.difficulty.fingering.ergonomic_score} <span>/ 100</span>
              </strong>
              <span className="adaptive-kpi-sub">
                Bản gốc {data.before.difficulty.fingering.ergonomic_score}/100 · {handBadge}
              </span>
            </div>

            <div className="adaptive-summary-card">
              <div className="adaptive-summary-top">
                <span className="adaptive-kpi-label">Tầm với tối đa</span>
                <span
                  className={`adaptive-delta-pill ${data.delta.max_span_after <= data.delta.max_span_before ? "ok" : "warn"}`}
                >
                  {data.delta.max_span_after <= 12 ? "Vừa 1 tay" : "Giãn rộng"}
                </span>
              </div>
              <strong className="adaptive-summary-val">{formatSpanVi(data.delta.max_span_after)}</strong>
              <span className="adaptive-kpi-sub">Bản gốc: {formatSpanVi(data.delta.max_span_before)}</span>
            </div>

            <div className="adaptive-summary-card">
              <div className="adaptive-summary-top">
                <span className="adaptive-kpi-label">Bấm cùng lúc (95%)</span>
                <span className="adaptive-delta-pill neutral">
                  {data.after.note_count.toLocaleString("vi-VN")} nốt
                </span>
              </div>
              <strong className="adaptive-summary-val">{data.after.difficulty.p95_polyphony} nốt</strong>
              <span className="adaptive-kpi-sub">
                Bản gốc: {data.before.difficulty.p95_polyphony} nốt · Dời tay:{" "}
                {data.after.difficulty.fingering.hand_shifts}
              </span>
            </div>
          </div>

          {/* Collapsible Deep Breakdown (5 difficulty axes + 5-finger distribution) */}
          <div className="adaptive-details-box">
            <button
              type="button"
              className="adaptive-details-toggle"
              aria-expanded={showDetails}
              onClick={() => setShowDetails((v) => !v)}
            >
              <div className="adaptive-details-toggle-left">
                <strong>Phân tích chi tiết (5 trục độ khó &amp; phân bố 5 ngón tay)</strong>
                <span className="adaptive-details-teaser">
                  Dời thế tay: {data.before.difficulty.fingering.hand_shifts} →{" "}
                  {data.after.difficulty.fingering.hand_shifts} · Ngón cái phím đen:{" "}
                  {data.after.difficulty.fingering.thumb_on_black} · Chéo gượng:{" "}
                  {data.after.difficulty.fingering.awkward_crossings}
                </span>
              </div>
              <span className="adaptive-details-caret">{showDetails ? "Thu gọn ▴" : "Xem chi tiết ▾"}</span>
            </button>

            {showDetails && (
              <div className="adaptive-metrics-grid">
                <div className="adaptive-card">
                  <div className="adaptive-card-head">
                    <span className="adaptive-card-title">5 tiêu chí đánh giá độ khó</span>
                    <span className="adaptive-card-tag">Xám: gốc · Đậm: bản mới</span>
                  </div>
                  <div className="adaptive-axis-list">
                    {AXES_META.map((ax) => {
                      const beforeVal = data.before.difficulty.axes[ax.key];
                      const afterVal = data.after.difficulty.axes[ax.key];
                      return (
                        <div className="adaptive-axis-row" key={ax.key}>
                          <div className="adaptive-axis-meta">
                            <span>{ax.label}</span>
                            <span className="mono">
                              <span className="muted">{beforeVal}</span> → <b>{afterVal}</b>
                            </span>
                          </div>
                          <div className="adaptive-bar-track">
                            <div className="adaptive-bar-before" style={{ width: `${beforeVal}%` }} />
                            <div className="adaptive-bar-after" style={{ width: `${afterVal}%` }} />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>

                <div className="adaptive-card">
                  <div className="adaptive-card-head">
                    <span className="adaptive-card-title">Phân bố tải lên 5 ngón tay</span>
                    <div className="adaptive-legend">
                      <span>
                        <span className="adaptive-legend-dot lh" />
                        Trái
                      </span>
                      <span>
                        <span className="adaptive-legend-dot rh" />
                        Phải
                      </span>
                    </div>
                  </div>
                  <div className="adaptive-finger-bars">
                    {[1, 2, 3, 4, 5].map((f) => {
                      const lc = lhCounts[String(f)] ?? 0;
                      const rc = rhCounts[String(f)] ?? 0;
                      return (
                        <div className="adaptive-finger-col" key={f}>
                          <div className="adaptive-finger-pair">
                            <div
                              className="adaptive-finger-bar lh"
                              style={{ height: `${Math.max(4, Math.round((lc / maxFingerCount) * 72))}px` }}
                              title={`Tay trái ngón ${f}: ${lc} nốt`}
                            />
                            <div
                              className="adaptive-finger-bar rh"
                              style={{ height: `${Math.max(4, Math.round((rc / maxFingerCount) * 72))}px` }}
                              title={`Tay phải ngón ${f}: ${rc} nốt`}
                            />
                          </div>
                          <b>Ngón {f}</b>
                          <span className="muted mono">
                            {lc}/{rc}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                </div>
              </div>
            )}
          </div>
        </>
      ) : null}
    </div>
  );
}
