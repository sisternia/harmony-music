import { useCallback, useEffect, useRef, useState } from 'react';
import { lowerNoteIndex, midiNoteName, type PianoSong, type SongNote } from '../utils/transcription';

export type PlaybackAudio = {
  isReady: boolean;
  preparePlayback: () => Promise<void>;
  audioTime: () => number;
  scheduleNote: (note: string, duration: number, time: number, velocity: number) => void;
  allOff: () => void;
  getAudioStream?: () => MediaStream | null;
};

export type PlaybackOptions = {
  /** Hold clock & scheduling cleanly when AI Coach Wait Mode awaits player input */
  waitPaused?: boolean;
  /** Mute a specific hand ('both' | 'R' | 'L') so the player hears themselves while backing hand auto-plays */
  muteHand?: 'none' | 'both' | 'R' | 'L';
  /** Optional A-B loop range for focused Smart Drill practice */
  loopRange?: { start: number; end: number } | null;
  /** Optional initial playback speed multiplier (e.g. 0.75, 0.85, 1) */
  initialSpeed?: number;
};

export function usePianoPlayback(song: PianoSong, audio: PlaybackAudio, options?: PlaybackOptions) {
  const waitPaused = Boolean(options?.waitPaused);
  const muteHand = options?.muteHand ?? 'none';
  const loopStart = options?.loopRange?.start ?? null;
  const loopEnd = options?.loopRange?.end ?? null;
  const [playing, setPlaying] = useState(false);
  const [position, setPosition] = useState(0);
  const [speed, setSpeed] = useState(options?.initialSpeed ?? 1);
  const [seekVersion, setSeekVersion] = useState(0);
  const [error, setError] = useState('');
  const cursor = useRef(0);
  const requested = useRef(0);
  const mounted = useRef(true);
  const running = useRef<{ offset: number; anchor: number; speed: number } | null>(null);
  const notes = song.notes;
  const { audioTime, scheduleNote, allOff, preparePlayback } = audio;
  const readTime = useCallback(() => {
    const state = running.current;
    if (state) {
      cursor.current = Math.min(song.duration, Math.max(state.offset,
        state.offset + (audioTime() - state.anchor) * state.speed));
    }
    return cursor.current;
  }, [audioTime, song.duration]);

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  const waitPausedRef = useRef(waitPaused);
  useEffect(() => {
    waitPausedRef.current = waitPaused;
  }, [waitPaused]);

  useEffect(() => {
    if (!playing || waitPaused) return;
    const offset = readTime();
    const anchor = audioTime() + 0.04;
    running.current = { offset, anchor, speed };
    // Include notes spanning a seek point; audio and visuals share the same clock.
    const upcoming = notes.filter(note => note.end > offset);
    let next = 0;
    const tick = () => {
      const now = audioTime();
      readTime();
      const horizon = offset + (now + 0.12 - anchor) * speed;
      while (next < upcoming.length && upcoming[next].start <= horizon) {
        const note = upcoming[next++];
        const muted = muteHand === 'both' || (muteHand !== 'none' && note.hand === muteHand);
        if (muted) continue;
        const start = Math.max(offset, note.start);
        const velGain = muteHand === 'none' ? 1 : 0.72;
        scheduleNote(midiNoteName(note.pitch), (note.end - start) / speed,
          Math.max(now, anchor + (start - offset) / speed), (note.velocity / 127) * velGain);
      }
      if (loopStart !== null && loopEnd !== null && loopEnd > loopStart + 0.5 && cursor.current >= loopEnd) {
        allOff();
        running.current = null;
        cursor.current = loopStart;
        setPosition(loopStart);
        setSeekVersion(v => v + 1);
        return;
      }
      if (cursor.current >= song.duration) {
        setPlaying(false);
        setPosition(song.duration);
      }
    };
    tick();
    const timer = setInterval(tick, 25);
    return () => {
      clearInterval(timer);
      readTime();
      running.current = null;
      if (!waitPausedRef.current) allOff();
    };
  }, [playing, waitPaused, muteHand, loopStart, loopEnd, position, speed, seekVersion, song.duration, notes, audioTime, scheduleNote, allOff, readTime]);

  const pause = useCallback(() => {
    requested.current++;
    readTime();
    running.current = null;
    setPlaying(false);
    setPosition(cursor.current);
    allOff();
  }, [allOff, readTime]);

  const stop = useCallback(() => {
    requested.current++;
    running.current = null;
    cursor.current = 0;
    setPlaying(false);
    setPosition(0);
    allOff();
  }, [allOff]);

  const play = useCallback(async () => {
    const request = ++requested.current;
    setError('');
    try {
      await preparePlayback();
      if (!mounted.current || request !== requested.current) return;
      if (cursor.current >= song.duration) {
        cursor.current = 0;
        setPosition(0);
      }
      setPlaying(true);
    } catch (reason) {
      if (mounted.current) setError(reason instanceof Error ? reason.message : 'Không phát được piano.');
    }
  }, [preparePlayback, song.duration]);

  const seek = useCallback((value: number) => {
    allOff();
    running.current = null;
    cursor.current = Math.min(song.duration, Math.max(0, value));
    setPosition(cursor.current);
    setSeekVersion(value => value + 1);
  }, [allOff, song.duration]);

  const changeSpeed = useCallback((value: number) => {
    readTime();
    setPosition(cursor.current);
    setSpeed(value);
  }, [readTime]);

  useEffect(() => {
    const hidden = () => { if (document.hidden) pause(); };
    document.addEventListener('visibilitychange', hidden);
    return () => document.removeEventListener('visibilitychange', hidden);
  }, [pause]);

  return { playing, cursor, readTime, position, speed, error, play, pause, stop, seek, changeSpeed };
}

const prefixEndCache = new WeakMap<SongNote[], Float64Array>();

export function visibleNoteRange(song: PianoSong, time: number, lead: number) {
  let prefixEnds = prefixEndCache.get(song.notes);
  if (!prefixEnds) {
    prefixEnds = new Float64Array(song.notes.length);
    let maximum = -Infinity;
    for (let index = 0; index < song.notes.length; index++) {
      maximum = Math.max(maximum, song.notes[index].end);
      prefixEnds[index] = maximum;
    }
    prefixEndCache.set(song.notes, prefixEnds);
  }
  let low = 0;
  let high = prefixEnds.length;
  while (low < high) {
    const middle = (low + high) >>> 1;
    if (prefixEnds[middle] <= time) low = middle + 1;
    else high = middle;
  }
  return [low, lowerNoteIndex(song.notes, time + lead)] as const;
}
