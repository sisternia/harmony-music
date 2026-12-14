import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import {
  api,
  type RetranscribeLineResult,
  type ReviewStatus,
  type SongscriptionItem,
  type SongscriptionSegment,
} from "../api";
import type { ConfirmDialogState, ReviewFilter, YtPanelTab } from "../components/songscription/types";
import {
  computeAvgConfidence,
  computeReviewStats,
  exportTranscriptFiles,
  getEffectiveReviewStatus,
  isAdlibOrVocalise,
  isLineFlaggedForReview,
  isOverlapSegment,
  streamLabel,
} from "../utils/lyricsUtils";
import { normalizeSongscriptionModelId } from "../utils/songscriptionModels";

interface UseSongscriptionEditorParams {
  activeItem: SongscriptionItem | null;
  reviewFilter: ReviewFilter;
  searchQuery: string;
  setFormError: (msg: string) => void;
  setMoreMenuOpen: (open: boolean) => void;
  setExportMenuOpen: (open: boolean) => void;
  setConfirmDialog: (dialog: ConfirmDialogState | null) => void;
  setSelectedSegId: (segId: number | null) => void;
  flashToast: (msg: string) => void;
  onSelectAndSeekLine: (seg: SongscriptionSegment, autoPlay: boolean) => void;
  onSetYtPanelTab: (tab: YtPanelTab) => void;
  onResetFilters: () => void;
}

