import {
  resolveMediaPlaybackUrl,
  studioApiUrl,
  studioJson,
  studioRequest,
  type CoverView,
  type CreditPricingMeta,
  type HandSize,
  type ProjectDetail,
  type SongscriptionItem,
} from "../../studio/api";

export type CompositionSection = {
  tag: string;
  lines: string[];
};

export type CompositionJobInfo = {
  id: string;
  kind?: "compose_song" | "compose_lyrics" | string;
  state: "queued" | "running" | "done" | "error" | "cancelled";
  progress: number | null;
  message: string;
  log: string[];
};

export type CompositionLinkedProject = {
  id: string;
  title: string;
  has_source: boolean;
  transcribe_state: string | null;
  takes_count: number;
  done_takes_count: number;
  latest_done_take_id: string | null;
  busy: boolean;
};

export type CompositionItem = {
  id: string;
  owner_id: number | null;
  owner_email: string;
  title: string;
  topic: string;
  language: string;
  line_count: number;
  genre: string;
  mood: string;
  vocal_style: string;
  instrumental: boolean;
  duration_sec: number;
  actual_duration_sec: number | null;
  bpm: number;
  key_label: string;
  chords: string[];
  style_tags: string;
  lyrics_text: string;
  sections: CompositionSection[];
  audio_filename: string;
  piano_midi_filename: string;
  has_audio: boolean;
  has_piano_midi: boolean;
  audio_url: string | null;
  seed: number;
  lyrics_model: string;
  music_model: string;
  state: "draft" | "writing_lyrics" | "queued" | "running" | "done" | "error" | "cancelled";
  error: string | null;
  linked_project_id: string;
  linked_songscription_id: string;
  linked_project: CompositionLinkedProject | null;
  job: CompositionJobInfo | null;
  lyrics_credit_cost: number;
  song_credit_cost: number;
  created_at: string;
  updated_at: string;
};

export type ComposeOption = {
  id: string;
  label: string;
  native?: string;
  tags?: string;
  bpm?: number;
  key?: string;
  chords?: string[];
};

export type ComposeTopicIdea = {
  title: string;
  topic: string;
  language: string;
  genre: string;
  mood: string;
  line_count: number;
  duration_sec: number;
};

export type ComposePresetsResponse = {
  languages: ComposeOption[];
  genres: ComposeOption[];
  moods: ComposeOption[];
  vocal_styles: ComposeOption[];
  keys: string[];
  topic_ideas: ComposeTopicIdea[];
  limits: {
    min_lines: number;
    max_lines: number;
    min_duration_sec: number;
    max_duration_sec: number;
    min_bpm: number;
    max_bpm: number;
  };
  models: {
    lyrics_model: string;
    lyrics_license: string;
    music_model: string;
    music_license: string;
  };
  credit_pricing: CreditPricingMeta;
  compute_backend: string;
  commercial_safe_mode: boolean;
};

export type ComposePlayBundle = {
  composition: CompositionItem;
  midi_source: "studio_take" | "studio_source" | "piano_guide";
  cover: CoverView;
  source?: {
    beats: number[];
    downbeats: number[];
    chords: [number, string][];
  };
  musicxml?: string | null;
  fingering_summary?: Record<string, unknown> | null;
  audio_url?: string | null;
};

export type ComposeLyricsInput = {
  topic: string;
  section_tags?: string[];
  language: string;
  line_count: number;
  genre: string;
  mood: string;
  vocal_style: string;
  instrumental: boolean;
  duration_sec: number;
  composition_id?: string | null;
};

export type CompositionCreateInput = {
  title: string;
  topic?: string;
  language: string;
  line_count: number;
  genre: string;
  mood: string;
  vocal_style: string;
  instrumental: boolean;
  duration_sec: number;
  bpm: number;
  key_label: string;
  chords: string[];
  style_tags: string;
  lyrics_text: string;
};

export type CompositionGenerateInput = Partial<CompositionCreateInput> & {
  seed?: number;
  inference_steps?: number;
};

export const FALLBACK_LANGUAGES: ComposeOption[] = [
  { id: "vi", label: "Tiếng Việt", native: "Tiếng Việt" },
  { id: "en", label: "Tiếng Anh", native: "English" },
  { id: "ja", label: "Tiếng Nhật", native: "日本語" },
  { id: "ko", label: "Tiếng Hàn", native: "한국어" },
  { id: "zh", label: "Tiếng Trung", native: "中文" },
  { id: "fr", label: "Tiếng Pháp", native: "Français" },
  { id: "es", label: "Tiếng Tây Ban Nha", native: "Español" },
  { id: "de", label: "Tiếng Đức", native: "Deutsch" },
];

