import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, type ProjectSummary, type SongscriptionItem, type SongscriptionSegment } from "../api";
import { SongscriptionCreateModal } from "../components/SongscriptionCreateModal";
import { SongscriptionLibraryView } from "../components/SongscriptionLibraryView";
import type { YouTubeStagePlayerHandle } from "../components/YouTubeStagePlayer";
import {
  SongscriptionAudioStage,
  SongscriptionStudioToolbar,
} from "../components/songscription/SongscriptionAudioStage";
import { SongscriptionLyricsPanel } from "../components/songscription/SongscriptionLyricsPanel";
import {
  SongscriptionBackgroundMiniPlayer,
  SongscriptionConfirmModal,
} from "../components/songscription/SongscriptionOverlays";
import { SongscriptionReviewHeader } from "../components/songscription/SongscriptionReviewHeader";
import { SongscriptionStatusViews } from "../components/songscription/SongscriptionStatusViews";
import {
  parseSongscriptionRoute,
  type ConfirmDialogState,
  type ReviewFilter,
  type YtPanelTab,
} from "../components/songscription/types";
import { useSongscriptionEditor } from "../hooks/useSongscriptionEditor";
import { useSongscriptionPlayback } from "../hooks/useSongscriptionPlayback";
import "../styles/songscription-youtube.css";
import { isLineFlaggedForReview, type ExportPolicy } from "../utils/lyricsUtils";
import { getSongscriptionModels } from "../utils/songscriptionModels";

const EMPTY_ITEMS: SongscriptionItem[] = [];

