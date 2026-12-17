import { api, type CoverView, type HandSize, type SourceView } from '../../studio/api';
import { exploreApi } from '../../explore/api';
import { composeApi } from '../../compose/api';
import type { PianoSong, SongNote } from './transcription';
import { normalizeMidiNotes } from './normalizeMidiNotes';
import { assignPianoHands } from './assignPianoHands';

const PIANO_LAUNCH_STORAGE_KEY = 'harmony-auralis:piano-launch';
export const PIANO_LAUNCH_EVENT = 'harmony-auralis-piano-launch';

export type PianoLaunchRequest = {
  projectId?: string;
  takeId?: string | null;
  shareToken?: string;
  exploreId?: string;
  compositionId?: string;
  handSize?: HandSize;
};

export function requestPianoPractice(req: PianoLaunchRequest) {
  if (typeof window === 'undefined') return;
  try {
    window.sessionStorage.setItem(PIANO_LAUNCH_STORAGE_KEY, JSON.stringify(req));
    window.dispatchEvent(new CustomEvent(PIANO_LAUNCH_EVENT, { detail: req }));
  } catch {
    // ignore storage failures
  }
}

export function consumePendingPianoLaunch(): PianoLaunchRequest | null {
  if (typeof window === 'undefined') return null;
  try {
    const params = new URLSearchParams(window.location.search);
    const qExplore = params.get('explore');
    if (qExplore) {
      window.sessionStorage.removeItem(PIANO_LAUNCH_STORAGE_KEY);
      const qHand = params.get('hand');
      const handSize: HandSize | undefined =
        qHand === 'small' || qHand === 'medium' || qHand === 'large' ? qHand : undefined;
      return { exploreId: qExplore, handSize };
    }
    const qCompose = params.get('composition');
    if (qCompose) {
      window.sessionStorage.removeItem(PIANO_LAUNCH_STORAGE_KEY);
      const qHand = params.get('hand');
      const handSize: HandSize | undefined =
        qHand === 'small' || qHand === 'medium' || qHand === 'large' ? qHand : undefined;
      return { compositionId: qCompose, handSize };
    }
    const qShare = params.get('share');
    if (qShare) {
      window.sessionStorage.removeItem(PIANO_LAUNCH_STORAGE_KEY);
      return { shareToken: qShare };
    }
    const qProject = params.get('project');
    if (qProject) {
      window.sessionStorage.removeItem(PIANO_LAUNCH_STORAGE_KEY);
      const qTake = params.get('take');
      return { projectId: qProject, takeId: qTake };
    }
    const raw = window.sessionStorage.getItem(PIANO_LAUNCH_STORAGE_KEY);
    if (!raw) return null;
    window.sessionStorage.removeItem(PIANO_LAUNCH_STORAGE_KEY);
    const parsed = JSON.parse(raw) as Partial<PianoLaunchRequest>;
    if (parsed && typeof parsed.exploreId === 'string' && parsed.exploreId) {
      return { exploreId: parsed.exploreId, handSize: parsed.handSize };
    }
    if (parsed && typeof parsed.compositionId === 'string' && parsed.compositionId) {
      return { compositionId: parsed.compositionId, handSize: parsed.handSize };
    }
    if (parsed && typeof parsed.shareToken === 'string' && parsed.shareToken) {
      return { shareToken: parsed.shareToken };
    }
    if (parsed && typeof parsed.projectId === 'string' && parsed.projectId) {
      return { projectId: parsed.projectId, takeId: parsed.takeId ?? null };
    }
  } catch {
    return null;
  }
  return null;
}

