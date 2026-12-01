import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { midiNoteName, type PianoSong, type SongNote } from '../utils/transcription';

export type CoachMode = 'listen' | 'wait' | 'flow';
export type PracticeHand = 'both' | 'R' | 'L';
export type LoopRange = { start: number; end: number } | null;

export type WeakSpot = {
  start: number;
  end: number;
  misses: number;
  label: string;
};

export type CoachFeedback = {
  kind: 'perfect' | 'good' | 'early' | 'late' | 'wrong';
  text: string;
  note: string;
  at: number;
};

export type CoachSummary = {
  mode: 'wait' | 'flow';
  practiceHand: PracticeHand;
  speed: number;
  scoreTotal: number;
  pitchAccuracy: number;
  timingAccuracy: number;
  avgTimingMs: number;
  hits: number;
  misses: number;
  extraNotes: number;
  maxStreak: number;
  durationSec: number;
  weakSpots: WeakSpot[];
};

type WaitSlice = {
  time: number;
  pitches: number[];
  hands: Record<string, 'L' | 'R'>;
};

const NOTE_SEMITONES: Record<string, number> = {
  C: 0, 'C#': 1, Db: 1, D: 2, 'D#': 3, Eb: 3, E: 4,
  F: 5, 'F#': 6, Gb: 6, G: 7, 'G#': 8, Ab: 8, A: 9, 'A#': 10, Bb: 10, B: 11,
};

