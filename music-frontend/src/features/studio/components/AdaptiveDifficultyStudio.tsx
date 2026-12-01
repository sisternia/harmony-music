import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  api,
  type AdaptiveArrangeApplyResponse,
  type DifficultyLevel,
  type FingeredNoteTuple,
  type HandSize,
  type ProjectDetail,
  type Take,
} from "../api";
import { takeLabel } from "../../../components/studio/CreatePanel";
import { useT } from "../../../i18n";
import { formatTime } from "../utils/params";
import type { Player } from "../utils/player";
import { loadUserPreferences } from "../../user/profile/preferences";
import "../styles/adaptive-difficulty.css";

const LEVELS: {
  id: DifficultyLevel;
  label: string;
  tag: string;
  desc: string;
  defaultAutoTranspose: boolean;
}[] = [
  {
    id: "beginner",
    label: "Nhập môn",
    tag: "Cơ bản",
    desc: "Đưa về giọng ít phím đen (C / Am), giữ rõ giai điệu, tay trái gọn nhẹ (quãng ≤ 8).",
    defaultAutoTranspose: true,
  },
  {
    id: "intermediate",
    label: "Trung cấp",
    tag: "Vừa tay",
    desc: "Giữ giọng gốc, đệm nhịp nhàng vừa sức, tối đa 5 nốt bấm cùng lúc.",
    defaultAutoTranspose: false,
  },
  {
    id: "concert",
    label: "Biểu diễn",
    tag: "Đầy đủ",
    desc: "Giữ trọn hòa âm dày và câu lót trong tầm với tự nhiên của bàn tay.",
    defaultAutoTranspose: false,
  },
  {
    id: "vocal_accompaniment",
    label: "Đệm hát",
    tag: "Đàn & hát",
    desc: "Giảm bớt nốt giai điệu chính để nhường chỗ cho giọng hát, làm rõ phần đệm.",
    defaultAutoTranspose: false,
  },
];