export async function loadCompositionIntoPianoSong(
  compositionId: string,
  handSize?: HandSize,
): Promise<PianoSong> {
  const bundle = await composeApi.play(compositionId, handSize);
  const srcView: SourceView | null = bundle.source
    ? {
        duration: bundle.cover.duration,
        groups: [],
        notes: [],
        beats: bundle.source.beats ?? [],
        downbeats: bundle.source.downbeats ?? [],
        chords: bundle.source.chords ?? [],
      }
    : null;
  const comp = bundle.composition;
  const sourceTag =
    bundle.midi_source === 'studio_take'
      ? 'Bản phối Studio'
      : bundle.midi_source === 'studio_source'
        ? 'MIDI Studio'
        : 'Đệm Piano AI';
  const song = takeProjectMidi(
    `${comp.title} · ${sourceTag}`,
    bundle.cover,
    srcView,
    bundle.musicxml ?? undefined,
  );
  return {
    ...song,
    id: `compose-${comp.id}-${Date.now()}`,
    bpm: comp.bpm || song.bpm,
    key: comp.key_label || song.key,
    projectId: comp.linked_project_id || null,
  };
}

export async function loadExploreIntoPianoSong(
  exploreId: string,
  handSize?: HandSize,
): Promise<PianoSong> {
  const bundle = await exploreApi.play(exploreId, handSize);
  const srcView: SourceView | null = bundle.source
    ? {
        duration: bundle.cover.duration,
        groups: [],
        notes: [],
        beats: bundle.source.beats ?? [],
        downbeats: bundle.source.downbeats ?? [],
        chords: bundle.source.chords ?? [],
      }
    : null;
  const item = bundle.item;
  const label = item.composer ? `${item.title} · ${item.composer}` : item.title;
  const song = takeProjectMidi(label, bundle.cover, srcView, bundle.musicxml ?? undefined);
  return {
    ...song,
    id: `explore-${item.id}-${Date.now()}`,
    bpm: item.bpm || song.bpm,
    key: item.key_label || song.key,
    exploreId: item.id,
    exploreMeta: {
      id: item.id,
      kind: item.kind,
      title: item.title,
      composer: item.composer,
      author: item.author_name,
      genre: item.genre,
      difficultyLevel: item.difficulty_level,
      keyLabel: item.key_label,
      topScore: item.top_score ?? null,
      totalPlayers: bundle.total_players ?? 0,
    },
  };
}

export async function loadSharedIntoPianoSong(shareToken: string): Promise<PianoSong> {
  const bundle = await api.getPublicShare(shareToken);
  const srcView: SourceView | null = bundle.source
    ? {
        duration: bundle.cover.duration,
        groups: [],
        notes: [],
        beats: bundle.source.beats ?? [],
        downbeats: bundle.source.downbeats ?? [],
        chords: bundle.source.chords ?? [],
      }
    : null;
  const label = bundle.share.subtitle
    ? `${bundle.share.title} · ${bundle.share.subtitle}`
    : bundle.share.title;
  const song = takeProjectMidi(label, bundle.cover, srcView, bundle.musicxml ?? undefined);
  return {
    ...song,
    shareMeta: {
      token: bundle.share.token,
      author: bundle.share.author,
      views: bundle.share.views,
      difficulty_level: bundle.share.difficulty_level,
      difficulty_score: bundle.share.difficulty_score,
      ergonomic_score: bundle.share.ergonomic_score,
    },
  };
}

export async function loadProjectIntoPianoSong(projectId: string, takeId?: string | null): Promise<PianoSong> {
  const detail = await api.project(projectId);
  if (takeId && takeId !== 'source') {
    const take = detail.takes.find(item => item.id === takeId);
    if (!take || take.state !== 'done') {
      throw new Error('Bản phối (Take) này chưa hoàn tất để mở trên đàn Piano.');
    }
    const [cover, source, musicXml] = await Promise.all([
      api.takeView(detail.id, take.id),
      detail.source ? api.sourceView(detail.id).catch(() => null) : Promise.resolve(null),
      take.score?.state === 'done'
        ? api.scoreXml(detail.id, take.id, { fingering: true, handSize: take.hand_size ?? 'medium' }).catch(() => undefined)
        : Promise.resolve(undefined),
    ]);
    return {
      ...takeProjectMidi(`${detail.title} · ${take.name || `Take ${take.number}`}`, cover, source, musicXml),
      projectId: detail.id,
      takeId: take.id,
    };
  }
  if (!detail.source) {
    throw new Error('Dự án này chưa có MIDI gốc để mở trên đàn Piano.');
  }
  const source = await api.sourceView(detail.id);
  return {
    ...sourceProjectMidi(detail.title, source),
    projectId: detail.id,
    takeId: 'source',
  };
}

