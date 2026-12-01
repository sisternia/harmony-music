import { colors } from '@/theme/colors';
import { visibleNoteRange, type PlaybackAudio } from '../hooks/usePianoPlayback';
import { midiNoteName, type PianoSong } from './transcription';

export type VideoAspect = '16:9' | '9:16';

const BLACK_PCS = new Set([1, 3, 6, 8, 10]);

export type ExportVideoOptions = {
  song: PianoSong;
  audio: PlaybackAudio & { getAudioStream?: () => MediaStream | null };
  aspect: VideoAspect;
  startSec: number;
  endSec: number;
  watermark: boolean;
  onProgress?: (pct: number) => void;
  signal?: AbortSignal;
};

type KeyRect = { pitch: number; x: number; w: number; isBlack: boolean };

function buildKeyboardLayout(width: number): { whites: KeyRect[]; blacks: KeyRect[]; byPitch: Map<number, KeyRect> } {
  const whites: KeyRect[] = [];
  const blacks: KeyRect[] = [];
  const byPitch = new Map<number, KeyRect>();
  let whiteCount = 0;
  for (let p = 21; p <= 108; p++) {
    if (!BLACK_PCS.has(p % 12)) whiteCount++;
  }
  const whiteW = width / whiteCount;
  const blackW = whiteW * 0.62;
  let wi = 0;
  for (let p = 21; p <= 108; p++) {
    const isBlack = BLACK_PCS.has(p % 12);
    if (!isBlack) {
      const rect: KeyRect = { pitch: p, x: wi * whiteW, w: whiteW, isBlack: false };
      whites.push(rect);
      byPitch.set(p, rect);
      wi++;
    } else {
      const rect: KeyRect = { pitch: p, x: wi * whiteW - blackW * 0.5, w: blackW, isBlack: true };
      blacks.push(rect);
      byPitch.set(p, rect);
    }
  }
  return { whites, blacks, byPitch };
}

function findChordAt(chords: { time: number; label: string }[], time: number): string {
  if (!chords.length || time < chords[0].time) return '';
  let lo = 0;
  let hi = chords.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >>> 1;
    if (chords[mid].time <= time) lo = mid;
    else hi = mid - 1;
  }
  return chords[lo].label;
}

function pickRecorderMime(): string {
  const candidates = [
    'video/webm;codecs=vp9,opus',
    'video/webm;codecs=vp8,opus',
    'video/webm',
  ];
  for (const mime of candidates) {
    if (typeof MediaRecorder !== 'undefined' && MediaRecorder.isTypeSupported(mime)) return mime;
  }
  return '';
}

