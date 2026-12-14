import type { CSSProperties, RefObject } from "react";
import { formatClock } from "@/components/common";
import Icon from "../../../../../components/ui/Icon";
import VolumeControl from "../../../../../components/ui/VolumeControl";
import { colors } from "../../../../../theme/colors";
import type { SongscriptionItem, SongscriptionSegment } from "../../api";
import { YouTubeStagePlayer, type YouTubeStagePlayerHandle } from "../YouTubeStagePlayer";
import { getWordPlaybackState } from "../../utils/lyricsPlayback";
import { getEffectiveEventType } from "../../utils/lyricsUtils";
import { getStemAudioHint, type AudioSourceMode, type IsolatedStreamInfo } from "./types";

interface SongscriptionStudioToolbarProps {
  audioSourceMode: AudioSourceMode;
  youtubeVideoId: string | null;
  hasVocalStemAudio: boolean;
  hasInstrumentalAudio: boolean;
  isolatedStreams: IsolatedStreamInfo[];
  stemLoading: boolean;
  volume: number;
  muted: boolean;
  autoFollow: boolean;
  hasAnyChords: boolean;
  showChords: boolean;
  hasWordTimings: boolean;
  showWordHighlight: boolean;
  loopSelectedLine: boolean;
  onSwitchAudioSource: (mode: AudioSourceMode) => void;
  onChangeVolume: (val: number) => void;
  onCloseMenus: () => void;
  onToggleAutoFollow: () => void;
  onToggleShowChords: () => void;
  onToggleShowWordHighlight: () => void;
  onToggleLoopSelectedLine: () => void;
}