function inferTempoAndMeter(source?: SourceView | null): { bpm: number; meter: string } {
  if (!source?.beats?.length) return { bpm: 120, meter: '4/4' };
  const intervals: number[] = [];
  for (let i = 1; i < Math.min(source.beats.length, 200); i++) {
    const dt = source.beats[i] - source.beats[i - 1];
    if (dt > 0.18 && dt < 2.0) intervals.push(dt);
  }
  intervals.sort((a, b) => a - b);
  const medianDt = intervals.length ? intervals[intervals.length >> 1] : 0.5;
  const bpm = Math.max(30, Math.min(260, Math.round(60 / medianDt)));

  let beatsPerBar = 4;
  if (source.downbeats && source.downbeats.length >= 2) {
    const counts: number[] = [];
    for (let i = 0; i < Math.min(source.downbeats.length - 1, 24); i++) {
      const a = source.downbeats[i] - 0.05;
      const b = source.downbeats[i + 1] - 0.05;
      let count = 0;
      for (const beat of source.beats) {
        if (beat >= a && beat < b) count++;
        else if (beat >= b) break;
      }
      if (count >= 2 && count <= 12) counts.push(count);
    }
    if (counts.length) {
      counts.sort((a, b) => a - b);
      beatsPerBar = counts[counts.length >> 1];
    }
  }
  return { bpm, meter: `${beatsPerBar}/4` };
}

function songFromNotes(
  title: string,
  notes: SongNote[],
  duration: number,
  source?: SourceView | null,
  musicXml?: string,
): PianoSong {
  if (!notes.length) throw new Error('Project này không có nốt MIDI.');
  const pianoNotes = assignPianoHands(normalizeMidiNotes(notes));
  const { bpm, meter } = inferTempoAndMeter(source);
  const chords = source?.chords?.map(([time, label]) => ({ time, label })) ?? [];
  return {
    id: `project-midi-${Date.now()}`,
    midiRoll: true,
    title,
    duration: Math.max(duration, ...pianoNotes.map(note => note.end)),
    bpm,
    meter,
    key: '',
    beats: source?.beats,
    downbeats: source?.downbeats,
    musicXml,
    notes: pianoNotes,
    chords,
    pages: [],
    timeline: [],
    originalAudio: null,
    downloads: {},
    notice: '',
  };
}

export function sourceProjectMidi(title: string, view: SourceView): PianoSong {
  const notes: SongNote[] = view.notes.map(([start, duration, pitch, velocity], index) => ({
    id: `source-${index}`,
    pitch,
    start,
    end: start + duration,
    keyEnd: start + duration,
    velocity,
    hand: pitch < 60 ? 'L' : 'R',
  }));
  return songFromNotes(`${title} · Source MIDI`, notes, view.duration, view);
}

export function takeProjectMidi(
  title: string,
  view: CoverView,
  sourceView?: SourceView | null,
  musicXml?: string,
): PianoSong {
  const notes: SongNote[] = view.notes.map(([start, duration, pitch, velocity, sustainEnd], index) => ({
    id: `take-${index}`,
    pitch,
    start,
    end: Math.max(start + duration, sustainEnd),
    keyEnd: start + duration,
    velocity,
    hand: pitch < 60 ? 'L' : 'R',
  }));
  return songFromNotes(title, notes, view.duration, sourceView, musicXml);
}