export function useSongscriptionEditor({
  activeItem,
  reviewFilter,
  searchQuery,
  setFormError,
  setMoreMenuOpen,
  setExportMenuOpen,
  setConfirmDialog,
  setSelectedSegId,
  flashToast,
  onSelectAndSeekLine,
  onSetYtPanelTab,
  onResetFilters,
}: UseSongscriptionEditorParams) {
  const qc = useQueryClient();

  const [savingAll, setSavingAll] = useState(false);
  const [realigning, setRealigning] = useState(false);
  const [copied, setCopied] = useState(false);
  const [retranscribingTarget, setRetranscribingTarget] = useState<"all" | number | null>(null);
  const [aiRefineResults, setAiRefineResults] = useState<RetranscribeLineResult[]>([]);
  const [aiRefineOpen, setAiRefineOpen] = useState(false);

  // Versioned edit session (zero setState-in-effect)
  const transcriptVersion = `${activeItem?.id ?? ""}:${activeItem?.completed ?? ""}:${activeItem?.segment_count ?? 0}`;
  const [editSession, setEditSession] = useState<{
    version: string;
    segments: SongscriptionSegment[];
    undo: SongscriptionSegment[][];
    redo: SongscriptionSegment[][];
    dirty: boolean;
  } | null>(null);

  const currentSession = useMemo(() => {
    if (editSession && editSession.version === transcriptVersion) {
      return editSession;
    }
    const base = (activeItem?.transcript?.segments ?? []).map(s => ({ ...s }));
    return {
      version: transcriptVersion,
      segments: base,
      undo: [] as SongscriptionSegment[][],
      redo: [] as SongscriptionSegment[][],
      dirty: false,
    };
  }, [editSession, transcriptVersion, activeItem?.transcript?.segments]);

  const draftSegments = currentSession.segments;
  const undoStack = currentSession.undo;
  const redoStack = currentSession.redo;
  const dirty = currentSession.dirty;

  // Warn browser tab close when there are unsaved lyric edits
  useEffect(() => {
    if (!dirty) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [dirty]);

  const applyDraftChange = (next: SongscriptionSegment[]) => {
    setEditSession({
      version: transcriptVersion,
      segments: next.map((s, idx) => ({ ...s, id: idx + 1 })),
      undo: [...currentSession.undo.slice(-29), currentSession.segments],
      redo: [],
      dirty: true,
    });
  };

  const undo = () => {
    if (!currentSession.undo.length) return;
    const prev = currentSession.undo[currentSession.undo.length - 1];
    setEditSession({
      version: transcriptVersion,
      segments: prev,
      undo: currentSession.undo.slice(0, -1),
      redo: [...currentSession.redo, currentSession.segments],
      dirty: true,
    });
  };

  const redo = () => {
    if (!currentSession.redo.length) return;
    const next = currentSession.redo[currentSession.redo.length - 1];
    setEditSession({
      version: transcriptVersion,
      segments: next,
      undo: [...currentSession.undo, currentSession.segments],
      redo: currentSession.redo.slice(0, -1),
      dirty: true,
    });
  };

  const reviewStats = useMemo(() => computeReviewStats(draftSegments), [draftSegments]);
  const avgConfidence = useMemo(() => computeAvgConfidence(draftSegments), [draftSegments]);
  const hasAnyChords = useMemo(() => draftSegments.some(s => Boolean(s.chord)), [draftSegments]);
  const hasWordTimings = useMemo(
    () => draftSegments.some(s => Boolean(s.words && s.words.length > 0)),
    [draftSegments],
  );
  const hasUserCorrections = useMemo(
    () =>
      dirty ||
      draftSegments.some(s => s.review_status === "edited" || s.review_status === "verified"),
    [dirty, draftSegments],
  );

  const categoryCounts = useMemo(() => {
    let adlib = 0;
    let overlap = 0;
    const streams = new Set<string>();
    for (const seg of draftSegments) {
      streams.add(seg.stream_id || "stream_a");
      if (isAdlibOrVocalise(seg)) adlib++;
      if (isOverlapSegment(seg, draftSegments)) overlap++;
    }
    return { adlib, overlap, multiStream: streams.size > 1 };
  }, [draftSegments]);

  const filteredSegments = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return draftSegments.filter(seg => {
      const st = getEffectiveReviewStatus(seg);
      if (reviewFilter === "adlib" && !isAdlibOrVocalise(seg)) return false;
      if (reviewFilter === "overlap" && !isOverlapSegment(seg, draftSegments)) return false;
      if (reviewFilter === "needs_review" && !isLineFlaggedForReview(seg)) return false;
      if (reviewFilter === "edited" && st !== "edited") return false;
      if (!q) return true;
      return (
        seg.text.toLowerCase().includes(q) ||
        Boolean(seg.chord && seg.chord.toLowerCase().includes(q)) ||
        Boolean(seg.section && seg.section.toLowerCase().includes(q)) ||
        streamLabel(seg.stream_id).toLowerCase().includes(q)
      );
    });
  }, [draftSegments, reviewFilter, searchQuery]);

  const aiRefineImprovedCount = useMemo(
    () => aiRefineResults.filter(r => r.improved).length,
    [aiRefineResults],
  );

  const exporters = useMemo(
    () =>
      exportTranscriptFiles(
        activeItem?.title || "songscription",
        activeItem?.transcript?.language || activeItem?.language || "en",
        activeItem?.transcript?.language_name || activeItem?.language_name || "Auto",
        draftSegments,
      ),
    [
      activeItem?.title,
      activeItem?.transcript?.language,
      activeItem?.transcript?.language_name,
      activeItem?.language,
      activeItem?.language_name,
      draftSegments,
    ],
  );

  const saveAllDraftSegments = async (segmentsToSave = draftSegments, toastText = "Đã lưu thay đổi lời bài hát") => {
    if (!activeItem || savingAll) return;
    setSavingAll(true);
    setFormError("");
    try {
      const saved = await api.updateSongscription(activeItem.id, { segments: segmentsToSave });
      qc.setQueryData(["songscription", activeItem.id], saved);
      void qc.invalidateQueries({ queryKey: ["songscriptions"] });
      setEditSession(null);
      flashToast(toastText);
    } catch (reason) {
      setFormError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setSavingAll(false);
    }
  };

  const markLineReviewStatus = async (segId: number, status: ReviewStatus, advanceToNextFlagged = false) => {
    const next = draftSegments.map(s =>
      s.id === segId
        ? {
            ...s,
            review_status: status,
            low_confidence: status === "needs_review" || status === "skipped",
            words:
              status === "verified" || status === "edited"
                ? (s.words ?? []).map(w => ({ ...w, uncertain: false }))
                : s.words,
          }
        : s,
    );
    applyDraftChange(next);
    await saveAllDraftSegments(
      next,
      status === "verified"
        ? "Đã xác nhận câu hát"
        : status === "skipped"
          ? "Đã đánh dấu xem lại sau"
          : "Đã cập nhật trạng thái",
    );
    if (advanceToNextFlagged) {
      const remaining = next.filter(s => s.id !== segId && isLineFlaggedForReview(s));
      const afterCurrent = remaining.find(s => s.id > segId) ?? remaining[0];
      if (afterCurrent) {
        onSelectAndSeekLine(afterCurrent, true);
      } else {
        flashToast("Hoàn tất! Không còn câu nào cần kiểm tra.");
      }
    }
  };

  const executeRetry = async (sid: string) => {
    setMoreMenuOpen(false);
    setFormError("");
    try {
      const updated = await api.retrySongscription(sid);
      qc.setQueryData(["songscription", sid], updated);
      setEditSession(null);
      setSelectedSegId(null);
      await qc.invalidateQueries({ queryKey: ["songscriptions"] });
    } catch (reason) {
      setFormError(reason instanceof Error ? reason.message : String(reason));
    }
  };

  const handleRetry = async (sid: string, confirmOverwrite = false) => {
    if (confirmOverwrite && hasUserCorrections) {
      setConfirmDialog({
        title: "Chạy lại AI trích xuất?",
        message:
          "Bạn đã chỉnh sửa hoặc xác nhận lời bài hát này. Chạy lại AI trích xuất sẽ thay thế bản lời hiện tại.",
        confirmLabel: "Chạy lại AI",
        tone: "danger",
        onConfirm: () => executeRetry(sid),
      });
      return;
    }
    await executeRetry(sid);
  };

  const handleRetranscribeFlagged = async (segmentIds?: number[], languageOverride?: string) => {
    if (!activeItem || retranscribingTarget !== null) return;
    setFormError("");
    const targetKey: "all" | number = segmentIds && segmentIds.length === 1 ? segmentIds[0] : "all";
    setRetranscribingTarget(targetKey);
    try {
      if (dirty) {
        await api.updateSongscription(activeItem.id, { segments: draftSegments });
      }
      const res = await api.retranscribeSongscriptionFlagged(activeItem.id, {
        segment_ids: segmentIds && segmentIds.length > 0 ? segmentIds : undefined,
        language: languageOverride || undefined,
      });
      qc.setQueryData(["songscription", activeItem.id], res.item);
      setEditSession(null);
      await qc.invalidateQueries({ queryKey: ["songscriptions"] });
      setAiRefineResults(res.results);
      if (res.retranscribed_count === 0 || res.results.length === 0) {
        setAiRefineOpen(false);
        flashToast("Không còn câu nào cần kiểm tra để đọc lại.");
      } else {
        setExportMenuOpen(false);
        setMoreMenuOpen(false);
        setAiRefineOpen(true);
      }
    } catch (reason) {
      setFormError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setRetranscribingTarget(null);
    }
  };

  const jumpToRefinedLine = (segId: number, currentTab: YtPanelTab) => {
    const seg = draftSegments.find(s => s.id === segId);
    if (!seg) return;
    if (currentTab === "plain") onSetYtPanelTab("lyrics");
    onResetFilters();
    setAiRefineOpen(false);
    onSelectAndSeekLine(seg, false);
  };

  const undoAiRefineLine = async (res: RetranscribeLineResult) => {
    if (!activeItem) return;
    const next = draftSegments.map(s =>
      s.id === res.id
        ? {
            ...s,
            text: res.old_text,
            confidence: res.old_confidence,
            low_confidence: true,
            review_status: "needs_review" as ReviewStatus,
          }
        : s,
    );
    setEditSession({
      version: transcriptVersion,
      segments: next,
      undo: [...undoStack, draftSegments],
      redo: [],
      dirty: true,
    });
    setAiRefineResults(prev => {
      const remaining = prev.filter(r => r.id !== res.id);
      if (remaining.length === 0) setAiRefineOpen(false);
      return remaining;
    });
    try {
      const updated = await api.updateSongscription(activeItem.id, { segments: next });
      qc.setQueryData(["songscription", activeItem.id], updated);
      setEditSession(null);
      await qc.invalidateQueries({ queryKey: ["songscriptions"] });
      flashToast(`Đã hoàn tác câu #${res.id} về lời cũ`);
    } catch (reason) {
      setFormError(reason instanceof Error ? reason.message : String(reason));
    }
  };

  const executeRealignFromEditor = async () => {
    if (!activeItem || realigning) return;
    const textLines: string[] = [];
    for (const seg of draftSegments) {
      if (seg.section) textLines.push(`[${seg.section}]`);
      if (seg.text.trim()) textLines.push(seg.text.trim());
    }
    const textPayload = textLines.join("\n").trim();
    if (!textPayload) {
      setFormError("Không có dòng lời nào để căn chỉnh lại.");
      return;
    }
    setMoreMenuOpen(false);
    setRealigning(true);
    setFormError("");
    try {
      const updated = await api.alignSongscription(activeItem.id, {
        lyrics_text: textPayload,
        language: activeItem.language || "auto",
        model: normalizeSongscriptionModelId(activeItem.model),
        isolate_vocals: activeItem.isolate_vocals,
      });
      qc.setQueryData(["songscription", activeItem.id], updated);
      setEditSession(null);
      await qc.invalidateQueries({ queryKey: ["songscriptions"] });
    } catch (reason) {
      setFormError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setRealigning(false);
    }
  };

  const handleRealignFromEditor = async () => {
    if (!activeItem || realigning) return;
    if (dirty) {
      setConfirmDialog({
        title: "Đồng bộ lại dấu thời gian?",
        message: "Hệ thống sẽ giữ nguyên câu chữ hiện tại trong trình sửa và tính lại dấu thời gian theo giọng hát.",
        confirmLabel: "Đồng bộ lại",
        tone: "primary",
        onConfirm: executeRealignFromEditor,
      });
      return;
    }
    await executeRealignFromEditor();
  };

  const updateLineField = (id: number, patch: Partial<SongscriptionSegment>, markEdited = true) => {
    const next = draftSegments.map(s =>
      s.id === id
        ? {
            ...s,
            ...patch,
            review_status: markEdited ? ("edited" as ReviewStatus) : s.review_status,
            low_confidence: markEdited ? false : s.low_confidence,
          }
        : s,
    );
    applyDraftChange(next);
  };

  const insertLineAfter = (idx: number) => {
    const prev = draftSegments[idx];
    const nextSeg = draftSegments[idx + 1];
    const start = prev ? Number((prev.end + 0.1).toFixed(2)) : 0;
    const end = nextSeg
      ? Number(Math.max(start + 1.2, nextSeg.start - 0.1).toFixed(2))
      : Number((start + 2.5).toFixed(2));
    const inserted: SongscriptionSegment = {
      id: 0,
      start,
      end,
      text: "",
      lang: prev?.lang || activeItem?.language || "en",
      section: null,
      review_status: "edited",
      low_confidence: false,
      words: [],
    };
    const next = [...draftSegments.slice(0, idx + 1), inserted, ...draftSegments.slice(idx + 1)];
    applyDraftChange(next);
    setSelectedSegId(idx + 2);
  };

  const deleteLineAt = (idx: number) => {
    if (draftSegments.length <= 1) return;
    setConfirmDialog({
      title: "Xóa câu hát",
      message: "Bạn có chắc chắn muốn xóa dòng lời bài hát này?",
      confirmLabel: "Xóa dòng",
      tone: "danger",
      onConfirm: () => {
        const next = draftSegments.filter((_, i) => i !== idx);
        applyDraftChange(next);
        setSelectedSegId(null);
      },
    });
  };

  const splitLineAt = (idx: number) => {
    const seg = draftSegments[idx];
    if (!seg) return;
    const raw = seg.text.trim();
    if (raw.length < 2) return;
    const midChar = Math.floor(raw.length / 2);
    const spaceIdx = raw.indexOf(" ", Math.max(1, midChar - 8));
    const splitPos = spaceIdx > 0 && spaceIdx < raw.length - 1 ? spaceIdx : midChar;
    const firstText = raw.slice(0, splitPos).trim();
    const secondText = raw.slice(splitPos).trim();
    if (!firstText || !secondText) return;
    const midTime = Number(((seg.start + seg.end) / 2).toFixed(2));
    const firstSeg: SongscriptionSegment = {
      ...seg,
      end: Math.max(Number((seg.start + 0.1).toFixed(2)), midTime),
      text: firstText,
      review_status: "edited",
      low_confidence: false,
      words: [],
    };
    const secondSeg: SongscriptionSegment = {
      ...seg,
      start: midTime,
      text: secondText,
      section: null,
      review_status: "edited",
      low_confidence: false,
      words: [],
    };
    const next = [...draftSegments.slice(0, idx), firstSeg, secondSeg, ...draftSegments.slice(idx + 1)];
    applyDraftChange(next);
  };

  const mergeWithNext = (idx: number) => {
    if (idx < 0 || idx >= draftSegments.length - 1) return;
    const cur = draftSegments[idx];
    const nxt = draftSegments[idx + 1];
    const merged: SongscriptionSegment = {
      ...cur,
      end: Math.max(cur.end, nxt.end),
      text: `${cur.text.trim()} ${nxt.text.trim()}`.trim(),
      review_status: "edited",
      low_confidence: false,
      words: [...(cur.words ?? []), ...(nxt.words ?? [])],
    };
    const next = [...draftSegments.slice(0, idx), merged, ...draftSegments.slice(idx + 2)];
    applyDraftChange(next);
  };

  const copyScript = async () => {
    const text = draftSegments.map(s => (s.section ? `[${s.section}]\n${s.text}` : s.text)).join("\n");
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setMoreMenuOpen(false);
      flashToast("Đã sao chép toàn bộ lời bài hát");
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard blocked
    }
  };

  const clearEditorSession = () => {
    setEditSession(null);
    setAiRefineResults([]);
    setAiRefineOpen(false);
  };

  return {
    draftSegments,
    undoStack,
    redoStack,
    dirty,
    savingAll,
    realigning,
    copied,
    retranscribingTarget,
    aiRefineResults,
    setAiRefineResults,
    aiRefineImprovedCount,
    aiRefineOpen,
    setAiRefineOpen,
    reviewStats,
    avgConfidence,
    hasAnyChords,
    hasWordTimings,
    categoryCounts,
    filteredSegments,
    exporters,
    undo,
    redo,
    saveAllDraftSegments,
    markLineReviewStatus,
    handleRetry,
    handleRetranscribeFlagged,
    jumpToRefinedLine,
    undoAiRefineLine,
    handleRealignFromEditor,
    updateLineField,
    insertLineAfter,
    deleteLineAt,
    splitLineAt,
    mergeWithNext,
    copyScript,
    clearEditorSession,
  };
}

