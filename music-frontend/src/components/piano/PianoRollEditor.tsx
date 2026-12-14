// Inline interactive MIDI Piano Roll Editor embedded directly inside Piano & Takes.
// Supports select/drag/transpose, edge-resize, click/drag/double-click add note, delete,
// optional 1-click Smart Auto-Fix, undo/reset, live audition, and non-destructive save/revert.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  api,
  type MidiRepairDiffNote,
  type MidiRepairManualAdd,
  type MidiRepairManualUpdate,
  type MidiRepairOptions,
  type MidiRepairPreviewResponse,
  type ProjectDetail,
} from "../../features/user/studio/api";
import { formatTime } from "../../features/user/studio/utils/params";
import type { Player } from "../../features/user/studio/utils/player";
import { usePlayerState } from "./PlayerBar";

type ToolMode = "select" | "draw";
type AuditionMode = "after" | "before";

type ManualState = {
  deletes: number[];
  keeps: number[];
  updates: Record<number, MidiRepairManualUpdate>;
  adds: MidiRepairManualAdd[];
};

type NoteDragState = {
  mode: "move" | "resize-left" | "resize-right";
  note: MidiRepairDiffNote;
  startX: number;
  startY: number;
  origOnset: number;
  origDur: number;
  origPitch: number;
  curOnset: number;
  curDur: number;
  curPitch: number;
  moved: boolean;
};

type DrawDraftState = {
  onset: number;
  duration: number;
  pitch: number;
  startX: number;
  moved: boolean;
};

export type PianoRollEditorProps = {
  pid: string;
  target: "take" | "source";
  takeId: string | null;
  targetLabel: string;
  player: Player;
  height?: number;
  onSaved: (detail: ProjectDetail, createdTakeId?: string | null) => void;
  onError: (msg: string) => void;
};

const EMPTY_MANUAL: ManualState = { deletes: [], keeps: [], updates: {}, adds: [] };
const NOTE_NAMES = ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B"];
const BLACK_PITCH_CLASSES = [1, 3, 6, 8, 10];
const MIN_PITCH = 21;
const MAX_PITCH = 108;
const CHORD_H = 20;
const PEDAL_H = 10;
const CANVAS_FONT = `system-ui, "Segoe UI", sans-serif`;

const AUTO_FIX_OPTIONS: MidiRepairOptions = {
  remove_ghost_notes: true,
  min_duration_ms: 35,
  min_velocity: 18,
  fix_overlaps: true,
  duplicate_window_ms: 30,
  rearticulate_gap_ms: 15,
  clamp_piano_range: true,
  fix_hand_span: true,
  split_pitch: 60,
  max_hand_span: 15,
  max_polyphony: 10,
  smart_quantize: true,
  quantize_strength: 0.5,
  grid_subdivision: "16th",
  normalize_velocity: true,
  vel_min: 34,
  vel_max: 114,
  melody_boost: 8,
  clean_pedals: true,
  max_pedal_sec: 4.0,
  repedal_on_chord: true,
};

const MANUAL_ONLY_OPTIONS: MidiRepairOptions = {
  ...AUTO_FIX_OPTIONS,
  remove_ghost_notes: false,
  fix_overlaps: false,
  clamp_piano_range: false,
  fix_hand_span: false,
  smart_quantize: false,
  quantize_strength: 0,
  normalize_velocity: false,
  clean_pedals: false,
};

function noteName(pitch: number): string {
  return NOTE_NAMES[((pitch % 12) + 12) % 12] + (Math.floor(pitch / 12) - 1);
}

function snapToBeatGrid(timeSec: number, beats: number[] | undefined, subdiv = 4): number {
  const t = Math.max(0, timeSec);
  if (!beats || beats.length < 2) {
    return Math.max(0, Math.round(t / 0.0625) * 0.0625);
  }
  let lo = 0;
  let hi = beats.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (beats[mid] < t) lo = mid + 1;
    else hi = mid;
  }
  const idx = Math.max(1, Math.min(beats.length - 1, lo));
  const b0 = beats[idx - 1];
  const b1 = beats[idx];
  const beatDur = b1 - b0;
  if (beatDur < 0.15 || beatDur > 2.5) {
    return Math.max(0, Math.round(t / 0.0625) * 0.0625);
  }
  const step = beatDur / subdiv;
  return Math.max(0, Number((b0 + Math.round((t - b0) / step) * step).toFixed(3)));
}

function defaultNoteDur(beats: number[] | undefined, onset: number): number {
  if (!beats || beats.length < 2) return 0.35;
  let idx = 1;
  while (idx < beats.length - 1 && beats[idx] < onset) idx++;
  const bd = beats[idx] - beats[idx - 1];
  if (bd >= 0.25 && bd <= 1.5) return Number(Math.max(0.2, Math.min(0.65, bd * 0.5)).toFixed(3));
  return 0.35;
}

