import { useCallback, useEffect, useMemo, useRef, useState, type RefObject } from "react";
import { resolveMediaPlaybackUrl, urls, type SongscriptionItem, type SongscriptionSegment } from "../api";
import { extractYoutubeVideoId, type YouTubeStagePlayerHandle } from "../components/YouTubeStagePlayer";
import {
  PLAYBACK_SPEEDS,
  getChannelLabel,
  type AudioSourceMode,
  type IsolatedStreamInfo,
  type YtPanelTab,
} from "../components/songscription/types";
import {
  KARAOKE_SYNC_LEAD_SEC,
  getActiveSegmentIds,
  getPlaybackPercent,
  getPlaybackPosition,
  prepareWordsForKaraoke,
} from "../utils/lyricsPlayback";
import { streamLabel } from "../utils/lyricsUtils";

interface UseSongscriptionPlaybackParams {
  activeId: string | null;
  activeItem: SongscriptionItem | null;
  isDone: boolean;
  isDetailVisible: boolean;
  draftSegments: SongscriptionSegment[];
  selectedSegment: SongscriptionSegment | null;
  loopSelectedLine: boolean;
  autoFollow: boolean;
  ytPanelTab: YtPanelTab;
  audioRef: RefObject<HTMLAudioElement | null>;
  ytPlayerRef: RefObject<YouTubeStagePlayerHandle | null>;
  listScrollRef: RefObject<HTMLDivElement | null>;
  onRetainSession: (sid: string) => void;
}