export function SongscriptionStudioToolbar({
  audioSourceMode,
  youtubeVideoId,
  hasVocalStemAudio,
  hasInstrumentalAudio,
  isolatedStreams,
  stemLoading,
  volume,
  muted,
  autoFollow,
  hasAnyChords,
  showChords,
  hasWordTimings,
  showWordHighlight,
  loopSelectedLine,
  onSwitchAudioSource,
  onChangeVolume,
  onCloseMenus,
  onToggleAutoFollow,
  onToggleShowChords,
  onToggleShowWordHighlight,
  onToggleLoopSelectedLine,
}: SongscriptionStudioToolbarProps) {
  return (
    <div className="ss-yt-studio-bar" role="toolbar" aria-label="Công cụ giọng hát và hiển thị">
      <div className="ss-yt-studio-group">
        <span className="ss-yt-studio-label">Âm thanh</span>
        <div className="ss-yt-segmented" role="group" aria-label="Nguồn âm thanh">
          <button
            type="button"
            className={`ss-yt-seg-btn ${audioSourceMode === "original" ? "on" : ""}`}
            aria-pressed={audioSourceMode === "original"}
            onClick={() => onSwitchAudioSource("original")}
            title={youtubeVideoId ? "Nghe trực tiếp từ trình phát YouTube gốc" : "Nghe bản thu âm thanh gốc"}
          >
            Bản gốc
          </button>
          <button
            type="button"
            className={`ss-yt-seg-btn ${audioSourceMode === "vocal" ? "on" : ""}`}
            aria-pressed={audioSourceMode === "vocal"}
            disabled={!hasVocalStemAudio}
            onClick={() => onSwitchAudioSource("vocal")}
            title={
              hasVocalStemAudio
                ? youtubeVideoId
                  ? "Tắt tiếng YouTube và phát kênh giọng hát tách riêng (BS-RoFormer)"
                  : "Chỉ phát kênh giọng hát tách riêng (BS-RoFormer)"
                : "Chưa có kênh giọng hát tách riêng"
            }
          >
            Kênh vocal
          </button>
          <button
            type="button"
            className={`ss-yt-seg-btn ${audioSourceMode === "instrumental" ? "on" : ""}`}
            aria-pressed={audioSourceMode === "instrumental"}
            disabled={!hasInstrumentalAudio}
            onClick={() => onSwitchAudioSource("instrumental")}
            title={
              hasInstrumentalAudio
                ? youtubeVideoId
                  ? "Tắt tiếng YouTube và chỉ phát nhạc nền không lời (Instrumental)"
                  : "Chỉ phát nhạc nền không lời (Instrumental)"
                : "Chưa có kênh nhạc nền tách riêng"
            }
          >
            Instrumental
          </button>
          {isolatedStreams.map(st => {
            const mk: AudioSourceMode = `stream:${st.id}`;
            return (
              <button
                key={st.id}
                type="button"
                className={`ss-yt-seg-btn ${audioSourceMode === mk ? "on" : ""}`}
                aria-pressed={audioSourceMode === mk}
                onClick={() => onSwitchAudioSource(mk)}
              >
                Solo {st.label}
              </button>
            );
          })}
        </div>
        {audioSourceMode !== "original" && (
          <>
            {youtubeVideoId && (
              <VolumeControl
                value={muted ? 0 : volume}
                onChange={onChangeVolume}
                className="ss-yt-stem-vol"
                buttonClassName="ss-yt-stem-vol-btn"
                label={
                  audioSourceMode === "instrumental"
                    ? "Âm lượng nhạc nền Instrumental"
                    : audioSourceMode === "vocal"
                      ? "Âm lượng kênh vocal"
                      : "Âm lượng kênh đang phát"
                }
                sliderLabel={
                  audioSourceMode === "instrumental"
                    ? "Âm lượng Instrumental"
                    : audioSourceMode === "vocal"
                      ? "Âm lượng kênh vocal"
                      : "Âm lượng kênh tách"
                }
                onOpen={onCloseMenus}
              />
            )}
            <span className="ss-yt-stem-hint">
              {stemLoading && audioSourceMode === "instrumental"
                ? "Đang tách nhạc nền không lời bằng BS-RoFormer…"
                : getStemAudioHint(audioSourceMode, volume, muted)}
            </span>
          </>
        )}
      </div>

      <div className="ss-yt-studio-group">
        <button
          type="button"
          className={`ss-yt-toggle-pill ${autoFollow ? "on" : ""}`}
          aria-pressed={autoFollow}
          onClick={onToggleAutoFollow}
          title="Tự động cuộn theo câu đang phát"
        >
          Tự cuộn
        </button>
        {hasAnyChords && (
          <button
            type="button"
            className={`ss-yt-toggle-pill ${showChords ? "on" : ""}`}
            aria-pressed={showChords}
            onClick={onToggleShowChords}
            title="Hiện/ẩn hợp âm trên câu hát"
          >
            Hợp âm
          </button>
        )}
        {hasWordTimings && (
          <button
            type="button"
            className={`ss-yt-toggle-pill ${showWordHighlight ? "on" : ""}`}
            aria-pressed={showWordHighlight}
            onClick={onToggleShowWordHighlight}
            title="Tô sáng từng từ khi đang phát"
          >
            Tô sáng từ
          </button>
        )}
        <button
          type="button"
          className={`ss-yt-toggle-pill ${loopSelectedLine ? "on" : ""}`}
          aria-pressed={loopSelectedLine}
          onClick={onToggleLoopSelectedLine}
          title="Lặp lại câu đang chọn (L)"
        >
          ⟳ {loopSelectedLine ? "Đang lặp câu" : "Lặp câu"}
        </button>
      </div>
    </div>
  );
}

interface SongscriptionAudioStageProps {
  activeItem: SongscriptionItem;
  youtubeVideoId: string | null;
  ytPlayerRef: RefObject<YouTubeStagePlayerHandle | null>;
  audioSourceMode: AudioSourceMode;
  bgChannelLabel: string;
  isDetailVisible: boolean;
  playing: boolean;
  currentTime: number;
  position: number;
  duration: number;
  progressPercent: number;
  volume: number;
  muted: boolean;
  playbackRate: number;
  showChords: boolean;
  showWordHighlight: boolean;
  activePlayingSegments: SongscriptionSegment[];
  karaokeWordsBySegId: Map<number, SongscriptionSegment["words"]>;
  highlightTime: number;
  onYouTubeTimeUpdate: (t: number) => void;
  onYouTubePlayingChange: (isPlaying: boolean, t: number) => void;
  onYouTubeDurationChange: (d: number) => void;
  onYouTubeRateChange: (rate: number) => void;
  onYouTubeManualSeek: (t: number) => void;
  onYouTubeVolumeChange: (vol01: number, isMuted: boolean) => void;
  onOpenYoutubeEditor: () => void;
  onToggleLocalAudioPlay: () => void;
  onSeekAudio: (sec: number) => void;
  onChangeVolume: (val: number) => void;
  onCloseMenus: () => void;
  onCyclePlaybackSpeed: () => void;
}