export function PianoRollEditor({
  pid,
  target,
  takeId,
  targetLabel,
  player,
  height = 390,
  onSaved,
  onError,
}: PianoRollEditorProps) {
  usePlayerState(player);

  const [toolMode, setToolMode] = useState<ToolMode>("select");
  const [auditionMode, setAuditionMode] = useState<AuditionMode>("after");
  const [autoFix, setAutoFix] = useState(false);
  const [manual, setManual] = useState<ManualState>(EMPTY_MANUAL);
  const [history, setHistory] = useState<ManualState[]>([]);
  const [selectedIdx, setSelectedIdx] = useState<number | null>(null);
  const [hoveredIdx, setHoveredIdx] = useState<number>(-1);
  const [showRemoved, setShowRemoved] = useState(false);
  const [snapEnabled, setSnapEnabled] = useState(true);
  const [zoom, setZoom] = useState(10);
  const [pitchSpan, setPitchSpan] = useState(36);
  const [pitchOffset, setPitchOffset] = useState(0);
  const [fullHeight, setFullHeight] = useState(false);
  const [preview, setPreview] = useState<MidiRepairPreviewResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveMenuOpen, setSaveMenuOpen] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const nextAddIdRef = useRef(-1);
  const reqSeqRef = useRef(0);
  const saveMenuRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const keyboardRef = useRef<HTMLCanvasElement>(null);
  const view = useRef({ start: 0, seconds: 10 });
  const bgDrag = useRef<{ x: number; t: number; moved: boolean } | null>(null);
  const noteDrag = useRef<NoteDragState | null>(null);
  const drawDraft = useRef<DrawDraftState | null>(null);
  const hoverGhost = useRef<{ onset: number; pitch: number } | null>(null);
  const geomRef = useRef({ lo: 48, hi: 83, top: CHORD_H, rowH: 10 });
  const heldPointers = useRef(new Map<number, number>());
  const requestedZoom = useRef(zoom);
  const requestedSpan = useRef(pitchSpan);
  const snapRef = useRef(snapEnabled);

  const options = autoFix ? AUTO_FIX_OPTIONS : MANUAL_ONLY_OPTIONS;

  useEffect(() => {
    if (!saveMenuOpen) return;
    const onDown = (e: MouseEvent) => {
      if (saveMenuRef.current && !saveMenuRef.current.contains(e.target as Node)) setSaveMenuOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [saveMenuOpen]);

  useEffect(() => {
    requestedZoom.current = zoom;
  }, [zoom]);
  useEffect(() => {
    requestedSpan.current = pitchSpan;
  }, [pitchSpan]);
  useEffect(() => {
    snapRef.current = snapEnabled;
  }, [snapEnabled]);

  const previewTone = useCallback(
    (pitch: number, velocity = 84) => {
      const id = -10000 - pitch;
      if (player.startManualNote(id, pitch, velocity)) {
        window.setTimeout(() => player.stopManualNote(id), 180);
      }
    },
    [player],
  );

  // Fetch live diff preview from backend MIDI repair engine (debounced)
  useEffect(() => {
    const seq = ++reqSeqRef.current;
    const timer = window.setTimeout(async () => {
      setLoading(true);
      try {
        const res = await api.previewMidiRepair(pid, {
          target,
          take_id: target === "take" ? takeId : null,
          options,
          manual_deletes: manual.deletes,
          manual_keeps: manual.keeps,
          manual_updates: Object.values(manual.updates),
          manual_adds: manual.adds,
        });
        if (reqSeqRef.current === seq) {
          setPreview(res);
        }
      } catch (err) {
        if (reqSeqRef.current === seq) {
          onError(err instanceof Error ? err.message : String(err));
        }
      } finally {
        if (reqSeqRef.current === seq) setLoading(false);
      }
    }, 110);
    return () => window.clearTimeout(timer);
  }, [pid, target, takeId, options, manual, onError]);

  // Feed active audition notes into the shared bottom PlayerBar
  useEffect(() => {
    if (!preview) return;
    const notes = auditionMode === "before" ? preview.before.notes : preview.after.notes;
    player.setNotes(notes);
  }, [preview, auditionMode, player]);

  const manualEditCount =
    manual.deletes.length + manual.keeps.length + Object.keys(manual.updates).length + manual.adds.length;
  const autoChangedCount =
    (preview?.diff.modified_count ?? 0) + (preview?.diff.removed_count ?? 0) + (preview?.diff.added_count ?? 0);
  const hasUnsavedChanges = manualEditCount > 0 || (autoFix && autoChangedCount > 0);
  const hasRemovedNotes = (preview?.diff.removed_count ?? 0) > 0 || manual.deletes.length > 0;

  const selectedNote = useMemo(() => {
    if (selectedIdx == null || !preview) return null;
    return preview.diff.notes.find((n) => n.idx === selectedIdx) ?? null;
  }, [preview, selectedIdx]);

  const commitManual = useCallback((updater: (cur: ManualState) => ManualState) => {
    setManual((cur) => {
      setHistory((h) => [...h.slice(-29), cur]);
      return updater(cur);
    });
  }, []);

  const handleAddNote = useCallback(
    (onset: number, pitch: number, duration = 0.35, velocity = 84) => {
      const idx = nextAddIdRef.current--;
      const added: MidiRepairManualAdd = {
        idx,
        onset: Math.max(0, Number(onset.toFixed(3))),
        duration: Math.max(0.05, Math.min(8.0, Number(duration.toFixed(3)))),
        pitch: Math.max(MIN_PITCH, Math.min(MAX_PITCH, Math.round(pitch))),
        velocity: Math.max(1, Math.min(127, Math.round(velocity))),
      };
      commitManual((cur) => ({ ...cur, adds: [...cur.adds, added] }));
      setSelectedIdx(idx);
      setAuditionMode("after");
      previewTone(added.pitch, added.velocity);
    },
    [commitManual, previewTone],
  );

  const handlePatchNote = useCallback(
    (note: MidiRepairDiffNote, patch: Partial<Omit<MidiRepairManualUpdate, "idx">>, audition = false) => {
      const nextOnset = patch.onset != null ? Math.max(0, Number(patch.onset.toFixed(3))) : note.onset;
      const nextPitch =
        patch.pitch != null ? Math.max(MIN_PITCH, Math.min(MAX_PITCH, Math.round(patch.pitch))) : note.pitch;
      const nextDur =
        patch.duration != null ? Math.max(0.04, Math.min(8.0, Number(patch.duration.toFixed(3)))) : note.duration;
      const nextVel =
        patch.velocity != null ? Math.max(1, Math.min(127, Math.round(patch.velocity))) : note.velocity;
      if (note.idx < 0 || note.status === "manual_added") {
        commitManual((cur) => ({
          ...cur,
          adds: cur.adds.map((a) =>
            a.idx === note.idx ? { ...a, onset: nextOnset, pitch: nextPitch, duration: nextDur, velocity: nextVel } : a,
          ),
        }));
      } else {
        commitManual((cur) => ({
          ...cur,
          deletes: cur.deletes.filter((id) => id !== note.idx),
          keeps: cur.keeps.includes(note.idx) ? cur.keeps : [...cur.keeps, note.idx],
          updates: {
            ...cur.updates,
            [note.idx]: {
              ...(cur.updates[note.idx] ?? { idx: note.idx }),
              idx: note.idx,
              onset: nextOnset,
              pitch: nextPitch,
              duration: nextDur,
              velocity: nextVel,
            },
          },
        }));
      }
      setAuditionMode("after");
      if (audition) previewTone(nextPitch, nextVel);
    },
    [commitManual, previewTone],
  );

  const handleToggleDelete = useCallback(
    (note: MidiRepairDiffNote) => {
      if (note.idx < 0 || note.status === "manual_added") {
        commitManual((cur) => ({ ...cur, adds: cur.adds.filter((a) => a.idx !== note.idx) }));
        setSelectedIdx(null);
        return;
      }
      commitManual((cur) => {
        if (note.status === "manual_deleted") {
          return { ...cur, deletes: cur.deletes.filter((id) => id !== note.idx) };
        }
        if (note.status === "removed") {
          return {
            ...cur,
            keeps: cur.keeps.includes(note.idx) ? cur.keeps : [...cur.keeps, note.idx],
            deletes: cur.deletes.filter((id) => id !== note.idx),
          };
        }
        const nextUpdates = { ...cur.updates };
        delete nextUpdates[note.idx];
        return {
          ...cur,
          deletes: cur.deletes.includes(note.idx) ? cur.deletes : [...cur.deletes, note.idx],
          keeps: cur.keeps.filter((id) => id !== note.idx),
          updates: nextUpdates,
        };
      });
    },
    [commitManual],
  );

  const handleUndo = useCallback(() => {
    setHistory((h) => {
      if (!h.length) return h;
      setManual(h[h.length - 1]);
      return h.slice(0, -1);
    });
  }, []);

  // Keyboard shortcuts while editing
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (el && ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName)) return;
      if (e.key === "Escape") {
        if (toolMode === "draw") setToolMode("select");
        else if (selectedIdx != null) setSelectedIdx(null);
      } else if (!e.ctrlKey && !e.metaKey && !e.altKey && e.key.toLowerCase() === "b") {
        e.preventDefault();
        setToolMode((m) => (m === "draw" ? "select" : "draw"));
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
        e.preventDefault();
        handleUndo();
      } else if ((e.key === "Delete" || e.key === "Backspace") && selectedNote) {
        e.preventDefault();
        handleToggleDelete(selectedNote);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [toolMode, selectedIdx, selectedNote, handleUndo, handleToggleDelete]);

  const handleSave = async (saveMode: "new_take" | "overwrite") => {
    setSaveMenuOpen(false);
    setSaving(true);
    setNotice(null);
    try {
      const resolvedSaveMode =
        saveMode === "new_take" ? "new_take" : target === "take" ? "overwrite_take" : "overwrite_source";
      const res = await api.applyMidiRepair(pid, {
        target,
        take_id: target === "take" ? takeId : null,
        save_mode: resolvedSaveMode,
        name: saveMode === "new_take" ? `${targetLabel} (Đã sửa)` : undefined,
        options,
        manual_deletes: manual.deletes,
        manual_keeps: manual.keeps,
        manual_updates: Object.values(manual.updates),
        manual_adds: manual.adds,
      });
      setManual(EMPTY_MANUAL);
      setHistory([]);
      setSelectedIdx(null);
      setAutoFix(false);
      setNotice(saveMode === "new_take" ? "Đã lưu thành Take mới." : "Đã cập nhật trực tiếp bản hiện tại.");
      onSaved(res.project, res.created_take_id);
    } catch (err) {
      onError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  const handleRevert = async () => {
    setSaveMenuOpen(false);
    setSaving(true);
    setNotice(null);
    try {
      const res = await api.revertMidiRepair(pid, {
        target,
        take_id: target === "take" ? takeId : null,
      });
      setManual(EMPTY_MANUAL);
      setHistory([]);
      setSelectedIdx(null);
      setNotice("Đã khôi phục bản MIDI trước khi chỉnh sửa.");
      onSaved(res.project, null);
    } catch (err) {
      onError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  // --- Canvas geometry & interaction ---
  const dataRef = useRef({ preview, auditionMode, toolMode, showRemoved, hoveredIdx, selectedIdx });
  useEffect(() => {
    dataRef.current = { preview, auditionMode, toolMode, showRemoved, hoveredIdx, selectedIdx };
    if (toolMode !== "draw") hoverGhost.current = null;
  }, [preview, auditionMode, toolMode, showRemoved, hoveredIdx, selectedIdx]);

  const computeRange = useCallback((p: MidiRepairPreviewResponse | null, spanReq: number, offset: number) => {
    let lo = MAX_PITCH;
    let hi = MIN_PITCH;
    for (const n of p?.diff.notes ?? []) {
      if (n.pitch >= MIN_PITCH && n.pitch <= MAX_PITCH) {
        lo = Math.min(lo, n.pitch);
        hi = Math.max(hi, n.pitch);
      }
    }
    const baseCenter = hi < lo ? 62 : (lo + hi) / 2;
    const span = Math.max(16, Math.min(88, spanReq));
    const center = Math.max(
      MIN_PITCH + (span - 1) / 2,
      Math.min(MAX_PITCH - (span - 1) / 2, baseCenter + offset),
    );
    const rLo = Math.max(MIN_PITCH, Math.floor(center - (span - 1) / 2));
    const rHi = Math.min(MAX_PITCH, rLo + span - 1);
    return { lo: Math.max(MIN_PITCH, rHi - span + 1), hi: rHi };
  }, []);

  const timeAt = useCallback(
    (clientX: number) => {
      const rect = canvasRef.current!.getBoundingClientRect();
      const dur = dataRef.current.preview?.after.duration || player.duration || 1;
      return Math.max(0, Math.min(dur, view.current.start + ((clientX - rect.left) / rect.width) * view.current.seconds));
    },
    [player],
  );

  const pitchAt = useCallback((clientY: number): number | null => {
    const canvas = canvasRef.current;
    if (!canvas) return null;
    const rect = canvas.getBoundingClientRect();
    const y = clientY - rect.top;
    const { lo, hi, top, rowH } = geomRef.current;
    if (y < top || y > rect.height - PEDAL_H) return null;
    return Math.max(lo, Math.min(hi, hi - Math.floor((y - top) / rowH)));
  }, []);

  const hitTestNote = useCallback(
    (clientX: number, clientY: number): { note: MidiRepairDiffNote; edge: "left" | "right" | "body" } | null => {
      const { preview: p, showRemoved: showRem } = dataRef.current;
      const canvas = canvasRef.current;
      if (!p || !canvas) return null;
      const rect = canvas.getBoundingClientRect();
      const x = clientX - rect.left;
      const y = clientY - rect.top;
      const { lo, hi, top, rowH } = geomRef.current;
      if (y < top || y > rect.height - PEDAL_H) return null;

      const t0 = view.current.start;
      const spanSec = view.current.seconds;
      const xOf = (sec: number) => ((sec - t0) / spanSec) * rect.width;
      const yOf = (pitch: number) => top + (hi - pitch) * rowH;

      let best: { note: MidiRepairDiffNote; edge: "left" | "right" | "body"; dist: number } | null = null;
      const yPad = rowH < 10 ? 3 : 1.5;

      for (const n of p.diff.notes) {
        if (!showRem && (n.status === "removed" || n.status === "manual_deleted")) continue;
        if (n.pitch < lo || n.pitch > hi) continue;
        const ny = yOf(n.pitch);
        if (y < ny - yPad || y > ny + rowH + yPad) continue;
        const x0 = xOf(n.onset);
        const nw = Math.max(8, (n.duration / spanSec) * rect.width);
        const x1 = x0 + nw;
        if (x < x0 - 4 || x > x1 + 5) continue;
        const edge: "left" | "right" | "body" =
          x >= x1 - 7 ? "right" : nw >= 18 && x <= x0 + 6 ? "left" : "body";
        const dist = Math.abs(y - (ny + rowH / 2)) + (n.status === "kept" ? 0.5 : 0);
        if (!best || dist < best.dist) best = { note: n, edge, dist };
      }
      return best ? { note: best.note, edge: best.edge } : null;
    },
    [],
  );

  // Canvas render loop
  useEffect(() => {
    const canvas = canvasRef.current!;
    const ctx = canvas.getContext("2d")!;
    const keyboard = keyboardRef.current!;
    const keyCtx = keyboard.getContext("2d")!;
    let raf = 0;

    const readPalette = () => {
      const s = getComputedStyle(canvas);
      const keys = [
        "--roll-bg",
        "--roll-black-key",
        "--roll-grid",
        "--roll-text",
        "--roll-key-light",
        "--roll-key-dark",
        "--roll-key-edge",
        "--accent",
        "--accent-2",
        "--accent-soft",
        "--on-accent",
        "--panel",
        "--ok",
        "--warning",
        "--danger",
        "--playhead",
        "--loop",
      ];
      return Object.fromEntries(keys.map((k) => [k, s.getPropertyValue(k).trim()]));
    };
    let palette = readPalette();

    const draw = () => {
      raf = requestAnimationFrame(draw);
      const { preview: p, auditionMode: am, toolMode: tm, showRemoved: showRem, hoveredIdx: hIdx, selectedIdx: sIdx } =
        dataRef.current;
      const activeDrag = noteDrag.current;
      const activeDraw = drawDraft.current;
      const ghost = hoverGhost.current;

      const dpr = window.devicePixelRatio || 1;
      const w = canvas.clientWidth;
      const h = canvas.clientHeight;
      const kw = keyboard.clientWidth;
      if (!w || !h || !kw) return;

      if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
        canvas.width = Math.round(w * dpr);
        canvas.height = Math.round(h * dpr);
      }
      if (keyboard.width !== Math.round(kw * dpr) || keyboard.height !== Math.round(h * dpr)) {
        keyboard.width = Math.round(kw * dpr);
        keyboard.height = Math.round(h * dpr);
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      keyCtx.setTransform(dpr, 0, 0, dpr, 0, 0);

      const dur = p?.after.duration || player.duration || 16;
      const pos = player.position();
      const v = view.current;
      v.seconds = dur > 0 ? Math.min(requestedZoom.current, Math.max(2, dur)) : requestedZoom.current;
      if (player.playing && !activeDrag && (pos > v.start + v.seconds * 0.86 || pos < v.start)) {
        v.start = pos - v.seconds * 0.12;
      }
      v.start = Math.max(0, Math.min(v.start, Math.max(0, dur - v.seconds)));
      const t0 = v.start;
      const t1 = v.start + v.seconds;
      const xOf = (sec: number) => ((sec - t0) / v.seconds) * w;

      const { lo, hi } = computeRange(p, requestedSpan.current, pitchOffset);
      const top = CHORD_H;
      const bottom = h - PEDAL_H;
      const rowH = (bottom - top) / (hi - lo + 1);
      const yOf = (pitch: number) => top + (hi - pitch) * rowH;
      geomRef.current = { lo, hi, top, rowH };

      // Left keyboard
      keyCtx.fillStyle = palette["--roll-bg"];
      keyCtx.fillRect(0, 0, kw, h);
      const activePitches = new Set<number>();
      for (const n of player.notes) {
        if (n[0] > pos) break;
        if (pos < n[4]) activePitches.add(n[2]);
      }
      for (const pitch of heldPointers.current.values()) activePitches.add(pitch);
      if (activeDrag) activePitches.add(activeDrag.curPitch);
      if (activeDraw) activePitches.add(activeDraw.pitch);
      else if (tm === "draw" && ghost) activePitches.add(ghost.pitch);

      for (let pitch = lo; pitch <= hi; pitch++) {
        if (BLACK_PITCH_CLASSES.includes(pitch % 12)) continue;
        const y = yOf(pitch);
        keyCtx.fillStyle = activePitches.has(pitch) ? palette["--accent-soft"] : palette["--roll-key-light"];
        keyCtx.fillRect(0, y, kw, rowH);
        keyCtx.strokeStyle = palette["--roll-grid"];
        keyCtx.strokeRect(0.5, y + 0.5, kw - 1, Math.max(0, rowH - 1));
        if ((pitch % 12 === 0 && rowH >= 3) || rowH >= 13) {
          keyCtx.fillStyle = activePitches.has(pitch) ? palette["--accent"] : palette["--roll-text"];
          keyCtx.font = `600 ${rowH >= 10 ? 10 : 9}px ${CANVAS_FONT}`;
          keyCtx.textBaseline = "middle";
          keyCtx.fillText(noteName(pitch), 5, y + rowH / 2);
        }
      }
      for (let pitch = lo; pitch <= hi; pitch++) {
        if (!BLACK_PITCH_CLASSES.includes(pitch % 12)) continue;
        const y = yOf(pitch);
        keyCtx.fillStyle = activePitches.has(pitch) ? palette["--accent"] : palette["--roll-key-dark"];
        keyCtx.fillRect(0, y, kw * 0.64, Math.max(1, rowH));
      }

      // Main grid
      ctx.fillStyle = palette["--roll-bg"];
      ctx.fillRect(0, 0, w, h);
      ctx.fillStyle = palette["--roll-black-key"];
      for (let pitch = lo; pitch <= hi; pitch++) {
        if (BLACK_PITCH_CLASSES.includes(pitch % 12)) ctx.fillRect(0, yOf(pitch), w, rowH);
      }
      if (activeDrag && activeDrag.curPitch >= lo && activeDrag.curPitch <= hi) {
        ctx.fillStyle = palette["--accent-soft"];
        ctx.globalAlpha = 0.45;
        ctx.fillRect(0, yOf(activeDrag.curPitch), w, rowH);
        ctx.globalAlpha = 1;
      }
      ctx.fillStyle = palette["--roll-grid"];
      for (let pitch = lo; pitch <= hi; pitch++) {
        if (pitch % 12 === 0) ctx.fillRect(0, Math.round(yOf(pitch) + rowH), w, 1);
      }
      if (p?.beats?.length) {
        for (const b of p.beats) {
          if (b >= t0 && b <= t1) ctx.fillRect(Math.round(xOf(b)), top, 1, bottom - top);
        }
      } else {
        for (let s = Math.ceil(t0); s <= t1; s++) ctx.fillRect(Math.round(xOf(s)), top, 1, bottom - top);
      }

      if (player.loop) {
        const [a, b] = player.loop;
        ctx.globalAlpha = player.loopOn ? 1 : 0.4;
        ctx.fillStyle = palette["--loop"];
        ctx.fillRect(xOf(a), 0, xOf(b) - xOf(a), h);
        ctx.globalAlpha = 1;
      }

      // Notes
      if (p) {
        for (const n of p.diff.notes) {
          const isDrag = activeDrag?.note.idx === n.idx;
          const onset = isDrag ? activeDrag.curOnset : n.onset;
          const duration = isDrag ? activeDrag.curDur : n.duration;
          const pitch = isDrag ? activeDrag.curPitch : n.pitch;
          const isRemoved = !isDrag && (n.status === "removed" || n.status === "manual_deleted");
          if (isRemoved && !showRem) continue;
          if (onset > t1 || onset + duration < t0 || pitch < lo || pitch > hi) continue;

          const x = xOf(onset);
          const nw = Math.max(8, (duration / v.seconds) * w);
          const y = yOf(pitch) + 1;
          const nh = Math.max(4, rowH - 2);
          const isSelected = n.idx === sIdx || isDrag;
          const isHovered = n.idx === hIdx;

          if (isRemoved) {
            ctx.save();
            ctx.globalAlpha = isSelected || isHovered ? 0.9 : 0.4;
            ctx.fillStyle = palette["--danger"];
            ctx.beginPath();
            ctx.roundRect(x, y, nw, nh, 3);
            ctx.fill();
            ctx.strokeStyle = palette["--danger"];
            ctx.setLineDash([4, 2]);
            ctx.lineWidth = 1.4;
            ctx.stroke();
            ctx.restore();
          } else if (n.status === "manual_added") {
            ctx.globalAlpha = isSelected || isHovered ? 1 : 0.88;
            ctx.fillStyle = palette["--ok"];
            ctx.beginPath();
            ctx.roundRect(x, y, nw, nh, 3);
            ctx.fill();
            ctx.globalAlpha = 1;
          } else if (n.status === "modified" || isDrag) {
            ctx.globalAlpha = isSelected || isHovered ? 1 : 0.65 + 0.35 * (n.velocity / 127);
            ctx.fillStyle = isDrag ? palette["--accent"] : palette["--warning"];
            ctx.beginPath();
            ctx.roundRect(x, y, nw, nh, 3);
            ctx.fill();
            ctx.globalAlpha = 1;
          } else {
            ctx.globalAlpha = isSelected || isHovered ? 1 : 0.55 + 0.45 * (n.velocity / 127);
            ctx.fillStyle = am === "after" ? palette["--accent"] : palette["--accent-2"];
            ctx.beginPath();
            ctx.roundRect(x, y, nw, nh, 3);
            ctx.fill();
            ctx.globalAlpha = 1;
          }

          if (isSelected || isHovered) {
            ctx.strokeStyle = isSelected ? palette["--playhead"] : palette["--roll-text"];
            ctx.lineWidth = isSelected ? 2 : 1.2;
            ctx.beginPath();
            ctx.roundRect(x - 0.5, y - 0.5, nw + 1, nh + 1, 3.5);
            ctx.stroke();
            if (nw >= 14 && nh >= 7) {
              ctx.fillStyle = palette["--on-accent"];
              ctx.fillRect(x + nw - 3.5, y + 2.5, 1.5, Math.max(2, nh - 5));
            }
          }
          if (nh >= 11 && nw >= 24 && !isRemoved) {
            ctx.fillStyle = palette["--on-accent"];
            ctx.font = `600 9px ${CANVAS_FONT}`;
            ctx.textBaseline = "middle";
            ctx.fillText(noteName(pitch), x + 4, y + nh / 2 + 0.5);
          }
        }

        // Draw-mode ghost preview
        if (activeDraw) {
          const gx = xOf(activeDraw.onset);
          const gw = Math.max(10, (activeDraw.duration / v.seconds) * w);
          const gy = yOf(activeDraw.pitch) + 1;
          const gh = Math.max(4, rowH - 2);
          ctx.save();
          ctx.globalAlpha = 0.85;
          ctx.fillStyle = palette["--ok"];
          ctx.beginPath();
          ctx.roundRect(gx, gy, gw, gh, 3);
          ctx.fill();
          ctx.strokeStyle = palette["--playhead"];
          ctx.lineWidth = 1.6;
          ctx.stroke();
          ctx.restore();
        } else if (tm === "draw" && ghost && ghost.pitch >= lo && ghost.pitch <= hi) {
          const defDur = defaultNoteDur(p.beats, ghost.onset);
          const gx = xOf(ghost.onset);
          const gw = Math.max(10, (defDur / v.seconds) * w);
          const gy = yOf(ghost.pitch) + 1;
          const gh = Math.max(4, rowH - 2);
          ctx.save();
          ctx.globalAlpha = 0.35;
          ctx.fillStyle = palette["--ok"];
          ctx.beginPath();
          ctx.roundRect(gx, gy, gw, gh, 3);
          ctx.fill();
          ctx.globalAlpha = 0.9;
          ctx.strokeStyle = palette["--ok"];
          ctx.setLineDash([4, 2]);
          ctx.lineWidth = 1.2;
          ctx.stroke();
          ctx.restore();
        }

        // Floating tooltip during drag
        if (activeDrag && activeDrag.moved) {
          const lx = Math.max(8, Math.min(w - 156, xOf(activeDrag.curOnset)));
          const ly = Math.max(top + 6, yOf(activeDrag.curPitch) - 24);
          const label = `${noteName(activeDrag.curPitch)} · ${formatTime(activeDrag.curOnset)} · ${Math.round(activeDrag.curDur * 1000)}ms`;
          ctx.font = `700 11px ${CANVAS_FONT}`;
          const tw = ctx.measureText(label).width;
          ctx.fillStyle = palette["--panel"];
          ctx.strokeStyle = palette["--accent"];
          ctx.lineWidth = 1.2;
          ctx.beginPath();
          ctx.roundRect(lx, ly, tw + 14, 20, 6);
          ctx.fill();
          ctx.stroke();
          ctx.fillStyle = palette["--accent"];
          ctx.textBaseline = "middle";
          ctx.fillText(label, lx + 7, ly + 10);
        }

        const pedals = am === "before" ? p.before.pedals : p.after.pedals;
        ctx.fillStyle = palette["--accent"];
        ctx.globalAlpha = 0.45;
        for (const [a, b] of pedals) {
          if (a > t1 || b < t0) continue;
          ctx.fillRect(xOf(a), h - PEDAL_H + 3, Math.max(2, xOf(b) - xOf(a) - 1), PEDAL_H - 5);
        }
        ctx.globalAlpha = 1;
      }

      // Chords header strip
      ctx.fillStyle = palette["--roll-bg"];
      ctx.fillRect(0, 0, w, CHORD_H);
      if (p?.chords?.length) {
        ctx.font = `600 11px ${CANVAS_FONT}`;
        ctx.fillStyle = palette["--roll-text"];
        ctx.textBaseline = "middle";
        let lastX = -Infinity;
        for (const [ct, name] of p.chords) {
          if (ct > t1) break;
          const x = xOf(ct);
          if (x < -30 || x - lastX < 36) continue;
          ctx.fillText(name, x + 4, CHORD_H / 2);
          lastX = x;
        }
      }

      // Playhead & timestamps
      const px = xOf(pos);
      if (px >= 0 && px <= w) {
        ctx.fillStyle = palette["--playhead"];
        ctx.fillRect(px - 1, 0, 2, h);
      }
      ctx.font = `10px ${CANVAS_FONT}`;
      ctx.fillStyle = palette["--roll-text"];
      ctx.textBaseline = "bottom";
      const step = v.seconds > 24 ? 5 : v.seconds > 10 ? 2 : 1;
      for (let s = Math.ceil(t0 / step) * step; s <= t1; s += step) {
        ctx.fillText(formatTime(s), xOf(s) + 3, bottom - 2);
      }
    };

    const onTheme = () => {
      palette = readPalette();
    };
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    mq.addEventListener("change", onTheme);
    draw();
    return () => {
      cancelAnimationFrame(raf);
      mq.removeEventListener("change", onTheme);
    };
  }, [player, pitchOffset, computeRange]);

  // Wheel pan / zoom
  useEffect(() => {
    const canvas = canvasRef.current!;
    const host = canvas.parentElement!;
    const onWheel = (e: WheelEvent) => {
      const dur = dataRef.current.preview?.after.duration || player.duration || 30;
      const v = view.current;
      if (e.altKey) {
        e.preventDefault();
        setPitchSpan((s) => Math.max(16, Math.min(88, Math.round(s * Math.exp(e.deltaY * 0.002)))));
      } else if (e.shiftKey && !e.ctrlKey && !e.metaKey) {
        e.preventDefault();
        setPitchOffset((o) => Math.max(-44, Math.min(44, o - Math.sign(e.deltaY) * 3)));
      } else if (e.ctrlKey || e.metaKey) {
        e.preventDefault();
        const t = timeAt(e.clientX);
        const next = Math.min(Math.max(4, dur), Math.max(2, v.seconds * Math.exp(e.deltaY * 0.002)));
        v.start = Math.max(0, Math.min(t - ((t - v.start) * next) / v.seconds, Math.max(0, dur - next)));
        v.seconds = next;
        setZoom(Math.round(next));
      } else {
        const delta = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
        if (delta) e.preventDefault();
        v.start = Math.max(0, Math.min(v.start + (delta / 800) * v.seconds, Math.max(0, dur - v.seconds)));
      }
    };
    host.addEventListener("wheel", onWheel, { passive: false });
    return () => host.removeEventListener("wheel", onWheel);
  }, [player.duration, timeAt]);

  const rollHeightStyle = { height: fullHeight ? "min(68vh, 680px)" : `var(--roll-h, ${height}px)` };
  const scoreBefore = preview?.before.scores.overall;
  const scoreAfter = preview?.after.scores.overall;

  return (
    <div className={`roll pre-editor${fullHeight ? " roll-expanded" : ""}`}>
      <div className="pre-toolbar">
        <div className="pre-toolbar-group">
          <div className="segmented small" role="group" aria-label="Công cụ chỉnh sửa">
            <button
              type="button"
              className={toolMode === "select" ? "on" : ""}
              onClick={() => setToolMode("select")}
              title="Chọn, kéo di chuyển hoặc đổi độ dài nốt"
            >
              Chọn / Kéo
            </button>
            <button
              type="button"
              className={toolMode === "draw" ? "on" : ""}
              onClick={() => setToolMode("draw")}
              title="Nhấp hoặc kéo để thêm nốt mới (phím tắt: B)"
            >
              + Thêm nốt
            </button>
          </div>

          <div className="segmented small" role="group" aria-label="Chế độ nghe thử">
            <button
              type="button"
              className={auditionMode === "after" ? "on" : ""}
              onClick={() => setAuditionMode("after")}
            >
              Sau sửa
            </button>
            <button
              type="button"
              className={auditionMode === "before" ? "on" : ""}
              onClick={() => setAuditionMode("before")}
            >
              Bản gốc
            </button>
          </div>

          <button
            type="button"
            className={`pre-chip-btn ${autoFix ? "on" : ""}`}
            aria-pressed={autoFix}
            onClick={() => {
              setAutoFix((v) => !v);
              setAuditionMode("after");
            }}
            title="Tự động dọn nốt rác, chồng chéo, quãng tay & cân bằng lực nhấn"
          >
            ✦ Tự sửa lỗi
            {autoFix && scoreBefore != null && scoreAfter != null && (
              <span className="pre-score-badge">
                {scoreBefore}→{scoreAfter}
              </span>
            )}
          </button>

          {loading && <span className="spinner small" aria-label="Đang cập nhật xem trước" />}
        </div>

        <div className="pre-toolbar-group">
          <button
            type="button"
            className="btn small"
            disabled={history.length === 0}
            onClick={handleUndo}
            title="Hoàn tác thao tác gần nhất (Ctrl+Z)"
          >
            Hoàn tác
          </button>

          {hasUnsavedChanges && (
            <button
              type="button"
              className="btn small"
              onClick={() => {
                setManual(EMPTY_MANUAL);
                setHistory([]);
                setAutoFix(false);
                setSelectedIdx(null);
              }}
            >
              Đặt lại
            </button>
          )}

          <button
            type="button"
            className="btn small primary"
            disabled={saving || !hasUnsavedChanges}
            onClick={() => void handleSave("new_take")}
            title="Lưu các chỉnh sửa thành một bản phối (Take) mới không ghi đè bản cũ"
          >
            {saving ? "Đang lưu…" : "Lưu Take mới"}
          </button>

          <div className="studio-menu-wrap" ref={saveMenuRef}>
            <button
              type="button"
              className="studio-menu-btn"
              aria-label="Tùy chọn lưu khác"
              aria-expanded={saveMenuOpen}
              onClick={() => setSaveMenuOpen((v) => !v)}
            >
              ⋯
            </button>
            {saveMenuOpen && (
              <div className="studio-menu-dropdown" role="menu">
                <button
                  type="button"
                  role="menuitem"
                  disabled={saving || !hasUnsavedChanges}
                  onClick={() => void handleSave("overwrite")}
                >
                  Ghi đè {target === "take" ? "Take này" : "MIDI gốc"}
                </button>
                {preview?.has_backup && (
                  <button
                    type="button"
                    role="menuitem"
                    disabled={saving}
                    onClick={() => void handleRevert()}
                  >
                    Khôi phục bản gốc trước khi sửa
                  </button>
                )}
              </div>
            )}
          </div>
        </div>
      </div>

      {notice && (
        <div className="pre-notice" role="status" onClick={() => setNotice(null)}>
          <span>{notice}</span>
          <button type="button" aria-label="Đóng thông báo">×</button>
        </div>
      )}

      {selectedNote && (
        <div className="pre-inspector" role="region" aria-label="Chi tiết nốt đang chọn">
          <div className="pre-inspector-group">
            <strong className="mono">{noteName(selectedNote.pitch)}</strong>
            <button
              type="button"
              className="pre-mini-btn"
              onClick={() => handlePatchNote(selectedNote, { pitch: selectedNote.pitch - 1 }, true)}
              title="Hạ 1 nửa cung"
            >
              −1
            </button>
            <button
              type="button"
              className="pre-mini-btn"
              onClick={() => handlePatchNote(selectedNote, { pitch: selectedNote.pitch + 1 }, true)}
              title="Tăng 1 nửa cung"
            >
              +1
            </button>
            <span className="muted small mono">
              {formatTime(selectedNote.onset)} · {Math.round(selectedNote.duration * 1000)}ms
            </span>
            <button
              type="button"
              className="pre-mini-btn"
              onClick={() =>
                handlePatchNote(selectedNote, { duration: Math.max(0.06, selectedNote.duration - 0.08) })
              }
              title="Ngắn hơn"
            >
              Ngắn
            </button>
            <button
              type="button"
              className="pre-mini-btn"
              onClick={() => handlePatchNote(selectedNote, { duration: selectedNote.duration + 0.08 })}
              title="Dài hơn"
            >
              Dài
            </button>
            <label className="pre-vel-control">
              <span className="muted small">Lực</span>
              <input
                type="range"
                min={20}
                max={127}
                value={selectedNote.velocity}
                onChange={(e) => handlePatchNote(selectedNote, { velocity: Number(e.target.value) }, false)}
              />
              <span className="mono small">{selectedNote.velocity}</span>
            </label>
          </div>

          <div className="pre-inspector-group">
            <button
              type="button"
              className={`btn small ${selectedNote.status === "removed" || selectedNote.status === "manual_deleted" ? "" : "danger"}`}
              onClick={() => handleToggleDelete(selectedNote)}
            >
              {selectedNote.status === "removed" || selectedNote.status === "manual_deleted"
                ? "Khôi phục nốt"
                : "Xóa nốt"}
            </button>
            <button
              type="button"
              className="pre-mini-btn"
              onClick={() => setSelectedIdx(null)}
              aria-label="Bỏ chọn nốt"
            >
              ×
            </button>
          </div>
        </div>
      )}

      <div className="roll-content">
        <canvas
          ref={keyboardRef}
          className="piano-keyboard"
          style={rollHeightStyle}
          onPointerDown={(e) => {
            const rect = e.currentTarget.getBoundingClientRect();
            const { lo, hi, top, rowH } = geomRef.current;
            const pitch = hi - Math.floor((e.clientY - rect.top - top) / rowH);
            if (pitch >= lo && pitch <= hi && player.startManualNote(-pitch, pitch)) {
              heldPointers.current.set(e.pointerId, pitch);
              e.currentTarget.setPointerCapture(e.pointerId);
            }
          }}
          onPointerUp={(e) => {
            const p = heldPointers.current.get(e.pointerId);
            if (p != null) {
              heldPointers.current.delete(e.pointerId);
              player.stopManualNote(-p);
            }
          }}
          onPointerCancel={(e) => {
            const p = heldPointers.current.get(e.pointerId);
            if (p != null) {
              heldPointers.current.delete(e.pointerId);
              player.stopManualNote(-p);
            }
          }}
        />
        <canvas
          ref={canvasRef}
          style={rollHeightStyle}
          onDoubleClick={(e) => {
            if (hitTestNote(e.clientX, e.clientY)) return;
            const p = pitchAt(e.clientY);
            if (p == null) return;
            const rawT = timeAt(e.clientX);
            const beats = dataRef.current.preview?.beats;
            const onset = snapRef.current && !e.altKey ? snapToBeatGrid(rawT, beats, 4) : Number(rawT.toFixed(3));
            handleAddNote(onset, p, defaultNoteDur(beats, onset), 84);
          }}
          onPointerDown={(e) => {
            const hit = hitTestNote(e.clientX, e.clientY);
            if (hit) {
              setSelectedIdx(hit.note.idx);
              e.currentTarget.setPointerCapture(e.pointerId);
              const mode: NoteDragState["mode"] =
                hit.edge === "right" ? "resize-right" : hit.edge === "left" ? "resize-left" : "move";
              noteDrag.current = {
                mode,
                note: hit.note,
                startX: e.clientX,
                startY: e.clientY,
                origOnset: hit.note.onset,
                origDur: hit.note.duration,
                origPitch: hit.note.pitch,
                curOnset: hit.note.onset,
                curDur: hit.note.duration,
                curPitch: hit.note.pitch,
                moved: false,
              };
              e.currentTarget.style.cursor = mode === "move" ? "grabbing" : "ew-resize";
              return;
            }
            if (dataRef.current.toolMode === "draw") {
              const p = pitchAt(e.clientY);
              if (p != null) {
                const rawT = timeAt(e.clientX);
                const beats = dataRef.current.preview?.beats;
                const onset = snapRef.current && !e.altKey ? snapToBeatGrid(rawT, beats, 4) : Number(rawT.toFixed(3));
                e.currentTarget.setPointerCapture(e.pointerId);
                drawDraft.current = {
                  onset,
                  duration: defaultNoteDur(beats, onset),
                  pitch: p,
                  startX: e.clientX,
                  moved: false,
                };
                previewTone(p, 84);
                return;
              }
            }
            setSelectedIdx(null);
            e.currentTarget.setPointerCapture(e.pointerId);
            bgDrag.current = { x: e.clientX, t: timeAt(e.clientX), moved: false };
          }}
          onPointerMove={(e) => {
            const draft = drawDraft.current;
            if (draft) {
              if (Math.abs(e.clientX - draft.startX) > 4) draft.moved = true;
              if (draft.moved) {
                const rawEnd = timeAt(e.clientX);
                const beats = dataRef.current.preview?.beats;
                const snappedEnd =
                  snapRef.current && !e.altKey ? snapToBeatGrid(rawEnd, beats, 4) : Number(rawEnd.toFixed(3));
                draft.duration = Math.max(0.06, Math.min(8.0, Number((snappedEnd - draft.onset).toFixed(3))));
              }
              return;
            }

            const nd = noteDrag.current;
            if (nd) {
              const rect = e.currentTarget.getBoundingClientRect();
              const dx = e.clientX - nd.startX;
              const dy = e.clientY - nd.startY;
              if (Math.abs(dx) > 3 || Math.abs(dy) > 3) nd.moved = true;
              if (!nd.moved) return;

              const dt = (dx / Math.max(1, rect.width)) * view.current.seconds;
              const beats = dataRef.current.preview?.beats;
              const useSnap = snapRef.current && !e.altKey;

              if (nd.mode === "move") {
                const rawOnset = Math.max(0, nd.origOnset + dt);
                nd.curOnset = useSnap ? snapToBeatGrid(rawOnset, beats, 4) : Number(rawOnset.toFixed(3));
                const dPitch = -Math.round(dy / Math.max(4, geomRef.current.rowH));
                const nextPitch = Math.max(MIN_PITCH, Math.min(MAX_PITCH, nd.origPitch + dPitch));
                if (nextPitch !== nd.curPitch) {
                  nd.curPitch = nextPitch;
                  previewTone(nextPitch, nd.note.velocity);
                }
              } else if (nd.mode === "resize-right") {
                const rawEnd = Math.max(nd.origOnset + 0.05, nd.origOnset + nd.origDur + dt);
                const snappedEnd = useSnap ? Math.max(nd.origOnset + 0.05, snapToBeatGrid(rawEnd, beats, 4)) : rawEnd;
                nd.curDur = Math.max(0.05, Math.min(8.0, Number((snappedEnd - nd.origOnset).toFixed(3))));
              } else {
                const fixedEnd = nd.origOnset + nd.origDur;
                const rawStart = Math.max(0, Math.min(fixedEnd - 0.05, nd.origOnset + dt));
                const snappedStart = useSnap
                  ? Math.max(0, Math.min(fixedEnd - 0.05, snapToBeatGrid(rawStart, beats, 4)))
                  : rawStart;
                nd.curOnset = Number(snappedStart.toFixed(3));
                nd.curDur = Math.max(0.05, Number((fixedEnd - nd.curOnset).toFixed(3)));
              }
              return;
            }

            const d = bgDrag.current;
            if (d) {
              if (Math.abs(e.clientX - d.x) > 5) d.moved = true;
              if (d.moved) {
                const tSec = timeAt(e.clientX);
                player.setLoop([Math.min(d.t, tSec), Math.max(d.t, tSec)]);
              }
              return;
            }

            const hit = hitTestNote(e.clientX, e.clientY);
            setHoveredIdx(hit?.note.idx ?? -1);
            if (!hit && dataRef.current.toolMode === "draw") {
              const p = pitchAt(e.clientY);
              if (p != null) {
                const rawT = timeAt(e.clientX);
                const beats = dataRef.current.preview?.beats;
                hoverGhost.current = {
                  onset: snapRef.current && !e.altKey ? snapToBeatGrid(rawT, beats, 4) : Number(rawT.toFixed(3)),
                  pitch: p,
                };
              } else {
                hoverGhost.current = null;
              }
              e.currentTarget.style.cursor = "crosshair";
            } else {
              hoverGhost.current = null;
              e.currentTarget.style.cursor = !hit ? "default" : hit.edge === "body" ? "grab" : "ew-resize";
            }
          }}
          onPointerUp={(e) => {
            const draft = drawDraft.current;
            drawDraft.current = null;
            if (draft) {
              handleAddNote(draft.onset, draft.pitch, draft.duration, 84);
              return;
            }
            const nd = noteDrag.current;
            noteDrag.current = null;
            if (nd) {
              e.currentTarget.style.cursor = "grab";
              if (nd.moved) {
                handlePatchNote(nd.note, { onset: nd.curOnset, duration: nd.curDur, pitch: nd.curPitch });
              }
              return;
            }
            const d = bgDrag.current;
            bgDrag.current = null;
            if (!d) return;
            if (!d.moved) {
              player.seek(timeAt(e.clientX));
            } else if (player.loop && player.loop[1] - player.loop[0] < 0.4) {
              player.setLoop(null);
            } else if (player.loop) {
              player.seek(player.loop[0]);
            }
          }}
          onPointerCancel={() => {
            drawDraft.current = null;
            noteDrag.current = null;
            bgDrag.current = null;
          }}
          onPointerLeave={() => {
            hoverGhost.current = null;
            if (!noteDrag.current) setHoveredIdx(-1);
          }}
        />
      </div>

      <div className="roll-zoom roll-zoom-bar pre-foot">
        <span className="pre-foot-hint muted small">
          {toolMode === "draw"
            ? "Nhấp để thêm nốt · Kéo ngang để chọn độ dài · Esc để thoát"
            : "Kéo nốt để sửa · Kéo mép đổi độ dài · Nhấp đúp để thêm nốt · Delete để xóa"}
        </span>
        <div className="pre-foot-controls">
          {hasRemovedNotes && (
            <button
              type="button"
              className={showRemoved ? "roll-fit on" : "roll-fit"}
              aria-pressed={showRemoved}
              onClick={() => setShowRemoved((v) => !v)}
              title="Hiện/ẩn các nốt đã bỏ (viền nét đứt)"
            >
              Nốt đã bỏ
            </button>
          )}
          <button
            type="button"
            className={snapEnabled ? "roll-fit on" : "roll-fit"}
            aria-pressed={snapEnabled}
            onClick={() => setSnapEnabled((v) => !v)}
            title="Tự bám lưới nhịp (giữ Alt để kéo tự do)"
          >
            Bám lưới
          </button>
          <button
            type="button"
            className="roll-fit"
            onClick={() => setZoom((z) => Math.max(2, Math.round(z * 0.72)))}
            title="Phóng to thời gian"
          >
            +
          </button>
          <span className="mono">{zoom}s</span>
          <button
            type="button"
            className="roll-fit"
            onClick={() => setZoom((z) => Math.min(40, Math.round(z * 1.35)))}
            title="Thu nhỏ thời gian"
          >
            −
          </button>
          <button
            type="button"
            className={pitchSpan === 88 ? "roll-fit on" : "roll-fit"}
            aria-pressed={pitchSpan === 88}
            onClick={() => {
              setPitchSpan((s) => (s === 88 ? 36 : 88));
              setPitchOffset(0);
            }}
            title="Chuyển giữa toàn bộ 88 phím và phóng to 36 phím dễ chỉnh"
          >
            {pitchSpan === 88 ? "88 phím" : "36 phím"}
          </button>
          <button
            type="button"
            className={fullHeight ? "roll-fit on" : "roll-fit"}
            aria-pressed={fullHeight}
            onClick={() => setFullHeight((v) => !v)}
            title="Mở rộng chiều cao Piano Roll"
          >
            {fullHeight ? "Thu gọn" : "Mở rộng"}
          </button>
        </div>
      </div>
    </div>
  );
}
