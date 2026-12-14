import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { usePianoAudio } from '@/features/user/piano/hooks/usePianoAudio';
import { usePianoPlayback, visibleNoteRange } from '@/features/user/piano/hooks/usePianoPlayback';
import {
  usePianoCoach,
  type CoachMode,
  type CoachSummary,
  type PracticeHand,
} from '@/features/user/piano/hooks/usePianoCoach';
import { midiNoteName, type PianoSong, type SongNote } from '@/features/user/piano/utils/transcription';
import '@/features/user/piano/styles/piano.css';
import '@/features/user/piano/styles/transcription.css';
import MidiWaterfall from './MidiWaterfall';
import RisingWaterfall, { type RisingWaterfallHandle } from './RisingWaterfall';
import { PianoKeyButton, PIANO_QWERTY_MAP } from './PianoKeyButton';
import './landing-piano-preview.css';

// Playable 2-octave concert range (C3..C5 = 25 keys: 15 white + 10 black)
// Covers both Left Hand bass (C3..B3) and Right Hand melody (C4..C5).
const PREVIEW_NOTES: string[] = [];
for (const octave of [3, 4]) {
  for (const letter of 'CDEFGAB'.split('')) {
    PREVIEW_NOTES.push(`${letter}${octave}`);
    if (letter !== 'E' && letter !== 'B') {
      PREVIEW_NOTES.push(`${letter}#${octave}`);
    }
  }
}
PREVIEW_NOTES.push('C5');

const EMPTY_NOTE_SET = new Set<string>();
const EMPTY_HAND_MAP: Record<string, 'L' | 'R'> = {};
const EMPTY_VEL_MAP: Record<string, number> = {};

const PREVIEW_NOTE_SET = new Set(PREVIEW_NOTES);

const PREVIEW_KEYS = PREVIEW_NOTES.map(note => ({
  note,
  isBlack: note.includes('#'),
}));

/**
 * Public-domain classical excerpt: Beethoven — Symphony No. 9 "Ode to Joy" (C Major, 8 bars).
 * Hand-assigned into C3..C5 so every note maps directly to a visible key in the preview keyboard.
 */
function buildOdeToJoyDemoSong(): PianoSong {
  const beat = 0.44;
  const notes: SongNote[] = [];
  let seq = 0;

  const add = (pitch: number, startBeat: number, durBeats: number, hand: 'L' | 'R', velocity = 92) => {
    const start = Math.round(startBeat * beat * 1000) / 1000;
    const end = Math.round((startBeat + durBeats) * beat * 1000) / 1000;
    const keyEnd = Math.round((startBeat + durBeats * 0.92) * beat * 1000) / 1000;
    notes.push({ id: `demo-${++seq}`, pitch, start, end, keyEnd, velocity, hand });
  };

  // Right Hand melody (E4=64, F4=65, G4=67, D4=62, C4=60)
  const melody: [number, number, number][] = [
    // Phrase 1 (bars 1-4)
    [64, 0, 1], [64, 1, 1], [65, 2, 1], [67, 3, 1],
    [67, 4, 1], [65, 5, 1], [64, 6, 1], [62, 7, 1],
    [60, 8, 1], [60, 9, 1], [62, 10, 1], [64, 11, 1],
    [64, 12, 1.5], [62, 13.5, 0.5], [62, 14, 2],
    // Phrase 2 (bars 5-8)
    [64, 16, 1], [64, 17, 1], [65, 18, 1], [67, 19, 1],
    [67, 20, 1], [65, 21, 1], [64, 22, 1], [62, 23, 1],
    [60, 24, 1], [60, 25, 1], [62, 26, 1], [64, 27, 1],
    [62, 28, 1.5], [60, 29.5, 0.5], [60, 30, 2],
  ];
  for (const [pitch, sb, dur] of melody) {
    add(pitch, sb, dur, 'R', 96);
  }

  // Left Hand classical accompaniment (C3=48, E3=52, F3=53, G3=55, B3=59)
  const bass: [number[], number, number][] = [
    [[48, 55], 0, 2], [[48, 52], 2, 2],
    [[55, 59], 4, 2], [[55], 6, 2],
    [[48, 55], 8, 2], [[53, 57], 10, 2],
    [[55, 59], 12, 4],
    [[48, 55], 16, 2], [[48, 52], 18, 2],
    [[55, 59], 20, 2], [[55], 22, 2],
    [[48, 55], 24, 2], [[53, 57], 26, 2],
    [[55, 59], 28, 2], [[48, 55], 30, 2],
  ];
  for (const [pitches, sb, dur] of bass) {
    for (const p of pitches) add(p, sb, dur, 'L', 74);
  }

  notes.sort((a, b) => a.start - b.start || a.pitch - b.pitch);
  const duration = Math.round(32 * beat * 100) / 100;

  return {
    id: 'landing-ode-to-joy',
    title: 'Ode to Joy — L. v. Beethoven',
    bpm: Math.round(60 / beat),
    meter: '4/4',
    key: 'C major',
    duration,
    notes,
    pages: [],
    timeline: [],
    originalAudio: null,
    downloads: {},
    notice: '',
    midiRoll: true,
    chords: [
      { time: 0, label: 'C' },
      { time: 4 * beat, label: 'G' },
      { time: 8 * beat, label: 'C' },
      { time: 10 * beat, label: 'F' },
      { time: 12 * beat, label: 'G' },
      { time: 16 * beat, label: 'C' },
      { time: 20 * beat, label: 'G' },
      { time: 24 * beat, label: 'C' },
      { time: 26 * beat, label: 'F' },
      { time: 28 * beat, label: 'G' },
      { time: 30 * beat, label: 'C' },
    ],
  };
}