export const FALLBACK_GENRES: ComposeOption[] = [
  { id: "ballad", label: "Ballad Piano", bpm: 76, key: "C major", chords: ["C", "G", "Am", "F"] },
  { id: "pop", label: "Pop Hiện đại", bpm: 108, key: "G major", chords: ["G", "D", "Em", "C"] },
  { id: "acoustic", label: "Acoustic / Indie", bpm: 92, key: "D major", chords: ["D", "A", "Bm", "G"] },
  { id: "lofi", label: "Lo-fi / Chill", bpm: 80, key: "F major", chords: ["Fmaj7", "Em7", "Dm7", "Cmaj7"] },
  { id: "anime", label: "Anime / J-Pop", bpm: 134, key: "A minor", chords: ["F", "G", "Em", "Am"] },
  { id: "rnb", label: "R&B / Soul", bpm: 88, key: "Eb major", chords: ["Eb", "Cm", "Ab", "Bb"] },
  { id: "edm", label: "EDM / Synthpop", bpm: 124, key: "E minor", chords: ["Em", "C", "G", "D"] },
  { id: "classical", label: "Cổ điển / Neoclassical", bpm: 72, key: "D minor", chords: ["Dm", "Bb", "F", "C"] },
];

export const FALLBACK_MOODS: ComposeOption[] = [
  { id: "emotional", label: "Sâu lắng & Cảm xúc" },
  { id: "romantic", label: "Lãng mạn & Ngọt ngào" },
  { id: "uplifting", label: "Tươi sáng & Tích cực" },
  { id: "nostalgic", label: "Hoài niệm & Dịu nhẹ" },
  { id: "epic", label: "Hào hùng & Bùng nổ" },
  { id: "chill", label: "Thư giãn & Êm dịu" },
];

export const FALLBACK_VOCALS: ComposeOption[] = [
  { id: "female_warm", label: "Giọng nữ ấm áp" },
  { id: "female_airy", label: "Giọng nữ trong trẻo" },
  { id: "male_warm", label: "Giọng nam trầm ấm" },
  { id: "male_bright", label: "Giọng nam trẻ trung" },
  { id: "duet", label: "Song ca Nam & Nữ" },
  { id: "instrumental", label: "Không lời (Instrumental)" },
];

export const FALLBACK_KEYS: string[] = [
  "C major",
  "G major",
  "D major",
  "A major",
  "F major",
  "Bb major",
  "Eb major",
  "A minor",
  "E minor",
  "D minor",
  "B minor",
  "G minor",
  "C minor",
];

export const composeApi = {
  presets: () => studioRequest<ComposePresetsResponse>("/api/compositions/presets"),

  list: () => studioRequest<CompositionItem[]>("/api/compositions"),

  get: (cid: string) =>
    studioRequest<CompositionItem>(`/api/compositions/${encodeURIComponent(cid)}`),

  generateLyrics: (body: ComposeLyricsInput) =>
    studioRequest<{
      pending?: boolean;
      job?: string;
      composition: CompositionItem;
      lyrics_result?: Record<string, unknown>;
    }>(
      "/api/compositions/lyrics",
      studioJson("POST", body),
    ),

  create: (body: CompositionCreateInput) =>
    studioRequest<CompositionItem>("/api/compositions", studioJson("POST", body)),

  patch: (cid: string, body: Partial<CompositionCreateInput>) =>
    studioRequest<CompositionItem>(
      `/api/compositions/${encodeURIComponent(cid)}`,
      studioJson("PATCH", body),
    ),

  generate: (cid: string, body: CompositionGenerateInput) =>
    studioRequest<{ job: string; composition: CompositionItem }>(
      `/api/compositions/${encodeURIComponent(cid)}/generate`,
      studioJson("POST", body),
    ),

  remove: (cid: string) =>
    studioRequest<void>(`/api/compositions/${encodeURIComponent(cid)}`, { method: "DELETE" }),

  play: (cid: string, handSize?: HandSize) => {
    const qs = handSize ? `?hand_size=${encodeURIComponent(handSize)}` : "";
    return studioRequest<ComposePlayBundle>(
      `/api/compositions/${encodeURIComponent(cid)}/play${qs}`,
    );
  },

  sendToStudio: (cid: string, opts?: { auto_transcribe?: boolean; force_new?: boolean }) =>
    studioRequest<{
      reused: boolean;
      transcribing?: boolean;
      project: ProjectDetail;
      composition: CompositionItem;
    }>(
      `/api/compositions/${encodeURIComponent(cid)}/send-to-studio`,
      studioJson("POST", {
        auto_transcribe: opts?.auto_transcribe ?? true,
        force_new: opts?.force_new ?? false,
      }),
    ),

  sendToSongscription: (cid: string) =>
    studioRequest<{
      reused: boolean;
      songscription: SongscriptionItem;
      composition: CompositionItem;
    }>(`/api/compositions/${encodeURIComponent(cid)}/send-to-songscription`, {
      method: "POST",
    }),

  audioEndpointUrl: (cid: string, download = false) =>
    studioApiUrl(
      `/api/compositions/${encodeURIComponent(cid)}/audio${download ? "?download=1" : ""}`,
    ),

  resolveAudioUrl: (cid: string, signal?: AbortSignal) =>
    resolveMediaPlaybackUrl(
      studioApiUrl(`/api/compositions/${encodeURIComponent(cid)}/audio`),
      signal,
    ),
};