const HAND_SIZES: { id: HandSize; label: string; badge: string }[] = [
  { id: "small", label: "Nhỏ", badge: "Cỡ tay nhỏ" },
  { id: "medium", label: "Vừa", badge: "Cỡ tay vừa" },
  { id: "large", label: "Lớn", badge: "Cỡ tay lớn" },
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

function FingeredRollCanvas({
  notes,
  duration,
  player,
  onSeek,
}: {
  notes: FingeredNoteTuple[];
  duration: number;
  player: Player;
  onSeek: (sec: number) => void;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [hoverInfo, setHoverInfo] = useState<string | null>(null);
  const viewRef = useRef({ winStart: 0, winSec: 16 });

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const styles = getComputedStyle(document.documentElement);
    const bg = styles.getPropertyValue("--roll-bg").trim() || styles.getPropertyValue("--panel-2").trim();
    const gridColor = styles.getPropertyValue("--line").trim();
    const rhColor = styles.getPropertyValue("--piano-right").trim();
    const lhColor = styles.getPropertyValue("--piano-left").trim();
    const playheadColor = styles.getPropertyValue("--playhead").trim();
    const onAccent = styles.getPropertyValue("--on-accent").trim();
    const textMuted = styles.getPropertyValue("--text-2").trim();
    const activeEdge = styles.getPropertyValue("--text").trim();

    let raf = 0;
    const draw = () => {
      raf = requestAnimationFrame(draw);
      const position = player.position();
      const dpr = window.devicePixelRatio || 1;
      const cssW = Math.max(620, canvas.clientWidth || 760);
      const cssH = 200;
      const targetW = Math.round(cssW * dpr);
      const targetH = Math.round(cssH * dpr);
      if (canvas.width !== targetW || canvas.height !== targetH) {
        canvas.width = targetW;
        canvas.height = targetH;
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      ctx.fillStyle = bg;
      ctx.fillRect(0, 0, cssW, cssH);

      const winSec = Math.min(Math.max(duration, 8), 16);
      const maxStart = Math.max(0, duration - winSec);
      const winStart = Math.max(0, Math.min(maxStart, position - winSec * 0.25));
      const winEnd = winStart + winSec;
      viewRef.current = { winStart, winSec };

      const minPitch = 28;
      const maxPitch = 96;
      const pitchRange = maxPitch - minPitch;
      const toX = (t: number) => ((t - winStart) / winSec) * cssW;
      const toY = (p: number) => cssH - 14 - ((p - minPitch) / pitchRange) * (cssH - 26);

      ctx.strokeStyle = gridColor;
      ctx.lineWidth = 1;
      for (let p = 36; p <= 84; p += 12) {
        const y = Math.round(toY(p)) + 0.5;
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(cssW, y);
        ctx.stroke();
      }
      for (let s = Math.ceil(winStart); s <= Math.floor(winEnd); s += 2) {
        const x = Math.round(toX(s)) + 0.5;
        ctx.beginPath();
        ctx.moveTo(x, 0);
        ctx.lineTo(x, cssH);
        ctx.stroke();
        ctx.fillStyle = textMuted;
        ctx.font = "10px system-ui, sans-serif";
        ctx.fillText(formatTime(s), x + 3, 11);
      }

      const barH = Math.max(8, Math.floor((cssH - 26) / pitchRange) + 5);
      ctx.font = "700 9px system-ui, sans-serif";
      ctx.textBaseline = "middle";
      for (const [onset, dur, pitch, , hand, finger] of notes) {
        if (onset + dur < winStart || onset > winEnd) continue;
        const x = toX(onset);
        const w = Math.max(12, toX(onset + dur) - x);
        const y = toY(Math.max(minPitch, Math.min(maxPitch, pitch))) - barH / 2;
        const sounding = position >= onset && position <= onset + dur;
        ctx.fillStyle = hand === "R" ? rhColor : lhColor;
        ctx.beginPath();
        ctx.roundRect(x, y, w, barH, 3);
        ctx.fill();
        if (sounding) {
          ctx.strokeStyle = activeEdge;
          ctx.lineWidth = 1.5;
          ctx.stroke();
        }
        if (w >= 11) {
          ctx.fillStyle = onAccent;
          ctx.fillText(String(finger), x + 3, y + barH / 2 + 0.5);
        }
      }

      const px = toX(position);
      if (px >= 0 && px <= cssW) {
        ctx.strokeStyle = playheadColor;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(px, 0);
        ctx.lineTo(px, cssH);
        ctx.stroke();
      }
    };
    draw();
    return () => cancelAnimationFrame(raf);
  }, [notes, duration, player]);

  return (
    <div className="adaptive-canvas-wrap">
      <canvas
        ref={canvasRef}
        className="adaptive-canvas"
        onMouseMove={(e) => {
          const rect = e.currentTarget.getBoundingClientRect();
          const { winStart, winSec } = viewRef.current;
          const tSec = winStart + ((e.clientX - rect.left) / Math.max(1, rect.width)) * winSec;
          const yNorm = 1 - (e.clientY - rect.top - 12) / Math.max(1, rect.height - 26);
          const targetPitch = 28 + yNorm * (96 - 28);
          let best: FingeredNoteTuple | null = null;
          let bestDist = 3.5;
          for (const n of notes) {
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
              ? `${fmtPitch(best[2])} · ${best[4] === "R" ? "Tay phải" : "Tay trái"} · Ngón ${best[5]} (${formatTime(best[0])})`
              : null,
          );
        }}
        onMouseLeave={() => setHoverInfo(null)}
        onClick={(e) => {
          const rect = e.currentTarget.getBoundingClientRect();
          const { winStart, winSec } = viewRef.current;
          const frac = Math.max(0, Math.min(1, (e.clientX - rect.left) / Math.max(1, rect.width)));
          onSeek(winStart + frac * winSec);
        }}
        title={hoverInfo ?? "Nhấp vào thanh nốt để nghe thử tại vị trí bất kỳ"}
      />
      <div className="adaptive-canvas-hint">
        {hoverInfo ?? "Di chuột lên thanh nốt để xem cao độ và số ngón tay gợi ý · Nhấp để nghe thử tại vị trí đó"}
      </div>
    </div>
  );
}

export function AdaptiveDifficultyStudio({
  pid,
  project,
  selectedTake,
  player,
  onSelectTake,
  onProjectUpdated,
  onOpenScore,
  onPracticePiano,
}: {
  pid: string;
  project: ProjectDetail;
  selectedTake: Take | null;
  player: Player;
  onSelectTake: (tid: string) => void;
  onProjectUpdated: (detail: ProjectDetail) => void;
  onOpenScore: (tid: string) => void;
  onPracticePiano: (tid: string) => void;
}) {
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
  const [autoTransposeEasy, setAutoTransposeEasy] = useState<boolean>(initPrefs.defaultAutoTransposeEasyKey);
  const [manualTranspose, setManualTranspose] = useState<number>(0);
  const [auditionMode, setAuditionMode] = useState<"after" | "before">("after");
  const [customName, setCustomName] = useState("");
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [savedResult, setSavedResult] = useState<AdaptiveArrangeApplyResponse | null>(null);

  const preview = useQuery({
    queryKey: [
      "adaptive-preview",
      pid,
      targetKind,
      effectiveTakeId,
      level,
      handSize,
      autoTransposeEasy,
      manualTranspose,
    ],
    queryFn: () =>
      api.previewAdaptiveDifficulty(pid, {
        target: targetKind,
        take_id: effectiveTakeId,
        level,
        hand_size: handSize,
        auto_transpose_easy_key: autoTransposeEasy,
        transpose_semitones: manualTranspose,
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
    setAutoTransposeEasy(!!spec?.defaultAutoTranspose);
    setManualTranspose(0);
  };

  const handleSaveTake = async () => {
    setSaving(true);
    setSaveError(null);
    try {
      const res = await api.applyAdaptiveDifficulty(pid, {
        target: targetKind,
        take_id: effectiveTakeId,
        level,
        hand_size: handSize,
        auto_transpose_easy_key: autoTransposeEasy,
        transpose_semitones: manualTranspose,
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

  const handBadge = HAND_SIZES.find((h) => h.id === handSize)?.badge ?? "Cỡ tay vừa";
  const currentLevelLabel = LEVELS.find((l) => l.id === level)?.label ?? "Trung cấp";
  const lhCounts = data?.after.difficulty.fingering.left_hand_counts ?? {};
  const rhCounts = data?.after.difficulty.fingering.right_hand_counts ?? {};
  const maxFingerCount = Math.max(
    1,
    ...[1, 2, 3, 4, 5].flatMap((f) => [lhCounts[String(f)] ?? 0, rhCounts[String(f)] ?? 0]),
  );

  return (
    <div className="adaptive-wrap">
      <div className="adaptive-topbar">
        <div className="adaptive-topbar-left">
          <span className="adaptive-topbar-title">Chuyển soạn theo trình độ &amp; gợi ý ngón tay</span>
          <div className="segmented small">
            <button
              type="button"
              className={targetKind === "take" ? "on" : ""}
              disabled={doneTakes.length === 0}
              onClick={() => setTargetKind("take")}
            >
              Từ bản phối ({doneTakes.length})
            </button>
            <button
              type="button"
              className={targetKind === "source" ? "on" : ""}
              disabled={!project.source}
              onClick={() => setTargetKind("source")}
            >
              Từ MIDI gốc
            </button>
          </div>
          {targetKind === "take" && doneTakes.length > 0 && (
            <select
              value={effectiveTakeId ?? ""}
              onChange={(e) => onSelectTake(e.target.value)}
              aria-label="Chọn bản phối nguồn"
            >
              {doneTakes.map((tk) => (
                <option key={tk.id} value={tk.id}>
                  {takeLabel(tk, t)} ({tk.notes ?? 0} nốt)
                </option>
              ))}
            </select>
          )}
        </div>
        <div className="adaptive-topbar-right">
          <div className="segmented small" role="group" aria-label="Nghe thử trước và sau">
            <button
              type="button"
              className={auditionMode === "after" ? "on" : ""}
              onClick={() => setAuditionMode("after")}
            >
              Nghe bản mới
            </button>
            <button
              type="button"
              className={auditionMode === "before" ? "on" : ""}
              onClick={() => setAuditionMode("before")}
            >
              Nghe bản gốc
            </button>
          </div>
        </div>
      </div>

      {/* 4 Level Cards */}
      <div className="adaptive-levels" role="radiogroup" aria-label="Chọn trình độ chuyển soạn">
        {LEVELS.map((item) => (
          <button
            key={item.id}
            type="button"
            role="radio"
            aria-checked={level === item.id}
            className={`adaptive-level-card ${level === item.id ? "active" : ""}`}
            onClick={() => handleSelectLevel(item.id)}
          >
            <div className="adaptive-level-head">
              <span className="adaptive-level-name">{item.label}</span>
              <span className="adaptive-level-grade">{item.tag}</span>
            </div>
            <span className="adaptive-level-desc">{item.desc}</span>
          </button>
        ))}
      </div>

      {/* Hand Size + Key Transposition */}
      <div className="adaptive-controls-row">
        <div className="adaptive-control-group">
          <span className="adaptive-control-label">Cỡ bàn tay</span>
          <div className="segmented small">
            {HAND_SIZES.map((hs) => (
              <button
                key={hs.id}
                type="button"
                className={handSize === hs.id ? "on" : ""}
                onClick={() => setHandSize(hs.id)}
              >
                {hs.label}
              </button>
            ))}
          </div>
        </div>

        <label className="adaptive-control-group">
          <input
            type="checkbox"
            checked={autoTransposeEasy}
            onChange={(e) => {
              setAutoTransposeEasy(e.target.checked);
              if (e.target.checked) setManualTranspose(0);
            }}
          />
          <span>Đưa về giọng ít phím đen (C / Am)</span>
        </label>

        <div className="adaptive-control-group">
          <span className="adaptive-control-label">
            Dịch tông: {manualTranspose > 0 ? `+${manualTranspose}` : manualTranspose} bán âm
          </span>
          <input
            type="range"
            min={-6}
            max={6}
            step={1}
            value={manualTranspose}
            onChange={(e) => {
              const v = Number(e.target.value);
              setManualTranspose(v);
              if (v !== 0) setAutoTransposeEasy(false);
            }}
          />
        </div>
      </div>

      {preview.isError && <div className="alert">{(preview.error as Error).message}</div>}

      {preview.isLoading && !data ? (
        <div className="adaptive-card muted">
          <span className="spinner small" /> Đang phân tích giọng bài hát và tính toán thế ngón tay…
        </div>
      ) : data ? (
        <>
          {/* Clean Key & Score Summary Bar */}
          <div className="adaptive-key-banner">
            <div className="adaptive-key-flow">
              <span className="adaptive-key-caption">Giọng bài hát</span>
              <span className="adaptive-pill">{data.detected_key.label_vi}</span>
              <span className="muted">→</span>
              <span className="adaptive-pill accent">
                {data.target_key.label_vi}
                {data.transpose_semitones !== 0
                  ? ` (${data.transpose_semitones > 0 ? "+" : ""}${data.transpose_semitones} bán âm)`
                  : " · giữ nguyên"}
              </span>
            </div>
            <div className="adaptive-key-flow">
              <span className={`adaptive-pill ${data.delta.difficulty_delta <= 0 ? "ok" : "warn"}`}>
                Độ khó: {data.before.difficulty.difficulty_score} → {data.after.difficulty.difficulty_score} / 10
              </span>
              <span className={`adaptive-pill ${data.delta.ergonomic_delta >= 0 ? "ok" : "warn"}`}>
                Thoải mái bàn tay: {data.after.difficulty.fingering.ergonomic_score}/100
              </span>
            </div>
          </div>

          {/* Interactive Fingered Piano Roll */}
          <div className="adaptive-roll-card">
            <div className="adaptive-roll-head">
              <b>Xem trước phân tay và số ngón gợi ý (1–5)</b>
              <div className="adaptive-legend">
                <span>
                  <span className="adaptive-legend-dot rh" />
                  Tay phải
                </span>
                <span>
                  <span className="adaptive-legend-dot lh" />
                  Tay trái
                </span>
                <span>
                  {data.after.note_count} nốt ({data.delta.note_delta_pct > 0 ? "+" : ""}
                  {data.delta.note_delta_pct}%)
                </span>
              </div>
            </div>
            <FingeredRollCanvas
              notes={data.after.fingered_notes}
              duration={Math.max(data.after.duration, 1)}
              player={player}
              onSeek={(sec) => player.seek(sec)}
            />
          </div>

          {/* Easy-to-read Comparison Cards */}
          <div className="adaptive-metrics-grid">
            <div className="adaptive-card">
              <div className="adaptive-card-head">
                <span className="adaptive-card-title">Mức độ dễ chơi</span>
                <span className="adaptive-card-tag">{data.after.difficulty.grade_label}</span>
              </div>
              <div className="adaptive-kpi-strip">
                <div className="adaptive-kpi">
                  <span className="adaptive-kpi-label">Điểm độ khó</span>
                  <span className="adaptive-kpi-val">{data.after.difficulty.difficulty_score} / 10</span>
                  <span className="adaptive-kpi-sub">Bản gốc: {data.before.difficulty.difficulty_score}</span>
                </div>
                <div className="adaptive-kpi">
                  <span className="adaptive-kpi-label">Tầm với tối đa</span>
                  <span className="adaptive-kpi-val">{data.delta.max_span_after} bán âm</span>
                  <span className="adaptive-kpi-sub">Bản gốc: {data.delta.max_span_before}</span>
                </div>
                <div className="adaptive-kpi">
                  <span className="adaptive-kpi-label">Bấm cùng lúc</span>
                  <span className="adaptive-kpi-val">{data.after.difficulty.p95_polyphony} nốt</span>
                  <span className="adaptive-kpi-sub">Bản gốc: {data.before.difficulty.p95_polyphony}</span>
                </div>
              </div>
              <div className="adaptive-axis-list">
                {AXES_META.map((ax) => {
                  const beforeVal = data.before.difficulty.axes[ax.key];
                  const afterVal = data.after.difficulty.axes[ax.key];
                  return (
                    <div className="adaptive-axis-row" key={ax.key}>
                      <div className="adaptive-axis-meta">
                        <span>{ax.label}</span>
                        <span>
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
                <span className="adaptive-card-title">Độ thoải mái bàn tay</span>
                <span className="adaptive-card-tag">{handBadge}</span>
              </div>
              <div className="adaptive-kpi-strip">
                <div className="adaptive-kpi">
                  <span className="adaptive-kpi-label">Điểm thoải mái</span>
                  <span className="adaptive-kpi-val">{data.after.difficulty.fingering.ergonomic_score}/100</span>
                  <span className="adaptive-kpi-sub">
                    Bản gốc: {data.before.difficulty.fingering.ergonomic_score}
                  </span>
                </div>
                <div className="adaptive-kpi">
                  <span className="adaptive-kpi-label">Lần dời thế tay</span>
                  <span className="adaptive-kpi-val">{data.after.difficulty.fingering.hand_shifts}</span>
                  <span className="adaptive-kpi-sub">
                    Bản gốc: {data.before.difficulty.fingering.hand_shifts}
                  </span>
                </div>
                <div className="adaptive-kpi">
                  <span className="adaptive-kpi-label">Ngón cái phím đen</span>
                  <span className="adaptive-kpi-val">{data.after.difficulty.fingering.thumb_on_black}</span>
                  <span className="adaptive-kpi-sub">
                    Chéo gượng: {data.after.difficulty.fingering.awkward_crossings}
                  </span>
                </div>
              </div>
              <div className="adaptive-finger-section">
                <div className="adaptive-finger-head">
                  <span className="muted small">Phân bố tải lên 5 ngón tay</span>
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
                        <span className="muted">
                          {lc} / {rc}
                        </span>
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          </div>

          {/* Save as New Take + Instant Fingered Sheet */}
          <div className="adaptive-save-bar">
            <input
              type="text"
              className="adaptive-save-input"
              value={customName}
              onChange={(e) => setCustomName(e.target.value)}
              placeholder={`Đặt tên bản phối mới (mặc định: ${currentLevelLabel})`}
            />
            <button
              type="button"
              className="btn primary"
              disabled={saving}
              onClick={handleSaveTake}
            >
              {saving ? "Đang lưu bản phối & tạo Sheet…" : "Lưu thành bản phối mới kèm Sheet"}
            </button>
          </div>

          {saveError && <div className="alert">{saveError}</div>}

          {savedResult && (
            <div className="adaptive-banner-ok">
              <span>
                Đã tạo bản phối mới kèm bản nhạc đánh số ngón (1–5) — Độ khó{" "}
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
        </>
      ) : null}
    </div>
  );
}