export function SongscriptionAudioStage({
  activeItem,
  youtubeVideoId,
  ytPlayerRef,
  audioSourceMode,
  bgChannelLabel,
  isDetailVisible,
  playing,
  currentTime,
  position,
  duration,
  progressPercent,
  volume,
  muted,
  playbackRate,
  showChords,
  showWordHighlight,
  activePlayingSegments,
  karaokeWordsBySegId,
  highlightTime,
  onYouTubeTimeUpdate,
  onYouTubePlayingChange,
  onYouTubeDurationChange,
  onYouTubeRateChange,
  onYouTubeManualSeek,
  onYouTubeVolumeChange,
  onOpenYoutubeEditor,
  onToggleLocalAudioPlay,
  onSeekAudio,
  onChangeVolume,
  onCloseMenus,
  onCyclePlaybackSpeed,
}: SongscriptionAudioStageProps) {
  return (
    <div className="ss-yt-stage-col">
      {youtubeVideoId ? (
        <YouTubeStagePlayer
          key={youtubeVideoId}
          ref={ytPlayerRef}
          videoId={youtubeVideoId}
          title={activeItem.title}
          muteYouTube={audioSourceMode !== "original"}
          externalPosition={position}
          externalPlaying={playing}
          isBackground={!isDetailVisible}
          externalVolume={volume}
          externalMuted={muted}
          playbackRate={playbackRate}
          showChords={showChords}
          showWordHighlight={showWordHighlight}
          activeSegments={activePlayingSegments}
          karaokeWordsBySegId={karaokeWordsBySegId}
          syncTime={highlightTime}
          onYouTubeTimeUpdate={onYouTubeTimeUpdate}
          onYouTubePlayingChange={onYouTubePlayingChange}
          onYouTubeDurationChange={onYouTubeDurationChange}
          onYouTubeRateChange={onYouTubeRateChange}
          onYouTubeManualSeek={onYouTubeManualSeek}
          onYouTubeVolumeChange={onYouTubeVolumeChange}
        />
      ) : (
        <div className="ss-yt-stage ss-audio-stage" aria-label="Sân khấu phát âm thanh đồng bộ">
          <div className="ss-audio-stage-head">
            <span className="ss-audio-badge">
              <span className={`ss-audio-badge-dot ${playing ? "is-playing" : ""}`} aria-hidden="true" />
              <span>{bgChannelLabel}</span>
            </span>
            <button
              type="button"
              className="ss-audio-yt-btn"
              onClick={onOpenYoutubeEditor}
              title="Gắn link YouTube để xem video đồng bộ"
            >
              📺 Gắn YouTube
            </button>
          </div>

          <div className="ss-audio-stage-body" onClick={onToggleLocalAudioPlay}>
            <div className={`ss-audio-eq ${playing ? "is-playing" : ""}`} aria-hidden="true">
              <span />
              <span />
              <span />
              <span />
              <span />
              <span />
              <span />
              <span />
              <span />
            </div>

            {activePlayingSegments.length > 0 ? (
              <div className="ss-audio-lyrics-stack" aria-live="polite">
                {activePlayingSegments.slice(0, 2).map((seg, idx) => {
                  const evType = getEffectiveEventType(seg);
                  const karaokeWords = karaokeWordsBySegId.get(seg.id) ?? seg.words ?? [];
                  const useWordKaraoke =
                    showWordHighlight &&
                    evType !== "humming" &&
                    evType !== "unknown_vocal" &&
                    karaokeWords.length > 0;
                  return (
                    <div key={seg.id} className={`ss-audio-lyric-line ${idx > 0 ? "is-secondary" : ""}`}>
                      {showChords && seg.chord && (
                        <span className="ss-yt-sub-chord">{seg.chord}</span>
                      )}
                      <p className="ss-audio-lyric-text">
                        {useWordKaraoke
                          ? karaokeWords.map((w, wi) => {
                              const nextWordStart =
                                wi + 1 < karaokeWords.length ? karaokeWords[wi + 1].start : null;
                              const wordState = getWordPlaybackState(w, highlightTime, nextWordStart);
                              const cls =
                                wordState === "active"
                                  ? "active"
                                  : wordState === "sung"
                                    ? "passed"
                                    : "";
                              return (
                                <span key={wi} className={`ss-yt-word ${cls}`}>
                                  {w.word}
                                </span>
                              );
                            })
                          : seg.text}
                      </p>
                    </div>
                  );
                })}
              </div>
            ) : (
              <div className="ss-audio-idle">
                <span
                  className={`ss-audio-center-play ${playing ? "is-playing" : ""}`}
                  aria-hidden="true"
                >
                  {playing ? "♪" : <Icon name="play" color={colors.onPrimary} size={26} />}
                </span>
                <h3 className="ss-audio-idle-title">{activeItem.title}</h3>
                <p className="ss-audio-idle-sub">
                  {playing
                    ? "Đoạn nhạc không lời…"
                    : "Nhấn vào màn hình hoặc phím Space để phát"}
                </p>
              </div>
            )}
          </div>

          <div className="ss-audio-bar" onClick={e => e.stopPropagation()}>
            <input
              className="ss-audio-scrubber"
              type="range"
              min={0}
              max={duration || 1}
              step={0.01}
              value={position}
              style={{ "--fill": `${progressPercent}%` } as CSSProperties}
              disabled={duration <= 0}
              onChange={e => onSeekAudio(Number(e.target.value))}
              aria-label="Vị trí phát nhạc"
              aria-valuetext={`${formatClock(position)} trên ${formatClock(duration)}`}
            />
            <div className="ss-audio-controls-row">
              <div className="ss-audio-controls-group">
                <button
                  type="button"
                  className="ss-audio-btn"
                  onClick={() => onSeekAudio(currentTime - 5)}
                  title="Lùi 5 giây"
                  aria-label="Lùi 5 giây"
                >
                  <Icon name="rewind5" color={colors.instrumentText} size={19} />
                </button>
                <button
                  type="button"
                  className="ss-audio-play-btn"
                  onClick={onToggleLocalAudioPlay}
                  aria-label={playing ? "Tạm dừng (Space)" : "Phát bài hát (Space)"}
                  title={playing ? "Tạm dừng (Space)" : "Phát bài hát (Space)"}
                >
                  <Icon name={playing ? "pause" : "play"} color={colors.onPrimary} size={18} />
                </button>
                <button
                  type="button"
                  className="ss-audio-btn"
                  onClick={() => onSeekAudio(currentTime + 5)}
                  title="Tua tới 5 giây"
                  aria-label="Tua tới 5 giây"
                >
                  <Icon name="forward5" color={colors.instrumentText} size={19} />
                </button>
                <VolumeControl
                  value={muted ? 0 : volume}
                  onChange={onChangeVolume}
                  placement="top"
                  iconColor={colors.instrumentText}
                  className="ss-audio-vol"
                  buttonClassName="ss-audio-btn"
                  label="Âm lượng trình phát"
                  sliderLabel="Âm lượng"
                  onOpen={onCloseMenus}
                />
                <span className="ss-audio-clock">
                  {formatClock(position)} / {formatClock(duration)}
                </span>
              </div>
              <div className="ss-audio-controls-group">
                <button
                  type="button"
                  className="ss-audio-speed-btn"
                  onClick={onCyclePlaybackSpeed}
                  title="Nhấn để đổi tốc độ phát (0.5× – 1.5×)"
                  aria-label={`Tốc độ phát ${playbackRate} lần`}
                >
                  {playbackRate}×
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