export function Songscription({
  path,
  navigate,
  projects,
  youtubeSupported,
  commercialSafe = false,
  isActiveView = true,
}: {
  path: string;
  navigate: (to: string) => void;
  projects: ProjectSummary[];
  youtubeSupported: boolean;
  commercialSafe?: boolean;
  isActiveView?: boolean;
}) {
  const qc = useQueryClient();
  const route = useMemo(() => parseSongscriptionRoute(path), [path]);
  const [retainedSessionId, setRetainedSessionId] = useState<string | null>(() =>
    route.mode === "detail" ? route.sessionId : null,
  );
  const activeId = route.mode === "detail" ? route.sessionId : retainedSessionId;
  const isDetailVisible = isActiveView && route.mode === "detail" && Boolean(route.sessionId);
  const isLibraryVisible = isActiveView && route.mode !== "detail";

  const listQuery = useQuery({
    queryKey: ["songscriptions"],
    queryFn: api.songscriptions,
    refetchInterval: q =>
      q.state.data?.items.some(item => item.state === "queued" || item.state === "running") ? 1200 : false,
  });

  const items = listQuery.data?.items ?? EMPTY_ITEMS;
  const models = getSongscriptionModels(listQuery.data?.models);
  const vocalAvailable = listQuery.data?.vocal_isolation_available ?? true;

  const detailQuery = useQuery({
    queryKey: ["songscription", activeId],
    queryFn: () => api.songscription(activeId!),
    enabled: Boolean(activeId),
    retry: false,
    refetchInterval: q => {
      const st = q.state.data?.state;
      return st === "queued" || st === "running" ? 1000 : false;
    },
  });

  const activeItem: SongscriptionItem | null = activeId
    ? (detailQuery.data ?? items.find(i => i.id === activeId) ?? null)
    : null;
  const isRunning = activeItem?.state === "queued" || activeItem?.state === "running";
  const isDone = activeItem?.state === "done";

  // Workspace chrome & filter states
  const [createModalOpen, setCreateModalOpen] = useState(false);
  const isCreateOpen = createModalOpen || route.mode === "new";
  const [exportMenuOpen, setExportMenuOpen] = useState(false);
  const [moreMenuOpen, setMoreMenuOpen] = useState(false);
  const [formError, setFormError] = useState("");
  const [reviewFilter, setReviewFilter] = useState<ReviewFilter>("all");
  const [exportPolicy, setExportPolicy] = useState<ExportPolicy>("with_adlib");
  const [ytPanelTab, setYtPanelTab] = useState<YtPanelTab>("lyrics");
  const [ytLinkEditorOpen, setYtLinkEditorOpen] = useState(false);
  const [ytLinkDraft, setYtLinkDraft] = useState("");
  const [savingYtLink, setSavingYtLink] = useState(false);
  const [confirmDialog, setConfirmDialog] = useState<ConfirmDialogState | null>(null);
  const [confirmBusy, setConfirmBusy] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [showChords, setShowChords] = useState(true);
  const [showWordHighlight, setShowWordHighlight] = useState(true);
  const [autoFollow, setAutoFollow] = useState(true);
  const [toastMsg, setToastMsg] = useState<string | null>(null);

  const [selectedSegId, setSelectedSegId] = useState<number | null>(null);
  const [ytEditingSegId, setYtEditingSegId] = useState<number | null>(null);
  const [loopSelectedLine, setLoopSelectedLine] = useState(false);

  // Refs kept directly in the screen so hooks return pure state/callbacks (React 19 react-hooks/refs clean)
  const audioRef = useRef<HTMLAudioElement>(null);
  const ytPlayerRef = useRef<YouTubeStagePlayerHandle | null>(null);
  const listScrollRef = useRef<HTMLDivElement>(null);
  const exportMenuRef = useRef<HTMLDivElement>(null);
  const moreMenuRef = useRef<HTMLDivElement>(null);
  const aiRefineMenuRef = useRef<HTMLDivElement>(null);
  const selectSeekRef = useRef<(seg: SongscriptionSegment, autoPlay: boolean) => void>(() => {});

  const flashToast = (msg: string) => {
    setToastMsg(msg);
    setTimeout(() => {
      setToastMsg(cur => (cur === msg ? null : cur));
    }, 3200);
  };

  const editor = useSongscriptionEditor({
    activeItem,
    reviewFilter,
    searchQuery,
    setFormError,
    setMoreMenuOpen,
    setExportMenuOpen,
    setConfirmDialog,
    setSelectedSegId,
    flashToast,
    onSelectAndSeekLine: (seg, autoPlay) => selectSeekRef.current(seg, autoPlay),
    onSetYtPanelTab: setYtPanelTab,
    onResetFilters: () => {
      setReviewFilter("all");
      setSearchQuery("");
    },
  });

  const selectedSegment = useMemo(
    () => editor.draftSegments.find(s => s.id === selectedSegId) ?? null,
    [editor.draftSegments, selectedSegId],
  );

  const playback = useSongscriptionPlayback({
    activeId,
    activeItem,
    isDone,
    isDetailVisible,
    draftSegments: editor.draftSegments,
    selectedSegment,
    loopSelectedLine,
    autoFollow,
    ytPanelTab,
    audioRef,
    ytPlayerRef,
    listScrollRef,
    onRetainSession: setRetainedSessionId,
  });

  const selectAndSeekLine = (seg: SongscriptionSegment, autoPlay = false) => {
    setSelectedSegId(seg.id);
    playback.seekAudio(seg.start, autoPlay);
    playback.scrollRowIntoView(seg.id);
  };

  useEffect(() => {
    selectSeekRef.current = selectAndSeekLine;
  });

  const closeAllMenus = () => {
    setExportMenuOpen(false);
    setMoreMenuOpen(false);
    editor.setAiRefineOpen(false);
  };

  const proceedOpenSession = (sid: string) => {
    setCreateModalOpen(false);
    setRetainedSessionId(sid);
    if (sid !== activeId) {
      playback.stopAndResetForSessionChange();
      setSelectedSegId(null);
      editor.setAiRefineResults([]);
      editor.setAiRefineOpen(false);
      setLoopSelectedLine(false);
    }
    navigate(`/songscription/${encodeURIComponent(sid)}`);
  };

  const openSession = (sid: string) => {
    if (editor.dirty && activeId && sid !== activeId) {
      setConfirmDialog({
        title: "Chưa lưu chỉnh sửa",
        message: "Bạn có thay đổi lời bài hát chưa lưu. Rời khỏi phiên này mà không lưu?",
        confirmLabel: "Rời khỏi",
        tone: "danger",
        onConfirm: () => proceedOpenSession(sid),
      });
      return;
    }
    proceedOpenSession(sid);
  };

  const proceedBackToLibrary = () => {
    setSelectedSegId(null);
    setLoopSelectedLine(false);
    setCreateModalOpen(false);
    if (activeId) {
      setRetainedSessionId(activeId);
    }
    navigate("/songscription");
  };

  const backToLibrary = () => {
    if (editor.dirty && activeId) {
      setConfirmDialog({
        title: "Chưa lưu chỉnh sửa",
        message: "Bạn có thay đổi lời bài hát chưa lưu. Quay lại thư viện Songscription mà không lưu?",
        confirmLabel: "Quay lại",
        tone: "danger",
        onConfirm: proceedBackToLibrary,
      });
      return;
    }
    proceedBackToLibrary();
  };

  const closeCreateModal = () => {
    setCreateModalOpen(false);
    if (route.mode === "new") {
      navigate("/songscription");
    }
  };

  // Close dropdown menus & AI refine popover on outside click or Escape
  useEffect(() => {
    if (!exportMenuOpen && !moreMenuOpen && !editor.aiRefineOpen) return;
    const onPointerDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (exportMenuOpen && exportMenuRef.current && !exportMenuRef.current.contains(target)) {
        setExportMenuOpen(false);
      }
      if (moreMenuOpen && moreMenuRef.current && !moreMenuRef.current.contains(target)) {
        setMoreMenuOpen(false);
      }
      if (editor.aiRefineOpen && aiRefineMenuRef.current && !aiRefineMenuRef.current.contains(target)) {
        editor.setAiRefineOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setExportMenuOpen(false);
        setMoreMenuOpen(false);
        editor.setAiRefineOpen(false);
      }
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [exportMenuOpen, moreMenuOpen, editor]);

  const navigateRelativeLine = (delta: -1 | 1, onlyFlagged = false) => {
    const pool = onlyFlagged
      ? editor.draftSegments.filter(isLineFlaggedForReview)
      : editor.filteredSegments.length
        ? editor.filteredSegments
        : editor.draftSegments;
    if (!pool.length) {
      if (onlyFlagged) flashToast("Tất cả các câu hát đều đã được kiểm tra!");
      return;
    }
    const curIdx = pool.findIndex(s => s.id === selectedSegId);
    const target =
      curIdx === -1
        ? delta > 0
          ? pool[0]
          : pool[pool.length - 1]
        : pool[(curIdx + delta + pool.length) % pool.length];
    selectAndSeekLine(target, true);
  };

  // Keyboard shortcuts for efficient review workflow
  useEffect(() => {
    if (!isDetailVisible || !isDone || ytPanelTab === "plain") return;
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const isTyping =
        target && (["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName) || target.isContentEditable);

      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        if (editor.dirty) void editor.saveAllDraftSegments();
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z" && !isTyping) {
        e.preventDefault();
        if (e.shiftKey) editor.redo();
        else editor.undo();
        return;
      }
      if (isTyping) return;

      if (e.code === "Space") {
        if (target?.closest('button, a, [role="button"]')) return;
        e.preventDefault();
        playback.toggleActivePlayback();
      } else if (e.key === "r" || e.key === "R") {
        e.preventDefault();
        if (selectedSegment) playback.seekAudio(selectedSegment.start, true);
      } else if (e.key === "l" || e.key === "L") {
        e.preventDefault();
        if (selectedSegment) setLoopSelectedLine(v => !v);
      } else if (e.key === "n" || e.key === "N") {
        e.preventDefault();
        navigateRelativeLine(1, true);
      } else if (e.key === "j" || e.key === "ArrowDown") {
        e.preventDefault();
        navigateRelativeLine(1, false);
      } else if (e.key === "k" || e.key === "ArrowUp") {
        e.preventDefault();
        navigateRelativeLine(-1, false);
      } else if ((e.key === "v" || e.key === "V") && selectedSegment) {
        e.preventDefault();
        void editor.markLineReviewStatus(selectedSegment.id, "verified", true);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isDetailVisible, isDone, ytPanelTab, editor.dirty, selectedSegment, editor.draftSegments, editor.filteredSegments, loopSelectedLine, playback.useYouTubeAudio]);

  const handleCreated = async (created: SongscriptionItem) => {
    setCreateModalOpen(false);
    setSelectedSegId(null);
    editor.clearEditorSession();
    setRetainedSessionId(created.id);
    qc.setQueryData(["songscription", created.id], created);
    await qc.invalidateQueries({ queryKey: ["songscriptions"] });
    navigate(`/songscription/${encodeURIComponent(created.id)}`);
    flashToast(`Đã tạo phiên "${created.title}"`);
  };

  const handleRenameSession = async (item: SongscriptionItem, newTitle: string) => {
    const updated = await api.updateSongscription(item.id, { title: newTitle });
    qc.setQueryData(["songscription", item.id], updated);
    await qc.invalidateQueries({ queryKey: ["songscriptions"] });
    flashToast("Đã đổi tên phiên Songscription");
  };

  const executeDelete = async (item: SongscriptionItem) => {
    try {
      await api.deleteSongscription(item.id);
      setSelectedSegId(null);
      if (activeId === item.id) {
        playback.stopPlayback();
        setRetainedSessionId(null);
      }
      await qc.invalidateQueries({ queryKey: ["songscriptions"] });
      flashToast(`Đã xóa "${item.title}"`);
      if (route.mode === "detail" && route.sessionId === item.id) {
        navigate("/songscription");
      }
    } catch (reason) {
      setFormError(reason instanceof Error ? reason.message : String(reason));
    }
  };

  const handleDelete = async (item: SongscriptionItem) => {
    setConfirmDialog({
      title: "Xóa Songscription",
      message: `Bạn có chắc chắn muốn xóa "${item.title}"? Hành động này không thể hoàn tác.`,
      confirmLabel: "Xóa vĩnh viễn",
      tone: "danger",
      onConfirm: () => executeDelete(item),
    });
  };

  const handleSaveYoutubeLink = async () => {
    if (!activeItem || savingYtLink) return;
    setSavingYtLink(true);
    setFormError("");
    try {
      const updated = await api.updateSongscription(activeItem.id, { youtube_url: ytLinkDraft.trim() });
      qc.setQueryData(["songscription", activeItem.id], updated);
      await qc.invalidateQueries({ queryKey: ["songscriptions"] });
      setYtLinkEditorOpen(false);
      setToastMsg(ytLinkDraft.trim() ? "Đã gắn video YouTube cho phiên này" : "Đã gỡ liên kết YouTube");
    } catch (reason) {
      setFormError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setSavingYtLink(false);
    }
  };

  const handleCancelRunningJob = async (jobId: string, sessionId: string) => {
    await api.cancelJob(jobId);
    void qc.invalidateQueries({ queryKey: ["songscriptions"] });
    void qc.invalidateQueries({ queryKey: ["songscription", sessionId] });
  };

  const showStatusView =
    (detailQuery.isPending && !activeItem) ||
    !activeItem ||
    isRunning ||
    activeItem.state === "error" ||
    activeItem.state === "cancelled";

  return (
    <>
      {isActiveView && toastMsg && (
        <div className="ss-toast" role="status" aria-live="polite">
          {toastMsg}
        </div>
      )}

      {isLibraryVisible && (
        <SongscriptionLibraryView
          items={items}
          projects={projects}
          isLoading={listQuery.isPending}
          isError={listQuery.isError}
          errorMessage={listQuery.error instanceof Error ? listQuery.error.message : undefined}
          onRetryFetch={() => void listQuery.refetch()}
          onCreateNew={() => {
            setCreateModalOpen(true);
            navigate("/songscription/new");
          }}
          onOpenSession={openSession}
          onRenameSession={handleRenameSession}
          onRetrySession={item => editor.handleRetry(item.id, false)}
          onDeleteSession={handleDelete}
        />
      )}

      {isActiveView && (
        <>
          <SongscriptionCreateModal
            open={isCreateOpen}
            projects={projects}
            models={models}
            vocalAvailable={vocalAvailable}
            youtubeSupported={youtubeSupported && listQuery.data?.youtube_import_allowed !== false}
            commercialSafe={commercialSafe || Boolean(listQuery.data?.commercial_safe_mode)}
            quota={listQuery.data?.quota}
            onOpenBilling={() => {
              closeCreateModal();
              navigate("/profile?tab=billing");
            }}
            onClose={closeCreateModal}
            onCreated={created => void handleCreated(created)}
          />
          <SongscriptionConfirmModal
            dialog={confirmDialog}
            busy={confirmBusy}
            onClose={() => setConfirmDialog(null)}
            onConfirm={async () => {
              if (!confirmDialog) return;
              setConfirmBusy(true);
              try {
                await confirmDialog.onConfirm();
                setConfirmDialog(null);
              } finally {
                setConfirmBusy(false);
              }
            }}
          />
        </>
      )}

      <SongscriptionBackgroundMiniPlayer
        visible={!isDetailVisible && playback.playing && Boolean(activeItem)}
        activeItem={activeItem}
        channelLabel={playback.bgChannelLabel}
        position={playback.position}
        onOpen={sid => navigate(`/songscription/${encodeURIComponent(sid)}`)}
        onPause={playback.pauseBackgroundPlayback}
      />

      {activeId && (
        <div
          key="ss-detail-host"
          className={isDetailVisible ? "songscription-studio ss-workspace" : "ss-bg-dock"}
          aria-hidden={!isDetailVisible || undefined}
        >
          <header className="ss-topbar">
            <div className="ss-topbar-left">
              <button
                type="button"
                className="ss-back-btn"
                onClick={backToLibrary}
                aria-label="Quay lại thư viện Songscription"
              >
                ← Quay lại Songscription
              </button>
              <div className="ss-topbar-title">
                <span className="studio-eyebrow">HARMONY AURALIS · LYRICS WORKSPACE</span>
                <h1>
                  Songscription — <em>Trích xuất &amp; rà soát lời bài hát</em>
                </h1>
              </div>
            </div>

            <div className="ss-topbar-right">
              <button
                type="button"
                className="ss-secondary-btn"
                aria-haspopup="dialog"
                onClick={() => setCreateModalOpen(true)}
              >
                ＋ Tạo Songscription
              </button>
            </div>
          </header>

          {formError && (
            <div className="upload-error ss-workspace-error" role="alert">
              {formError}
            </div>
          )}

          <div className="ss-shell">
            <section className="songscription-stage ss-main-stage" aria-live="polite">
              {showStatusView ? (
                <SongscriptionStatusViews
                  isLoading={detailQuery.isPending}
                  errorMessage={detailQuery.error instanceof Error ? detailQuery.error.message : undefined}
                  activeItem={activeItem}
                  onBackToLibrary={backToLibrary}
                  onCancelJob={handleCancelRunningJob}
                  onRetry={sid => void editor.handleRetry(sid, false)}
                />
              ) : (
                <div className="songscription-viewer ss-review-workspace">
                  <SongscriptionReviewHeader
                    activeItem={activeItem}
                    audioDuration={playback.audioDuration}
                    avgConfidence={editor.avgConfidence}
                    multiStream={editor.categoryCounts.multiStream}
                    dirty={editor.dirty}
                    savingAll={editor.savingAll}
                    reviewStats={editor.reviewStats}
                    retranscribingTarget={editor.retranscribingTarget}
                    aiRefineResults={editor.aiRefineResults}
                    aiRefineImprovedCount={editor.aiRefineImprovedCount}
                    aiRefineOpen={editor.aiRefineOpen}
                    aiRefineMenuRef={aiRefineMenuRef}
                    exportMenuOpen={exportMenuOpen}
                    exportMenuRef={exportMenuRef}
                    exportPolicy={exportPolicy}
                    exporters={editor.exporters}
                    moreMenuOpen={moreMenuOpen}
                    moreMenuRef={moreMenuRef}
                    copied={editor.copied}
                    realigning={editor.realigning}
                    youtubeVideoId={playback.youtubeVideoId}
                    draftSegments={editor.draftSegments}
                    formError={formError}
                    ytLinkEditorOpen={ytLinkEditorOpen}
                    ytLinkDraft={ytLinkDraft}
                    savingYtLink={savingYtLink}
                    onSaveAll={() => void editor.saveAllDraftSegments()}
                    onNextFlagged={() => {
                      if (ytPanelTab === "plain") setYtPanelTab("review");
                      navigateRelativeLine(1, true);
                    }}
                    onRetranscribeAllFlagged={() => void editor.handleRetranscribeFlagged()}
                    onToggleAiRefineOpen={() => {
                      editor.setAiRefineOpen(v => !v);
                      setExportMenuOpen(false);
                      setMoreMenuOpen(false);
                    }}
                    onDismissAiRefine={() => {
                      editor.setAiRefineResults([]);
                      editor.setAiRefineOpen(false);
                    }}
                    onCloseAiRefine={() => editor.setAiRefineOpen(false)}
                    onJumpToRefinedLine={segId => editor.jumpToRefinedLine(segId, ytPanelTab)}
                    onUndoAiRefineLine={r => void editor.undoAiRefineLine(r)}
                    onToggleExportMenu={() => {
                      setExportMenuOpen(v => !v);
                      setMoreMenuOpen(false);
                      editor.setAiRefineOpen(false);
                    }}
                    onCloseExportMenu={() => setExportMenuOpen(false)}
                    onChangeExportPolicy={setExportPolicy}
                    onToggleMoreMenu={() => {
                      setMoreMenuOpen(v => !v);
                      setExportMenuOpen(false);
                      editor.setAiRefineOpen(false);
                    }}
                    onCopyScript={() => void editor.copyScript()}
                    onRealignFromEditor={() => void editor.handleRealignFromEditor()}
                    onToggleYoutubeEditor={() => {
                      setMoreMenuOpen(false);
                      setYtLinkDraft(activeItem.youtube_url || "");
                      setYtLinkEditorOpen(v => !v);
                    }}
                    onRetryOverwrite={() => void editor.handleRetry(activeItem.id, true)}
                    onDismissError={() => setFormError("")}
                    onChangeYtLinkDraft={setYtLinkDraft}
                    onSaveYoutubeLink={() => void handleSaveYoutubeLink()}
                    onCloseYoutubeEditor={() => setYtLinkEditorOpen(false)}
                  />

                  <audio
                    key={`${activeItem.id}:${playback.audioSourceMode}`}
                    ref={audioRef}
                    src={playback.activeAudioSrc}
                    preload="metadata"
                    onPlay={() => {
                      if (!playback.useYouTubeAudio) {
                        playback.setPlaying(true);
                        if (activeId) setRetainedSessionId(activeId);
                      }
                    }}
                    onPause={e => {
                      if (!playback.useYouTubeAudio) {
                        playback.setPlaying(false);
                        playback.handleAudioTimeUpdate(e.currentTarget);
                      }
                    }}
                    onEnded={e => {
                      if (!playback.useYouTubeAudio) {
                        playback.setPlaying(false);
                        playback.handleAudioTimeUpdate(e.currentTarget);
                      }
                    }}
                    onTimeUpdate={e => {
                      if (!playback.useYouTubeAudio) playback.handleAudioTimeUpdate(e.currentTarget);
                    }}
                    onSeeking={e => {
                      if (!playback.useYouTubeAudio) playback.handleAudioTimeUpdate(e.currentTarget);
                    }}
                    onSeeked={e => {
                      if (!playback.useYouTubeAudio) playback.handleAudioTimeUpdate(e.currentTarget);
                    }}
                    onLoadedMetadata={e => {
                      const loaded = e.currentTarget.duration;
                      playback.setAudioDuration(Number.isFinite(loaded) && loaded > 0 ? loaded : activeItem.duration || 0);
                      if (!playback.useYouTubeAudio) playback.handleAudioTimeUpdate(e.currentTarget);
                    }}
                    onVolumeChange={e => {
                      const audio = e.currentTarget;
                      playback.setVolume(audio.volume);
                      playback.setMuted(audio.muted);
                    }}
                  />

                  <SongscriptionStudioToolbar
                    audioSourceMode={playback.audioSourceMode}
                    youtubeVideoId={playback.youtubeVideoId}
                    hasVocalStemAudio={playback.hasVocalStemAudio}
                    hasInstrumentalAudio={playback.hasInstrumentalAudio}
                    isolatedStreams={playback.isolatedStreams}
                    stemLoading={playback.stemLoading}
                    volume={playback.volume}
                    muted={playback.muted}
                    autoFollow={autoFollow}
                    hasAnyChords={editor.hasAnyChords}
                    showChords={showChords}
                    hasWordTimings={editor.hasWordTimings}
                    showWordHighlight={showWordHighlight}
                    loopSelectedLine={loopSelectedLine}
                    onSwitchAudioSource={playback.switchAudioSource}
                    onChangeVolume={playback.changeVolume}
                    onCloseMenus={closeAllMenus}
                    onToggleAutoFollow={() => setAutoFollow(v => !v)}
                    onToggleShowChords={() => setShowChords(v => !v)}
                    onToggleShowWordHighlight={() => setShowWordHighlight(v => !v)}
                    onToggleLoopSelectedLine={() => {
                      const next = !loopSelectedLine;
                      setLoopSelectedLine(next);
                      if (next) {
                        const target =
                          selectedSegment ??
                          editor.draftSegments.find(s => s.id === playback.playingSegmentId) ??
                          editor.draftSegments[0] ??
                          null;
                        if (target) {
                          setSelectedSegId(target.id);
                          playback.seekAudio(target.start, true);
                        }
                      }
                    }}
                  />

                  <div className="ss-yt-layout">
                    <SongscriptionAudioStage
                      activeItem={activeItem}
                      youtubeVideoId={playback.youtubeVideoId}
                      ytPlayerRef={ytPlayerRef}
                      audioSourceMode={playback.audioSourceMode}
                      bgChannelLabel={playback.bgChannelLabel}
                      isDetailVisible={isDetailVisible}
                      playing={playback.playing}
                      currentTime={playback.currentTime}
                      position={playback.position}
                      duration={playback.duration}
                      progressPercent={playback.progressPercent}
                      volume={playback.volume}
                      muted={playback.muted}
                      playbackRate={playback.playbackRate}
                      showChords={showChords}
                      showWordHighlight={showWordHighlight}
                      activePlayingSegments={playback.activePlayingSegments}
                      karaokeWordsBySegId={playback.karaokeWordsBySegId}
                      highlightTime={playback.highlightTime}
                      onYouTubeTimeUpdate={playback.handleYouTubeTimeUpdate}
                      onYouTubePlayingChange={playback.handleYouTubePlayingChange}
                      onYouTubeDurationChange={d => {
                        if (d > 0) playback.setAudioDuration(d);
                      }}
                      onYouTubeRateChange={playback.handleYouTubeRateChange}
                      onYouTubeManualSeek={playback.handleYouTubeManualSeek}
                      onYouTubeVolumeChange={playback.handleYouTubeVolumeChange}
                      onOpenYoutubeEditor={() => {
                        setYtLinkDraft(activeItem.youtube_url || "");
                        setYtLinkEditorOpen(v => !v);
                      }}
                      onToggleLocalAudioPlay={playback.toggleLocalAudioPlay}
                      onSeekAudio={sec => playback.seekAudio(sec)}
                      onChangeVolume={playback.changeVolume}
                      onCloseMenus={closeAllMenus}
                      onCyclePlaybackSpeed={playback.cyclePlaybackSpeed}
                    />

                    <SongscriptionLyricsPanel
                      ytPanelTab={ytPanelTab}
                      reviewFilter={reviewFilter}
                      searchQuery={searchQuery}
                      draftSegments={editor.draftSegments}
                      filteredSegments={editor.filteredSegments}
                      reviewStats={editor.reviewStats}
                      categoryCounts={editor.categoryCounts}
                      undoCount={editor.undoStack.length}
                      redoCount={editor.redoStack.length}
                      listScrollRef={listScrollRef}
                      playing={playback.playing}
                      autoFollow={autoFollow}
                      showChords={showChords}
                      showWordHighlight={showWordHighlight}
                      highlightTime={playback.highlightTime}
                      playingSegmentIds={playback.playingSegmentIds}
                      ytEditingSegId={ytEditingSegId}
                      segIndexById={playback.segIndexById}
                      karaokeWordsBySegId={playback.karaokeWordsBySegId}
                      savingAll={editor.savingAll}
                      dirty={editor.dirty}
                      retranscribingTarget={editor.retranscribingTarget}
                      onSelectTab={tab => {
                        setYtPanelTab(tab);
                        if (tab === "lyrics") setReviewFilter("all");
                      }}
                      onChangeReviewFilter={setReviewFilter}
                      onChangeSearchQuery={setSearchQuery}
                      onUndo={editor.undo}
                      onRedo={editor.redo}
                      onDisableAutoFollow={() => setAutoFollow(false)}
                      onInsertFirstLine={() => editor.insertLineAfter(-1)}
                      onResetFilters={() => {
                        setReviewFilter("all");
                        setSearchQuery("");
                      }}
                      onSelectAndSeekLine={selectAndSeekLine}
                      onToggleEditLine={(segId, isCurrentlyEditing) => {
                        if (isCurrentlyEditing) {
                          setYtEditingSegId(null);
                        } else {
                          setYtEditingSegId(segId);
                          setSelectedSegId(segId);
                        }
                      }}
                      onUpdateLineText={(segId, text) => editor.updateLineField(segId, { text })}
                      onMarkLineReviewStatus={(segId, status, adv) => void editor.markLineReviewStatus(segId, status, adv)}
                      onRetranscribeLine={(segId, lang) => void editor.handleRetranscribeFlagged([segId], lang)}
                      onSaveAll={() => void editor.saveAllDraftSegments()}
                      onSplitLine={editor.splitLineAt}
                      onMergeWithNext={editor.mergeWithNext}
                      onDeleteLine={editor.deleteLineAt}
                    />
                  </div>
                </div>
              )}
            </section>
          </div>
        </div>
      )}
    </>
  );
}