export function LandingPianoCoachPreview({
  onOpenFullPiano,
}: {
  onOpenFullPiano: () => void;
}) {
  const song = useMemo(() => buildOdeToJoyDemoSong(), []);
  const audio = usePianoAudio();
  const { pressNote, releaseNote } = audio;

  const [coachMode, setCoachMode] = useState<CoachMode>('listen');
  const [practiceHand, setPracticeHand] = useState<PracticeHand>('R');
  const [waitPausedState, setWaitPausedState] = useState(false);
  const [pressedKeys, setPressedKeys] = useState<Set<string>>(() => new Set());
  const [playbackKeys, setPlaybackKeys] = useState<Set<string>>(() => new Set());
  const [playbackHands, setPlaybackHands] = useState<Record<string, 'L' | 'R'>>({});
  const [playbackVelocities, setPlaybackVelocities] = useState<Record<string, number>>({});
  const [lastNoteLabel, setLastNoteLabel] = useState('Bấm Phát mẫu, chọn Chờ phím hoặc thử đàn bằng chuột / phím A–K');
  const [completedSummary, setCompletedSummary] = useState<CoachSummary | null>(null);

  const pressedKeysRef = useRef<Set<string>>(new Set());
  const risingRef = useRef<RisingWaterfallHandle | null>(null);
  const activeTouchesRef = useRef<Map<number, string>>(new Map());
  const keyboardFocusedRef = useRef(false);

  const muteHand = coachMode === 'listen' ? 'none' : practiceHand;
  const playback = usePianoPlayback(song, audio, {
    waitPaused: coachMode === 'wait' && waitPausedState,
    muteHand,
    loopRange: null,
    initialSpeed: 0.9,
  });
  const { playing, readTime, position, speed, play, pause, stop, seek, changeSpeed } = playback;

  const handleComplete = useCallback(
    (summary: CoachSummary) => {
      pause();
      setCompletedSummary(summary);
    },
    [pause],
  );

  const coach = usePianoCoach({
    song,
    mode: coachMode,
    practiceHand,
    speed,
    playing,
    readTime,
    position,
    loopRange: null,
    waiting: waitPausedState,
    setWaiting: setWaitPausedState,
    onSeek: seek,
    onComplete: handleComplete,
  });

  // Sync active playback keys & hands with the real MidiWaterfall clock
  useEffect(() => {
    if (!playing) return;
    let frame = 0;
    let lastSig = '';
    const tick = () => {
      const t = readTime();
      const [from, to] = visibleNoteRange(song, Math.max(0, t - 0.05), 0.15);
      const activeSet = new Set<string>();
      const hands: Record<string, 'L' | 'R'> = {};
      const vels: Record<string, number> = {};
      for (let i = from; i < to; i++) {
        const n = song.notes[i];
        const keyEnd = n.keyEnd ?? n.end;
        if (n.start <= t && keyEnd > t) {
          const muted = muteHand === 'both' || (muteHand !== 'none' && n.hand === muteHand);
          if (muted) continue;
          const name = midiNoteName(n.pitch);
          activeSet.add(name);
          hands[name] = n.hand;
          vels[name] = Math.max(0.35, n.velocity / 127);
        }
      }
      const sig = [...activeSet].sort().join(',');
      if (sig !== lastSig) {
        lastSig = sig;
        setPlaybackKeys(activeSet);
        setPlaybackHands(hands);
        setPlaybackVelocities(vels);
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [playing, readTime, song, muteHand]);

  const activePlaybackKeys = playing ? playbackKeys : EMPTY_NOTE_SET;
  const activePlaybackHands = playing ? playbackHands : EMPTY_HAND_MAP;
  const activePlaybackVelocities = playing ? playbackVelocities : EMPTY_VEL_MAP;

  const playKey = useCallback(
    (note: string) => {
      if (pressedKeysRef.current.has(note)) return;
      pressedKeysRef.current.add(note);
      setPressedKeys(new Set(pressedKeysRef.current));
      setLastNoteLabel(`Đang đàn: ${note} · Grand Piano`);
      void pressNote(note, 0.72);
      risingRef.current?.pushPress(note);
      if (coachMode !== 'listen') {
        coach.handleUserNoteOn(note);
      }
    },
    [pressNote, coachMode, coach],
  );

  const stopKey = useCallback(
    (note: string) => {
      if (!pressedKeysRef.current.has(note)) return;
      pressedKeysRef.current.delete(note);
      setPressedKeys(new Set(pressedKeysRef.current));
      releaseNote(note);
      risingRef.current?.pushRelease(note);
    },
    [releaseNote],
  );

  // Computer keyboard A..K support while hovering/focusing the Piano preview stage
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.repeat || event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable)) {
        return;
      }
      if (!keyboardFocusedRef.current && !playing && coachMode === 'listen') return;
      const mapped = PIANO_QWERTY_MAP[event.code];
      if (mapped && PREVIEW_NOTE_SET.has(mapped)) {
        event.preventDefault();
        playKey(mapped);
      }
    };
    const onKeyUp = (event: KeyboardEvent) => {
      const mapped = PIANO_QWERTY_MAP[event.code];
      if (mapped && PREVIEW_NOTE_SET.has(mapped)) stopKey(mapped);
    };
    window.addEventListener('keydown', onKeyDown);
    window.addEventListener('keyup', onKeyUp);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('keyup', onKeyUp);
    };
  }, [playKey, stopKey, playing, coachMode]);

  const switchMode = (next: CoachMode) => {
    setCompletedSummary(null);
    stop();
    setCoachMode(next);
    if (next !== 'listen') {
      coach.resetSession(0);
      void play();
    }
  };

  const handleTogglePlay = () => {
    setCompletedSummary(null);
    if (playing) {
      pause();
      return;
    }
    if (coachMode !== 'listen' && position >= song.duration - 0.1) {
      coach.resetSession(0);
    }
    void play();
  };

  const handleReset = () => {
    setCompletedSummary(null);
    stop();
    coach.resetSession(0);
    risingRef.current?.clear();
  };

  const touchNoteAt = (touch: React.Touch) => {
    const el = document.elementFromPoint(touch.clientX, touch.clientY)?.closest('button[data-note]') as
      | HTMLElement
      | null;
    return el?.dataset.note ?? null;
  };

  const handleTouchStart = (event: React.TouchEvent) => {
    for (const touch of Array.from(event.changedTouches)) {
      const note = touchNoteAt(touch);
      if (note) {
        activeTouchesRef.current.set(touch.identifier, note);
        playKey(note);
      }
    }
  };

  const handleTouchMove = (event: React.TouchEvent) => {
    for (const touch of Array.from(event.changedTouches)) {
      const nextNote = touchNoteAt(touch);
      const prevNote = activeTouchesRef.current.get(touch.identifier);
      if (nextNote !== prevNote) {
        if (prevNote) stopKey(prevNote);
        if (nextNote) {
          activeTouchesRef.current.set(touch.identifier, nextNote);
          playKey(nextNote);
        } else {
          activeTouchesRef.current.delete(touch.identifier);
        }
      }
    }
  };

  const handleTouchEnd = (event: React.TouchEvent) => {
    for (const touch of Array.from(event.changedTouches)) {
      const prevNote = activeTouchesRef.current.get(touch.identifier);
      if (prevNote) {
        stopKey(prevNote);
        activeTouchesRef.current.delete(touch.identifier);
      }
    }
  };

  const expectedKeys = coachMode === 'wait' ? coach.expectedKeys : {};

  return (
    <div
      className="piano-page piano-landing-preview"
      onMouseEnter={() => { keyboardFocusedRef.current = true; }}
      onMouseLeave={() => { keyboardFocusedRef.current = false; }}
      onFocus={() => { keyboardFocusedRef.current = true; }}
    >
      {/* Top Coach Control Strip — Real modes from src/features/user/piano */}
      <div className="lpp-head">
        <div className="lpp-title-col">
          <div className="lpp-title-row">
            <h4>{song.title}</h4>
            <span className="lpp-range-pill">C3 – C5 · 2 quãng tám</span>
          </div>
          <p>
            Đang chạy trực tiếp bộ máy <strong>Grand Piano &amp; AI Coach</strong> — thử <em>Nghe mẫu</em>,{' '}
            <em>Chờ bấm phím</em> hoặc bấm trực tiếp phím đàn bên dưới.
          </p>
        </div>

        <div className="lpp-controls">
          <div className="lpp-mode-group" role="tablist" aria-label="Chế độ luyện tập Piano Coach">
            <button
              type="button"
              role="tab"
              aria-selected={coachMode === 'listen'}
              className={coachMode === 'listen' ? 'on' : ''}
              onClick={() => switchMode('listen')}
            >
              Nghe mẫu
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={coachMode === 'wait'}
              className={coachMode === 'wait' ? 'on' : ''}
              onClick={() => switchMode('wait')}
            >
              Chờ phím (Wait)
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={coachMode === 'flow'}
              className={coachMode === 'flow' ? 'on' : ''}
              onClick={() => switchMode('flow')}
            >
              Giữ nhịp (Flow)
            </button>
          </div>
        </div>
      </div>

      {/* Secondary Transport + Live Coach Telemetry Strip */}
      <div className="lpp-toolbar">
        <div className="lpp-transport">
          <button
            type="button"
            className="lpp-play-btn"
            onClick={handleTogglePlay}
            aria-label={playing ? 'Tạm dừng' : 'Phát bản mẫu'}
          >
            {playing ? '❚❚ Tạm dừng' : '▶ Phát mẫu'}
          </button>
          <button type="button" className="lpp-tool-btn" onClick={handleReset} title="Đặt lại từ đầu">
            ↺ Đặt lại
          </button>

          {coachMode !== 'listen' && (
            <div className="lpp-hand-group" role="group" aria-label="Chọn tay luyện tập">
              <button
                type="button"
                className={practiceHand === 'R' ? 'on' : ''}
                onClick={() => {
                  setPracticeHand('R');
                  coach.resetSession(0);
                }}
              >
                Tay phải
              </button>
              <button
                type="button"
                className={practiceHand === 'both' ? 'on' : ''}
                onClick={() => {
                  setPracticeHand('both');
                  coach.resetSession(0);
                }}
              >
                Hai tay
              </button>
            </div>
          )}

          <div className="lpp-speed-group" role="group" aria-label="Tốc độ phát">
            {[0.75, 0.9, 1].map(sp => (
              <button
                key={sp}
                type="button"
                className={Math.abs(speed - sp) < 0.02 ? 'on' : ''}
                onClick={() => changeSpeed(sp)}
              >
                {sp}x
              </button>
            ))}
          </div>
        </div>

        <div className="lpp-stats" aria-live="polite">
          {coachMode !== 'listen' ? (
            <>
              <span className="lpp-stat hi">
                Điểm <strong>{coach.liveStats.score}</strong>
              </span>
              <span className="lpp-stat">
                Chính xác <strong>{coach.liveStats.accuracy}%</strong>
              </span>
              <span className="lpp-stat">
                Chuỗi <strong>{coach.liveStats.streak}</strong>
              </span>
            </>
          ) : (
            <span className="lpp-stat">
              {playing ? 'Đang phát mẫu Grand Piano' : 'Sẵn sàng · Bấm Phát mẫu hoặc tự đàn'}
            </span>
          )}
        </div>
      </div>

      {/* Real MidiWaterfall + RisingWaterfall Canvas Stage */}
      <div className="lpp-waterfall-stage">
        <MidiWaterfall
          song={song}
          readTime={readTime}
          playing={playing}
          position={position}
          waiting={coachMode === 'wait' && waitPausedState}
          expectedKeys={expectedKeys}
          practiceHand={coachMode === 'listen' ? 'both' : practiceHand}
          feedback={coachMode === 'listen' ? null : coach.feedback}
        />
        <RisingWaterfall enabled={!playing && coachMode === 'listen'} controllerRef={risingRef} />

        {completedSummary && (
          <div className="lpp-complete-banner" role="status">
            <span>
              Hoàn tất bản mẫu · Điểm <strong>{completedSummary.scoreTotal}/100</strong> · Chính xác{' '}
              <strong>{completedSummary.pitchAccuracy}%</strong> · Chuỗi tối đa{' '}
              <strong>{completedSummary.maxStreak}</strong>
            </span>
            <button type="button" className="lpp-tool-btn" onClick={() => switchMode(coachMode)}>
              Chơi lại
            </button>
          </div>
        )}
      </div>

      {/* Real PianoKeyboard (.keyboard .top-keys / .bottom-keys) */}
      <div
        className="keyboard letters numbers velocity velocity-1"
        style={{ touchAction: 'none' }}
        onTouchStart={handleTouchStart}
        onTouchMove={handleTouchMove}
        onTouchEnd={handleTouchEnd}
        onTouchCancel={handleTouchEnd}
        role="group"
        aria-label="Bàn phím Piano tương tác C3 đến C5"
      >
        <div className="top-keys">
          {PREVIEW_KEYS.map(k => (
            <PianoKeyButton
              key={k.note}
              note={k.note}
              pressed={pressedKeys.has(k.note) || activePlaybackKeys.has(k.note)}
              hand={!pressedKeys.has(k.note) ? activePlaybackHands[k.note] : undefined}
              targetHand={expectedKeys[k.note]}
              velocity={activePlaybackVelocities[k.note] ?? 0.72}
              onPlay={playKey}
              onStop={stopKey}
              showEnharmonic={false}
              ariaLabelPrefix="Phím"
            />
          ))}
        </div>
        <div className="bottom-keys">
          {PREVIEW_KEYS.filter(k => !k.isBlack).map(k => (
            <PianoKeyButton
              key={k.note}
              note={k.note}
              pressed={pressedKeys.has(k.note) || activePlaybackKeys.has(k.note)}
              hand={!pressedKeys.has(k.note) ? activePlaybackHands[k.note] : undefined}
              targetHand={expectedKeys[k.note]}
              velocity={activePlaybackVelocities[k.note] ?? 0.72}
              onPlay={playKey}
              onStop={stopKey}
              showEnharmonic={false}
              ariaLabelPrefix="Phím"
            />
          ))}
        </div>
      </div>

      {/* Bottom Footnote + CTA to Full 88-Key Studio Piano */}
      <div className="lpp-foot">
        <span className="lpp-foot-hint">{lastNoteLabel}</span>
        <button type="button" className="lpp-open-full-btn" onClick={onOpenFullPiano}>
          Mở toàn bộ 88 phím &amp; Web MIDI →
        </button>
      </div>
    </div>
  );
}

export default LandingPianoCoachPreview;