export function useSongscriptionPlayback({
  activeId,
  activeItem,
  isDone,
  isDetailVisible,
  draftSegments,
  selectedSegment,
  loopSelectedLine,
  autoFollow,
  ytPanelTab,
  audioRef,
  ytPlayerRef,
  listScrollRef,
  onRetainSession,
}: UseSongscriptionPlaybackParams) {
  const [audioSourceMode, setAudioSourceMode] = useState<AudioSourceMode>("original");
  const [stemLoading, setStemLoading] = useState(false);
  const [resolvedAudio, setResolvedAudio] = useState<{ raw: string; src: string } | null>(null);

  const lastSyncedTimeRef = useRef(-1);
  const pendingSeekRef = useRef<{ time: number; play: boolean } | null>(null);
  const errorRetryKeyRef = useRef("");

  const [playing, setPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [audioDuration, setAudioDuration] = useState(0);
  const [playbackRate, setPlaybackRate] = useState(1);
  const [volume, setVolume] = useState(1);
  const [muted, setMuted] = useState(false);

  const duration = Number.isFinite(audioDuration) && audioDuration > 0
    ? audioDuration
    : activeItem?.duration ?? 0;
  const position = getPlaybackPosition(currentTime, duration);
  const progressPercent = getPlaybackPercent(position, duration);

  useEffect(() => {
    const audio = audioRef.current;
    if (!audio) return;
    audio.volume = volume;
    audio.muted = muted;
    audio.playbackRate = playbackRate;
  }, [activeId, isDone, volume, muted, playbackRate, audioRef]);

  const hasVocalStemAudio = Boolean(activeItem?.vocal_cached || activeItem?.vocal_isolated);
  const hasInstrumentalAudio = Boolean(activeItem?.instrumental_cached || hasVocalStemAudio);
  const youtubeVideoId = useMemo(
    () => activeItem?.youtube_id || extractYoutubeVideoId(activeItem?.youtube_url),
    [activeItem?.youtube_id, activeItem?.youtube_url],
  );
  const useYouTubeAudio = Boolean(youtubeVideoId && audioSourceMode === "original");

  const isolatedStreams = useMemo<IsolatedStreamInfo[]>(() => {
    const fromTranscript = (activeItem?.transcript?.streams ?? []).filter(st => st.has_isolated_audio);
    if (fromTranscript.length > 0) return fromTranscript;
    return (activeItem?.available_streams ?? []).map(id => ({
      id,
      label: streamLabel(id),
      has_isolated_audio: true,
    }));
  }, [activeItem?.transcript?.streams, activeItem?.available_streams]);

  const rawAudioSrc = useMemo(() => {
    if (!activeItem) return "";
    if (audioSourceMode.startsWith("stream:")) {
      const stId = audioSourceMode.slice(7);
      if (isolatedStreams.some(st => st.id === stId)) {
        return urls.songscriptionStreamAudio(activeItem.id, stId);
      }
    }
    if (audioSourceMode === "vocal" && hasVocalStemAudio) {
      return urls.songscriptionVocalAudio(activeItem.id);
    }
    if (audioSourceMode === "instrumental" && hasInstrumentalAudio) {
      return urls.songscriptionInstrumentalAudio(activeItem.id);
    }
    return urls.songscriptionAudio(activeItem.id);
  }, [activeItem, audioSourceMode, hasVocalStemAudio, hasInstrumentalAudio, isolatedStreams]);

  // Resolve fresh authenticated / R2 presigned URL whenever local <audio> is active
  // so expired 5-minute JWTs never break Vocal / Instrumental / Solo playback with 401.
  useEffect(() => {
    if (!rawAudioSrc || useYouTubeAudio) return;
    let cancelled = false;
    const controller = new AbortController();
    void resolveMediaPlaybackUrl(rawAudioSrc, controller.signal)
      .then(freshUrl => {
        if (cancelled) return;
        setResolvedAudio({ raw: rawAudioSrc, src: freshUrl });
      })
      .catch(() => {
        if (cancelled) return;
        setStemLoading(false);
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [rawAudioSrc, useYouTubeAudio]);

  const activeAudioSrc =
    useYouTubeAudio || !rawAudioSrc
      ? ""
      : resolvedAudio && resolvedAudio.raw === rawAudioSrc
        ? resolvedAudio.src
        : "";

  const handleAudioLoadedMetadata = (el: HTMLAudioElement) => {
    const loaded = el.duration;
    setAudioDuration(Number.isFinite(loaded) && loaded > 0 ? loaded : activeItem?.duration || 0);
    setStemLoading(false);
    const pending = pendingSeekRef.current;
    if (pending) {
      pendingSeekRef.current = null;
      const targetEnd = Number.isFinite(loaded) && loaded > 0 ? loaded : duration;
      el.currentTime = targetEnd > 0 ? getPlaybackPosition(pending.time, targetEnd) : Math.max(0, pending.time);
      el.playbackRate = playbackRate;
      el.volume = Math.min(1, Math.max(0, volume));
      el.muted = muted || volume <= 0.001;
      lastSyncedTimeRef.current = el.currentTime;
      setCurrentTime(el.currentTime);
      if (pending.play) void el.play().catch(() => {});
      return;
    }
    if (!useYouTubeAudio) handleAudioTimeUpdate(el);
  };

  const handleAudioError = () => {
    if (useYouTubeAudio || !rawAudioSrc) {
      setStemLoading(false);
      return;
    }
    if (errorRetryKeyRef.current === rawAudioSrc) {
      setStemLoading(false);
      return;
    }
    errorRetryKeyRef.current = rawAudioSrc;
    pendingSeekRef.current = { time: currentTime, play: playing };
    setStemLoading(true);
    void resolveMediaPlaybackUrl(rawAudioSrc)
      .then(freshUrl => {
        setResolvedAudio({ raw: rawAudioSrc, src: freshUrl });
      })
      .catch(() => {
        setStemLoading(false);
      });
  };

  const switchAudioSource = (nextMode: AudioSourceMode) => {
    if (nextMode === audioSourceMode) return;
    if (nextMode === "vocal" && !hasVocalStemAudio) return;
    if (nextMode === "instrumental" && !hasInstrumentalAudio) return;
    if (nextMode.startsWith("stream:") && !isolatedStreams.some(st => st.id === nextMode.slice(7))) return;

    const el = audioRef.current;
    errorRetryKeyRef.current = "";
    if (youtubeVideoId) {
      if (nextMode === "original") {
        const resumeTime = el ? el.currentTime : currentTime;
        const wasPlaying = el ? !el.paused : playing;
        if (el && !el.paused) el.pause();
        pendingSeekRef.current = null;
        setStemLoading(false);
        setAudioSourceMode("original");
        setCurrentTime(resumeTime);
        lastSyncedTimeRef.current = resumeTime;
        requestAnimationFrame(() => {
          ytPlayerRef.current?.seekTo(resumeTime, wasPlaying);
        });
        return;
      }

      const resumeTime =
        audioSourceMode === "original"
          ? ytPlayerRef.current?.getCurrentTime() || currentTime
          : el
            ? el.currentTime
            : currentTime;
      pendingSeekRef.current = { time: resumeTime, play: playing };
      setStemLoading(true);
      setResolvedAudio(null);
      setAudioSourceMode(nextMode);
      return;
    }

    const resumeTime = el ? el.currentTime : currentTime;
    const wasPlaying = el ? !el.paused : false;
    pendingSeekRef.current = { time: resumeTime, play: wasPlaying };
    setStemLoading(true);
    setResolvedAudio(null);
    setAudioSourceMode(nextMode);
  };

  const highlightTime = playing ? currentTime + KARAOKE_SYNC_LEAD_SEC : currentTime;

  const { karaokeWordsBySegId, playbackBounds, segIndexById } = useMemo(() => {
    const wordsMap = new Map<number, SongscriptionSegment["words"]>();
    const idxMap = new Map<number, number>();
    const bounds: Pick<SongscriptionSegment, "id" | "start" | "end" | "stream_id">[] = [];
    for (let i = 0; i < draftSegments.length; i++) {
      const seg = draftSegments[i];
      idxMap.set(seg.id, i);
      const stream = seg.stream_id || "stream_a";
      let nextSameStreamStart: number | null = null;
      for (let j = i + 1; j < draftSegments.length; j++) {
        if ((draftSegments[j].stream_id || "stream_a") === stream) {
          nextSameStreamStart = draftSegments[j].start;
          break;
        }
      }
      const repaired = prepareWordsForKaraoke(seg.words, seg.start, seg.end, nextSameStreamStart);
      wordsMap.set(seg.id, repaired);
      const rawStart = repaired.length > 0 ? Math.min(seg.start, repaired[0].start) : seg.start;
      const rawEnd = repaired.length > 0 ? Math.max(seg.end, repaired[repaired.length - 1].end) : seg.end;
      const effEnd =
        nextSameStreamStart !== null && nextSameStreamStart > rawStart + 0.05
          ? Math.min(rawEnd, nextSameStreamStart)
          : rawEnd;
      bounds.push({ id: seg.id, start: rawStart, end: effEnd, stream_id: seg.stream_id });
    }
    return { karaokeWordsBySegId: wordsMap, playbackBounds: bounds, segIndexById: idxMap };
  }, [draftSegments]);

  const playingSegmentIds = useMemo(
    () => getActiveSegmentIds(playbackBounds, highlightTime),
    [playbackBounds, highlightTime],
  );

  const playingSegmentId = useMemo(() => {
    for (let i = playbackBounds.length - 1; i >= 0; i--) {
      const seg = playbackBounds[i];
      if (playingSegmentIds.has(seg.id)) {
        return seg.id;
      }
    }
    return null;
  }, [playbackBounds, playingSegmentIds]);

  const activePlayingSegments = useMemo(
    () => draftSegments.filter(s => playingSegmentIds.has(s.id)),
    [draftSegments, playingSegmentIds],
  );

  const handleAudioTimeUpdate = useCallback((el: HTMLAudioElement) => {
    const t = el.currentTime;
    if (loopSelectedLine && selectedSegment && !el.paused) {
      const endBound = Math.max(selectedSegment.start + 0.2, selectedSegment.end + 0.08);
      if (t >= endBound || t < selectedSegment.start - 0.25) {
        el.currentTime = Math.max(0, selectedSegment.start);
        lastSyncedTimeRef.current = el.currentTime;
        setCurrentTime(el.currentTime);
        return;
      }
    }
    if (Math.abs(t - lastSyncedTimeRef.current) >= 0.008) {
      lastSyncedTimeRef.current = t;
      setCurrentTime(t);
    }
  }, [loopSelectedLine, selectedSegment]);

  // Keep hidden local <audio> silent & paused whenever native YouTube audio ("Bản gốc") is active
  useEffect(() => {
    if (!useYouTubeAudio) return;
    const el = audioRef.current;
    if (el && !el.paused) {
      el.pause();
    }
  }, [useYouTubeAudio, audioRef]);

  // Native 60fps audio-clock sync while playing local audio / vocal stem
  useEffect(() => {
    if (!playing || useYouTubeAudio) return;
    let frame = 0;
    const syncTime = () => {
      const audio = audioRef.current;
      if (audio) {
        handleAudioTimeUpdate(audio);
      }
      frame = requestAnimationFrame(syncTime);
    };
    frame = requestAnimationFrame(syncTime);
    return () => cancelAnimationFrame(frame);
  }, [playing, useYouTubeAudio, handleAudioTimeUpdate, audioRef]);

  const handleYouTubeTimeUpdate = useCallback(
    (t: number) => {
      if (!useYouTubeAudio) return;
      if (loopSelectedLine && selectedSegment && playing) {
        const endBound = Math.max(selectedSegment.start + 0.2, selectedSegment.end + 0.08);
        if (t >= endBound || t < selectedSegment.start - 0.35) {
          ytPlayerRef.current?.seekTo(Math.max(0, selectedSegment.start), true);
          lastSyncedTimeRef.current = Math.max(0, selectedSegment.start);
          setCurrentTime(Math.max(0, selectedSegment.start));
          return;
        }
      }
      if (Math.abs(t - lastSyncedTimeRef.current) >= 0.008) {
        lastSyncedTimeRef.current = t;
        setCurrentTime(t);
      }
    },
    [useYouTubeAudio, loopSelectedLine, selectedSegment, playing, ytPlayerRef],
  );

  const handleYouTubePlayingChange = useCallback(
    (isPlaying: boolean, t: number) => {
      if (isPlaying && activeId) {
        onRetainSession(activeId);
      }
      if (useYouTubeAudio) {
        setPlaying(isPlaying);
        if (Math.abs(t - lastSyncedTimeRef.current) >= 0.008) {
          lastSyncedTimeRef.current = t;
          setCurrentTime(t);
        }
        return;
      }
      const el = audioRef.current;
      if (!el) return;
      if (isPlaying && el.paused) {
        if (Math.abs(el.currentTime - t) > 0.65) {
          el.currentTime = Math.max(0, t);
        }
        void el.play().catch(() => {});
      } else if (!isPlaying && !el.paused) {
        el.pause();
      }
    },
    [useYouTubeAudio, activeId, onRetainSession, audioRef],
  );

  const handleYouTubeManualSeek = useCallback(
    (t: number) => {
      if (useYouTubeAudio) {
        lastSyncedTimeRef.current = t;
        setCurrentTime(t);
        return;
      }
      const el = audioRef.current;
      if (!el) return;
      const end = Number.isFinite(el.duration) && el.duration > 0 ? el.duration : duration;
      el.currentTime = getPlaybackPosition(t, end);
      lastSyncedTimeRef.current = el.currentTime;
      setCurrentTime(el.currentTime);
    },
    [useYouTubeAudio, duration, audioRef],
  );

  const handleYouTubeRateChange = useCallback((rate: number) => {
    setPlaybackRate(rate);
    if (audioRef.current) {
      audioRef.current.playbackRate = rate;
    }
  }, [audioRef]);

  const handleYouTubeVolumeChange = useCallback((vol01: number, isMuted: boolean) => {
    const next = Math.min(1, Math.max(0, vol01));
    const effMuted = isMuted || next <= 0.001;
    setVolume(next);
    setMuted(effMuted);
    const audio = audioRef.current;
    if (audio) {
      audio.volume = next;
      audio.muted = effMuted;
    }
  }, [audioRef]);

  // Auto-follow active playing line smoothly ahead of the bottom viewport edge
  useEffect(() => {
    if (!isDetailVisible || !playing || !autoFollow || playingSegmentId === null) return;
    const container = listScrollRef.current;
    const row = container?.querySelector<HTMLElement>(`[data-seg-id="${playingSegmentId}"]`);
    if (!container || !row) return;
    const rowRect = row.getBoundingClientRect();
    const boxRect = container.getBoundingClientRect();
    if (rowRect.top < boxRect.top + 36 || rowRect.bottom > boxRect.bottom - Math.max(64, boxRect.height * 0.28)) {
      container.scrollTo({
        top: Math.max(0, container.scrollTop + (rowRect.top - boxRect.top) - boxRect.height * 0.26),
        behavior: "smooth",
      });
    }
  }, [isDetailVisible, playingSegmentId, playing, autoFollow, listScrollRef]);

  useEffect(() => {
    if (!listScrollRef.current) return;
    listScrollRef.current.scrollTop = 0;
  }, [ytPanelTab, activeItem?.id, listScrollRef]);

  const scrollRowIntoView = (segId: number) => {
    requestAnimationFrame(() => {
      const container = listScrollRef.current;
      const row = container?.querySelector<HTMLElement>(`[data-seg-id="${segId}"]`);
      if (!container || !row) return;
      const rowRect = row.getBoundingClientRect();
      const boxRect = container.getBoundingClientRect();
      const targetTop = Math.max(
        0,
        container.scrollTop + (rowRect.top - boxRect.top) - Math.max(0, (boxRect.height - rowRect.height) / 2),
      );
      container.scrollTo({ top: targetTop, behavior: "smooth" });
    });
  };

  const seekAudio = (sec: number, autoPlay = false) => {
    if (useYouTubeAudio) {
      const target = getPlaybackPosition(sec, duration);
      lastSyncedTimeRef.current = target;
      setCurrentTime(target);
      ytPlayerRef.current?.seekTo(target, autoPlay);
      return;
    }
    const el = audioRef.current;
    if (!el) return;
    const end = Number.isFinite(el.duration) && el.duration > 0 ? el.duration : duration;
    el.currentTime = getPlaybackPosition(sec, end);
    lastSyncedTimeRef.current = el.currentTime;
    setCurrentTime(el.currentTime);
    if (autoPlay && el.paused) {
      void el.play().catch(() => {});
    }
  };

  const changeVolume = (value: number) => {
    const next = Math.min(1, Math.max(0, value));
    setVolume(next);
    setMuted(next === 0);
    const audio = audioRef.current;
    if (audio) {
      audio.volume = next;
      audio.muted = next === 0;
    }
  };

  const toggleLocalAudioPlay = () => {
    const el = audioRef.current;
    if (!el) return;
    if (el.paused) void el.play().catch(() => {});
    else el.pause();
  };

  const toggleActivePlayback = () => {
    if (useYouTubeAudio) {
      ytPlayerRef.current?.togglePlay();
      return;
    }
    toggleLocalAudioPlay();
  };

  const cyclePlaybackSpeed = () => {
    const idx = PLAYBACK_SPEEDS.findIndex(r => Math.abs(r - playbackRate) < 0.01);
    const next = PLAYBACK_SPEEDS[(idx + 1) % PLAYBACK_SPEEDS.length];
    handleYouTubeRateChange(next);
  };

  const pauseBackgroundPlayback = () => {
    if (useYouTubeAudio) {
      ytPlayerRef.current?.pause();
      setPlaying(false);
      return;
    }
    audioRef.current?.pause();
  };

  const stopAndResetForSessionChange = () => {
    audioRef.current?.pause();
    ytPlayerRef.current?.pause();
    pendingSeekRef.current = null;
    errorRetryKeyRef.current = "";
    setResolvedAudio(null);
    setStemLoading(false);
    setAudioSourceMode("original");
    setCurrentTime(0);
    setAudioDuration(0);
    setPlaying(false);
  };

  const stopPlayback = () => {
    audioRef.current?.pause();
    ytPlayerRef.current?.pause();
    setPlaying(false);
  };

  const bgChannelLabel = getChannelLabel(audioSourceMode);

  return {
    audioSourceMode,
    stemLoading,
    playing,
    setPlaying,
    currentTime,
    audioDuration,
    setAudioDuration,
    duration,
    position,
    progressPercent,
    playbackRate,
    volume,
    setVolume,
    muted,
    setMuted,
    hasVocalStemAudio,
    hasInstrumentalAudio,
    youtubeVideoId,
    useYouTubeAudio,
    isolatedStreams,
    activeAudioSrc,
    bgChannelLabel,
    highlightTime,
    karaokeWordsBySegId,
    segIndexById,
    playingSegmentIds,
    playingSegmentId,
    activePlayingSegments,
    switchAudioSource,
    handleAudioTimeUpdate,
    handleAudioLoadedMetadata,
    handleAudioError,
    handleYouTubeTimeUpdate,
    handleYouTubePlayingChange,
    handleYouTubeManualSeek,
    handleYouTubeRateChange,
    handleYouTubeVolumeChange,
    scrollRowIntoView,
    seekAudio,
    changeVolume,
    toggleLocalAudioPlay,
    toggleActivePlayback,
    cyclePlaybackSpeed,
    pauseBackgroundPlayback,
    stopAndResetForSessionChange,
    stopPlayback,
  };
}