export async function exportPianoCoverVideo(opts: ExportVideoOptions): Promise<Blob> {
  if (typeof window === 'undefined' || typeof MediaRecorder === 'undefined') {
    throw new Error('Trình duyệt hiện tại chưa hỗ trợ xuất video MediaRecorder.');
  }
  const { song, audio, aspect, watermark, onProgress, signal } = opts;
  const startSec = Math.max(0, Math.min(song.duration, opts.startSec));
  const endSec = Math.max(startSec + 1, Math.min(song.duration, opts.endSec));
  const clipDuration = endSec - startSec;

  await audio.preparePlayback();
  audio.allOff();

  const width = aspect === '16:9' ? 1280 : 720;
  const height = aspect === '16:9' ? 720 : 1280;
  const headerH = aspect === '16:9' ? 76 : 112;
  const keyboardH = aspect === '16:9' ? 128 : 168;
  const fallTop = headerH;
  const fallBottom = height - keyboardH;
  const fallH = fallBottom - fallTop;
  const leadSec = aspect === '16:9' ? 3.2 : 3.8;
  const pxPerSec = fallH / leadSec;

  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext('2d', { alpha: false });
  if (!ctx) throw new Error('Không thể khởi tạo bộ vẽ video Canvas 2D.');

  const kb = buildKeyboardLayout(width);
  const chords = song.chords ?? [];

  const videoStream = canvas.captureStream(30);
  const audioStream = audio.getAudioStream?.() ?? null;
  const tracks: MediaStreamTrack[] = [...videoStream.getVideoTracks()];
  if (audioStream) {
    tracks.push(...audioStream.getAudioTracks());
  }
  const combined = new MediaStream(tracks);
  const mimeType = pickRecorderMime();
  const recorder = new MediaRecorder(combined, {
    ...(mimeType ? { mimeType } : {}),
    videoBitsPerSecond: 3_500_000,
    audioBitsPerSecond: 160_000,
  });

  const chunks: Blob[] = [];
  recorder.ondataavailable = ev => {
    if (ev.data && ev.data.size > 0) chunks.push(ev.data);
  };

  const recordingDone = new Promise<Blob>((resolve, reject) => {
    recorder.onstop = () => resolve(new Blob(chunks, { type: mimeType || 'video/webm' }));
    recorder.onerror = () => reject(new Error('Xuất video gặp sự cố trong quá trình ghi hình.'));
  });

  const upcoming = song.notes.filter(n => n.end > startSec && n.start < endSec);
  let nextIdx = 0;
  const anchorAudio = audio.audioTime() + 0.08;
  const anchorPerf = performance.now() + 80;

  recorder.start(250);

  let raf = 0;
  let timer = 0;
  let aborted = false;

  const cleanup = () => {
    cancelAnimationFrame(raf);
    window.clearInterval(timer);
    audio.allOff();
    videoStream.getTracks().forEach(t => t.stop());
  };

  const onAbort = () => {
    aborted = true;
    cleanup();
    if (recorder.state !== 'inactive') recorder.stop();
  };
  signal?.addEventListener('abort', onAbort, { once: true });

  const scheduleTick = () => {
    if (aborted) return;
    const nowAudio = audio.audioTime();
    const songTime = startSec + Math.max(0, nowAudio - anchorAudio);
    const horizon = Math.min(endSec, songTime + 0.16);
    while (nextIdx < upcoming.length && upcoming[nextIdx].start <= horizon) {
      const note = upcoming[nextIdx++];
      const st = Math.max(startSec, note.start);
      const dur = Math.max(0.06, Math.min(endSec, note.end) - st);
      const when = Math.max(nowAudio, anchorAudio + (st - startSec));
      audio.scheduleNote(midiNoteName(note.pitch), dur, when, note.velocity / 127);
    }
  };
  timer = window.setInterval(scheduleTick, 30);
  scheduleTick();

  const drawFrame = () => {
    if (aborted) return;
    const elapsed = Math.max(0, (performance.now() - anchorPerf) / 1000);
    const now = Math.min(endSec, startSec + elapsed);

    // 1. Concert dark stage backdrop
    ctx.fillStyle = colors.instrumentBackground;
    ctx.fillRect(0, 0, width, height);

    // Subtle octave vertical guides
    ctx.strokeStyle = colors.instrumentSurface;
    ctx.lineWidth = 1;
    for (let oct = 1; oct <= 7; oct++) {
      const cKey = kb.byPitch.get((oct + 1) * 12);
      if (!cKey) continue;
      ctx.beginPath();
      ctx.moveTo(Math.round(cKey.x) + 0.5, fallTop);
      ctx.lineTo(Math.round(cKey.x) + 0.5, fallBottom);
      ctx.stroke();
    }

    // 2. Falling LH/RH notes + active pitch collection
    const activeHand = new Map<number, 'L' | 'R'>();
    const [from, to] = visibleNoteRange(song, now, leadSec);
    for (let i = from; i < to; i++) {
      const note = song.notes[i];
      const key = kb.byPitch.get(note.pitch);
      if (!key) continue;
      const keyEnd = note.keyEnd ?? note.end;
      if (keyEnd <= now) continue;
      if (note.start <= now && keyEnd > now) {
        activeHand.set(note.pitch, note.hand);
      }
      const rawBottom = fallBottom - (note.start - now) * pxPerSec;
      const rawTop = rawBottom - Math.max(6, (keyEnd - note.start) * pxPerSec);
      const top = Math.max(fallTop, rawTop);
      const bottom = Math.min(fallBottom, rawBottom);
      const barH = bottom - top;
      if (barH <= 1) continue;

      const isL = note.hand === 'L';
      const barW = Math.max(4, key.w * (key.isBlack ? 0.84 : 0.86));
      const x = key.x + (key.w - barW) * 0.5;
      const rad = Math.min(5, barW * 0.35, barH * 0.45);

      ctx.fillStyle = isL ? colors.leftHandLight : colors.rightHandLight;
      ctx.globalAlpha = 0.28;
      ctx.beginPath();
      ctx.roundRect(x - 2, Math.max(fallTop, top - 2), barW + 4, Math.min(fallBottom - top + 2, barH + 4), rad + 2);
      ctx.fill();

      ctx.globalAlpha = 1;
      ctx.fillStyle = isL ? colors.leftHand : colors.rightHand;
      ctx.beginPath();
      ctx.roundRect(x, top, barW, barH, rad);
      ctx.fill();
    }

    // Glowing hit line above keyboard
    ctx.fillStyle = colors.coral;
    ctx.fillRect(0, fallBottom - 2, width, 2);

    // 3. 88-Key Piano Keyboard
    for (const k of kb.whites) {
      const h = activeHand.get(k.pitch);
      ctx.fillStyle = h === 'L' ? colors.leftHand : h === 'R' ? colors.rightHand : colors.keyWhite;
      ctx.fillRect(k.x + 0.5, fallBottom, Math.max(1, k.w - 1), keyboardH);
    }
    const blackH = Math.round(keyboardH * 0.62);
    for (const k of kb.blacks) {
      const h = activeHand.get(k.pitch);
      ctx.fillStyle = h === 'L' ? colors.leftHandLight : h === 'R' ? colors.coral : colors.keyBlack;
      ctx.fillRect(k.x, fallBottom, k.w, blackH);
    }

    // 4. Studio Header (Title + BPM + Live Chord)
    ctx.fillStyle = colors.instrumentSurface;
    ctx.fillRect(0, 0, width, headerH);
    ctx.fillStyle = colors.instrumentText;
    ctx.font = `700 ${aspect === '16:9' ? 22 : 24}px system-ui, sans-serif`;
    ctx.textBaseline = 'middle';
    const titleClip = song.title.length > 44 ? `${song.title.slice(0, 42)}…` : song.title;
    ctx.fillText(titleClip, 24, headerH * 0.38);

    ctx.fillStyle = colors.instrumentTextMuted;
    ctx.font = '600 13px system-ui, sans-serif';
    ctx.fillText(`Piano · ♩ ${Math.round(song.bpm)} · ${song.meter}`, 24, headerH * 0.74);

    const chord = findChordAt(chords, now);
    if (chord) {
      ctx.fillStyle = colors.primary;
      ctx.beginPath();
      ctx.roundRect(width - 122, headerH * 0.22, 98, headerH * 0.56, 10);
      ctx.fill();
      ctx.fillStyle = colors.onPrimary;
      ctx.font = '700 20px system-ui, sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText(chord, width - 73, headerH * 0.5);
      ctx.textAlign = 'left';
    }

    // Hairline clip progress bar
    const frac = Math.min(1, elapsed / Math.max(0.1, clipDuration));
    ctx.fillStyle = colors.primary;
    ctx.fillRect(0, headerH - 3, width * frac, 3);

    // 5. Brand Watermark (Free tier viral loop)
    if (watermark) {
      const wmText = 'Harmony Auralis · AI Piano Studio';
      ctx.font = '700 14px system-ui, sans-serif';
      const tw = ctx.measureText(wmText).width;
      const wx = width - tw - 32;
      const wy = fallBottom - 36;
      ctx.fillStyle = colors.instrumentSurface;
      ctx.globalAlpha = 0.82;
      ctx.beginPath();
      ctx.roundRect(wx - 12, wy - 14, tw + 24, 28, 999);
      ctx.fill();
      ctx.globalAlpha = 1;
      ctx.fillStyle = colors.instrumentText;
      ctx.fillText(wmText, wx, wy);
    }

    onProgress?.(Math.min(99, Math.round(frac * 100)));

    if (elapsed >= clipDuration + 0.35) {
      cleanup();
      onProgress?.(100);
      if (recorder.state !== 'inactive') recorder.stop();
      return;
    }
    raf = requestAnimationFrame(drawFrame);
  };

  raf = requestAnimationFrame(drawFrame);
  const blob = await recordingDone;
  signal?.removeEventListener('abort', onAbort);
  if (aborted) throw new Error('Đã hủy xuất video.');
  return blob;
}