export function noteNameToPitch(name: string): number | null {
  const m = /^([A-Ga-g][#b]?)(-?\d+)$/.exec(name.trim());
  if (!m) return null;
  const semi = NOTE_SEMITONES[m[1][0].toUpperCase() + (m[1][1] ?? '')];
  if (semi === undefined) return null;
  return (Number(m[2]) + 1) * 12 + semi;
}

function fmtClock(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

function buildWaitSlices(notes: SongNote[], hand: PracticeHand): WaitSlice[] {
  const filtered = notes
    .filter(n => hand === 'both' || n.hand === hand)
    .sort((a, b) => a.start - b.start || a.pitch - b.pitch);
  const slices: WaitSlice[] = [];
  for (const n of filtered) {
    const last = slices[slices.length - 1];
    if (last && n.start - last.time <= 0.055) {
      if (!last.pitches.includes(n.pitch)) last.pitches.push(n.pitch);
      last.hands[midiNoteName(n.pitch)] = n.hand;
    } else {
      slices.push({
        time: n.start,
        pitches: [n.pitch],
        hands: { [midiNoteName(n.pitch)]: n.hand },
      });
    }
  }
  return slices;
}

function computeWeakSpots(errorTimes: number[], duration: number): WeakSpot[] {
  if (!errorTimes.length) return [];
  const binSec = 4;
  const counts = new Map<number, number>();
  for (const t of errorTimes) {
    const bin = Math.max(0, Math.floor(t / binSec));
    counts.set(bin, (counts.get(bin) ?? 0) + 1);
  }
  return [...counts.entries()]
    .sort((a, b) => b[1] - a[1] || a[0] - b[0])
    .slice(0, 3)
    .map(([bin, misses]) => {
      const start = Math.max(0, bin * binSec);
      const end = Math.min(Math.max(duration, start + binSec), (bin + 1) * binSec);
      return {
        start: Math.round(start * 10) / 10,
        end: Math.round(end * 10) / 10,
        misses,
        label: `${fmtClock(start)} – ${fmtClock(end)}`,
      };
    });
}

export function usePianoCoach({
  song,
  mode,
  practiceHand,
  speed,
  playing,
  readTime,
  position,
  loopRange,
  waiting,
  setWaiting,
  onSeek,
  onComplete,
}: {
  song: PianoSong;
  mode: CoachMode;
  practiceHand: PracticeHand;
  speed: number;
  playing: boolean;
  readTime: () => number;
  position: number;
  loopRange: LoopRange;
  waiting: boolean;
  setWaiting: (value: boolean) => void;
  onSeek: (sec: number) => void;
  onComplete?: (summary: CoachSummary) => void;
}) {
  const waitSlices = useMemo(() => buildWaitSlices(song.notes, practiceHand), [song.notes, practiceHand]);
  const flowNotes = useMemo(
    () => song.notes.filter(n => practiceHand === 'both' || n.hand === practiceHand).sort((a, b) => a.start - b.start),
    [song.notes, practiceHand],
  );

  const [expectedKeys, setExpectedKeys] = useState<Record<string, 'L' | 'R'>>({});
  const [feedback, setFeedback] = useState<CoachFeedback | null>(null);
  const [liveStats, setLiveStats] = useState({
    score: 100,
    accuracy: 100,
    streak: 0,
    maxStreak: 0,
    hits: 0,
    misses: 0,
    extraNotes: 0,
    avgTimingMs: 0,
  });

  const stepIdxRef = useRef(0);
  const matchedInSliceRef = useRef<Set<number>>(new Set());
  const waitStartMsRef = useRef(0);
  const flowMatchedRef = useRef<Set<string>>(new Set());
  const flowMissedRef = useRef<Set<string>>(new Set());
  const statsRef = useRef({
    hits: 0,
    misses: 0,
    extraNotes: 0,
    streak: 0,
    maxStreak: 0,
    timingSumMs: 0,
    timingCount: 0,
    startedAtMs: 0,
    errorTimes: [] as number[],
  });
  const onCompleteRef = useRef(onComplete);
  useEffect(() => {
    onCompleteRef.current = onComplete;
  }, [onComplete]);

  const computeSummary = useCallback((): CoachSummary => {
    const s = statsRef.current;
    const denom = Math.max(1, s.hits + s.misses + s.extraNotes * 0.5);
    const pitchAccuracy = s.hits + s.misses + s.extraNotes === 0 ? 100 : Math.min(100, (s.hits / denom) * 100);
    const avgTimingMs = s.timingCount > 0 ? s.timingSumMs / s.timingCount : 0;
    const timingAccuracy =
      mode === 'flow'
        ? Math.max(0, Math.min(100, 100 - Math.max(0, avgTimingMs - 35) * 0.45))
        : Math.max(0, Math.min(100, 100 - (s.extraNotes / Math.max(1, s.hits)) * 45));
    const scoreTotal = Math.round(0.65 * pitchAccuracy + 0.35 * timingAccuracy);
    const durationSec = s.startedAtMs > 0 ? Math.max(0, (performance.now() - s.startedAtMs) / 1000) : 0;
    return {
      mode: mode === 'flow' ? 'flow' : 'wait',
      practiceHand,
      speed,
      scoreTotal: Math.max(0, Math.min(100, scoreTotal)),
      pitchAccuracy: Math.round(pitchAccuracy * 10) / 10,
      timingAccuracy: Math.round(timingAccuracy * 10) / 10,
      avgTimingMs: Math.round(avgTimingMs * 10) / 10,
      hits: s.hits,
      misses: s.misses,
      extraNotes: s.extraNotes,
      maxStreak: s.maxStreak,
      durationSec: Math.round(durationSec * 10) / 10,
      weakSpots: computeWeakSpots(s.errorTimes, song.duration),
    };
  }, [mode, practiceHand, speed, song.duration]);

  const publishStats = useCallback(() => {
    const sum = computeSummary();
    setLiveStats({
      score: sum.scoreTotal,
      accuracy: Math.round(sum.pitchAccuracy),
      streak: statsRef.current.streak,
      maxStreak: sum.maxStreak,
      hits: sum.hits,
      misses: sum.misses,
      extraNotes: sum.extraNotes,
      avgTimingMs: Math.round(sum.avgTimingMs),
    });
  }, [computeSummary]);

  const syncCursorToTime = useCallback(
    (timeSec: number) => {
      let idx = 0;
      while (idx < waitSlices.length && waitSlices[idx].time < timeSec - 0.04) idx++;
      stepIdxRef.current = idx;
      matchedInSliceRef.current = new Set();
      setWaiting(false);
      setExpectedKeys({});
    },
    [waitSlices, setWaiting],
  );

  const resetSession = useCallback(
    (seekToSec?: number) => {
      statsRef.current = {
        hits: 0,
        misses: 0,
        extraNotes: 0,
        streak: 0,
        maxStreak: 0,
        timingSumMs: 0,
        timingCount: 0,
        startedAtMs: performance.now(),
        errorTimes: [],
      };
      flowMatchedRef.current = new Set();
      flowMissedRef.current = new Set();
      setFeedback(null);
      const startAt = seekToSec ?? loopRange?.start ?? 0;
      syncCursorToTime(startAt);
      publishStats();
    },
    [loopRange, publishStats, syncCursorToTime],
  );

  // Sync Wait Mode step pointer whenever user explicitly seeks or switches mode/hand
  useEffect(() => {
    const t = window.setTimeout(() => {
      syncCursorToTime(position);
      if (mode === 'listen') {
        setWaiting(false);
        setExpectedKeys({});
      } else if (statsRef.current.startedAtMs === 0) {
        statsRef.current.startedAtMs = performance.now();
      }
    }, 0);
    return () => window.clearTimeout(t);
  }, [position, mode, practiceHand, syncCursorToTime, setWaiting]);

  // Real-time monitoring loop for Wait Mode freeze + Flow Mode miss sweep + A-B loop wrap
  useEffect(() => {
    if (mode === 'listen' || !playing) return;
    if (statsRef.current.startedAtMs === 0) statsRef.current.startedAtMs = performance.now();

    const interval = window.setInterval(() => {
      const now = readTime();

      if (loopRange && loopRange.end > loopRange.start + 0.5 && now >= loopRange.end) {
        flowMatchedRef.current.clear();
        flowMissedRef.current.clear();
        syncCursorToTime(loopRange.start);
        onSeek(loopRange.start);
        return;
      }

      if (mode === 'wait') {
        const idx = stepIdxRef.current;
        if (idx >= waitSlices.length) {
          setWaiting(false);
          setExpectedKeys({});
          return;
        }
        const slice = waitSlices[idx];
        if (now >= slice.time - 0.03) {
          if (!waiting) {
            waitStartMsRef.current = performance.now();
            setWaiting(true);
          }
          const remaining: Record<string, 'L' | 'R'> = {};
          for (const p of slice.pitches) {
            if (!matchedInSliceRef.current.has(p)) {
              const nm = midiNoteName(p);
              remaining[nm] = slice.hands[nm] ?? 'R';
            }
          }
          setExpectedKeys(remaining);
        }
      } else if (mode === 'flow') {
        let addedMiss = false;
        for (const n of flowNotes) {
          if (n.start > now - 0.3) break;
          if (loopRange && (n.start < loopRange.start - 0.05 || n.start > loopRange.end)) continue;
          if (!flowMatchedRef.current.has(n.id) && !flowMissedRef.current.has(n.id)) {
            flowMissedRef.current.add(n.id);
            statsRef.current.misses += 1;
            statsRef.current.streak = 0;
            statsRef.current.errorTimes.push(n.start);
            addedMiss = true;
          }
        }
        if (addedMiss) publishStats();
      }
    }, 25);

    return () => window.clearInterval(interval);
  }, [mode, playing, readTime, waitSlices, flowNotes, waiting, setWaiting, loopRange, onSeek, publishStats, syncCursorToTime]);

  // Fire completion summary automatically when playback reaches end of song in Coach mode
  const completedRef = useRef(false);
  useEffect(() => {
    if (mode === 'listen') {
      completedRef.current = false;
      return;
    }
    if (!playing && position >= song.duration - 0.15 && statsRef.current.hits + statsRef.current.misses >= 3 && !completedRef.current) {
      completedRef.current = true;
      onCompleteRef.current?.(computeSummary());
    } else if (playing) {
      completedRef.current = false;
    }
  }, [mode, playing, position, song.duration, computeSummary]);

  const handleUserNoteOn = useCallback(
    (noteName: string) => {
      if (mode === 'listen') return;
      const pitch = noteNameToPitch(noteName);
      if (pitch === null) return;
      if (statsRef.current.startedAtMs === 0) statsRef.current.startedAtMs = performance.now();
      const now = readTime();

      if (mode === 'wait') {
        const idx = stepIdxRef.current;
        if (idx >= waitSlices.length) return;
        const slice = waitSlices[idx];
        // Allow slightly early press (up to 0.45s before cursor hits the slice) so fluent players never feel stuck!
        if (now < slice.time - 0.45) return;

        if (slice.pitches.includes(pitch) && !matchedInSliceRef.current.has(pitch)) {
          matchedInSliceRef.current.add(pitch);
          statsRef.current.hits += 1;
          statsRef.current.streak += 1;
          statsRef.current.maxStreak = Math.max(statsRef.current.maxStreak, statsRef.current.streak);
          const waitDelay = waiting ? Math.max(0, performance.now() - waitStartMsRef.current) : 0;
          statsRef.current.timingSumMs += Math.min(400, waitDelay);
          statsRef.current.timingCount += 1;

          const allMatched = slice.pitches.every(p => matchedInSliceRef.current.has(p));
          if (allMatched) {
            stepIdxRef.current += 1;
            matchedInSliceRef.current = new Set();
            setWaiting(false);
            setExpectedKeys({});
          } else {
            const remaining: Record<string, 'L' | 'R'> = {};
            for (const p of slice.pitches) {
              if (!matchedInSliceRef.current.has(p)) {
                const nm = midiNoteName(p);
                remaining[nm] = slice.hands[nm] ?? 'R';
              }
            }
            setExpectedKeys(remaining);
          }
          setFeedback({ kind: 'perfect', text: `✓ Đúng ${noteName}`, note: noteName, at: performance.now() });
          publishStats();
        } else if (!slice.pitches.includes(pitch)) {
          statsRef.current.extraNotes += 1;
          statsRef.current.streak = 0;
          statsRef.current.errorTimes.push(slice.time);
          const expectedLabel = slice.pitches.map(midiNoteName).join(' + ');
          setFeedback({
            kind: 'wrong',
            text: `✗ ${noteName} (cần ${expectedLabel})`,
            note: noteName,
            at: performance.now(),
          });
          publishStats();
        }
        return;
      }

      // Flow Challenge Mode: match nearest unmatched target note of same pitch within ±0.28s
      let bestNote: SongNote | null = null;
      let bestAbs = 0.28;
      for (const n of flowNotes) {
        if (n.start > now + 0.28) break;
        if (n.start < now - 0.28) continue;
        if (n.pitch !== pitch || flowMatchedRef.current.has(n.id)) continue;
        const dist = Math.abs(now - n.start);
        if (dist < bestAbs) {
          bestAbs = dist;
          bestNote = n;
        }
      }

      if (bestNote) {
        flowMatchedRef.current.add(bestNote.id);
        const signedMs = Math.round(((now - bestNote.start) / Math.max(0.25, speed)) * 1000);
        const absMs = Math.abs(signedMs);
        statsRef.current.hits += 1;
        statsRef.current.streak += 1;
        statsRef.current.maxStreak = Math.max(statsRef.current.maxStreak, statsRef.current.streak);
        statsRef.current.timingSumMs += absMs;
        statsRef.current.timingCount += 1;

        if (absMs <= 70) {
          setFeedback({ kind: 'perfect', text: `Hoàn hảo! (${noteName})`, note: noteName, at: performance.now() });
        } else if (absMs <= 150) {
          setFeedback({ kind: 'good', text: `Tốt ${signedMs > 0 ? `+${signedMs}` : signedMs}ms`, note: noteName, at: performance.now() });
        } else {
          setFeedback({
            kind: signedMs < 0 ? 'early' : 'late',
            text: `${signedMs < 0 ? 'Hơi sớm' : 'Hơi chậm'} ${signedMs > 0 ? `+${signedMs}` : signedMs}ms`,
            note: noteName,
            at: performance.now(),
          });
        }
        publishStats();
      } else {
        statsRef.current.extraNotes += 1;
        statsRef.current.streak = 0;
        statsRef.current.errorTimes.push(now);
        setFeedback({ kind: 'wrong', text: `Sai nốt ${noteName}`, note: noteName, at: performance.now() });
        publishStats();
      }
    },
    [mode, readTime, waitSlices, waiting, setWaiting, flowNotes, speed, publishStats],
  );

  return {
    waiting,
    expectedKeys,
    feedback,
    liveStats,
    handleUserNoteOn,
    resetSession,
    computeSummary,
  };
}

