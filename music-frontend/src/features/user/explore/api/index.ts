import { studioJson, studioRequest, type CoverView, type HandSize } from "../../studio/api";

export type ExploreGenre = "classical" | "anime" | "ballad" | "game" | "pop" | "jazz" | "other";
export type ExploreSourceFilter = "all" | "classic" | "community";
export type ExploreSort = "featured" | "popular" | "likes" | "newest";

export type ExploreItem = {
  id: string;
  kind: "classic" | "community";
  project_id: string;
  take_id: string;
  share_token: string;
  owner_id: number | null;
  author_name: string;
  title: string;
  composer: string;
  description: string;
  genre: ExploreGenre | string;
  difficulty_level: string | null;
  difficulty_score: number | null;
  ergonomic_score: number | null;
  hand_size: HandSize | string;
  duration_sec: number;
  note_count: number;
  key_label: string;
  bpm: number;
  allow_clone: boolean;
  plays_count: number;
  likes_count: number;
  clones_count: number;
  featured: boolean;
  created_at: string;
  updated_at: string;
  liked_by_me?: boolean;
  is_mine?: boolean;
  player_count?: number;
  top_score?: number | null;
  top_player_name?: string | null;
};

export type ExploreLeaderboardEntry = {
  rank: number;
  user_id: number;
  display_name: string;
  mode: "wait" | "flow";
  practice_hand: "both" | "R" | "L";
  speed: number;
  score_total: number;
  pitch_accuracy: number;
  timing_accuracy: number;
  max_streak: number;
  updated_at: string;
};

export type ExploreListResponse = {
  items: ExploreItem[];
  stats: {
    total_items: number;
    classic_count: number;
    community_count: number;
    total_plays: number;
    total_scores: number;
  };
};

export type ExploreDetailResponse = {
  item: ExploreItem;
  leaderboard: ExploreLeaderboardEntry[];
  my_best: ExploreLeaderboardEntry | null;
  total_players: number;
};

export type ExplorePlayBundle = {
  item: ExploreItem;
  cover: CoverView;
  source?: {
    beats: number[];
    downbeats: number[];
    chords: [number, string][];
  };
  musicxml?: string | null;
  fingering_summary?: Record<string, unknown> | null;
  leaderboard: ExploreLeaderboardEntry[];
  my_best: ExploreLeaderboardEntry | null;
  total_players: number;
};

export const EXPLORE_GENRES: { id: "all" | ExploreGenre; label: string }[] = [
  { id: "all", label: "Tất cả" },
  { id: "classical", label: "Cổ điển" },
  { id: "anime", label: "Anime" },
  { id: "ballad", label: "Ballad" },
  { id: "game", label: "Game OST" },
  { id: "pop", label: "Pop" },
  { id: "jazz", label: "Jazz / Lofi" },
  { id: "other", label: "Khác" },
];

export const EXPLORE_GENRE_LABELS: Record<string, string> = {
  classical: "Cổ điển",
  anime: "Anime",
  ballad: "Ballad",
  game: "Game OST",
  pop: "Pop",
  jazz: "Jazz / Lofi",
  other: "Khác",
};

export const EXPLORE_LEVEL_LABELS: Record<string, string> = {
  beginner: "Nhập môn",
  intermediate: "Trung cấp",
  concert: "Biểu diễn",
  vocal_accompaniment: "Đệm hát",
};

export const exploreApi = {
  list: (params?: {
    q?: string;
    genre?: string;
    level?: string;
    source?: ExploreSourceFilter;
    sort?: ExploreSort;
    limit?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params?.q) qs.set("q", params.q);
    if (params?.genre && params.genre !== "all") qs.set("genre", params.genre);
    if (params?.level && params.level !== "all") qs.set("level", params.level);
    if (params?.source && params.source !== "all") qs.set("source", params.source);
    if (params?.sort && params.sort !== "featured") qs.set("sort", params.sort);
    if (params?.limit) qs.set("limit", String(params.limit));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return studioRequest<ExploreListResponse>(`/api/explore${suffix}`);
  },

  detail: (itemId: string) => studioRequest<ExploreDetailResponse>(`/api/explore/${encodeURIComponent(itemId)}`),

  play: (itemId: string, handSize?: HandSize) => {
    const qs = handSize ? `?hand_size=${encodeURIComponent(handSize)}` : "";
    return studioRequest<ExplorePlayBundle>(`/api/explore/${encodeURIComponent(itemId)}/play${qs}`);
  },

  toggleLike: (itemId: string) =>
    studioRequest<{ item_id: string; liked: boolean; likes_count: number }>(
      `/api/explore/${encodeURIComponent(itemId)}/like`,
      { method: "POST" },
    ),

  cloneToStudio: (itemId: string) =>
    studioRequest<{ project_id: string; take_id: string; title: string }>(
      `/api/explore/${encodeURIComponent(itemId)}/clone`,
      { method: "POST" },
    ),

  publish: (body: {
    project_id: string;
    take_id: string;
    title?: string;
    composer?: string;
    description?: string;
    genre?: ExploreGenre;
    allow_clone?: boolean;
  }) => studioRequest<{ item: ExploreItem }>("/api/explore/publish", studioJson("POST", body)),

  unpublish: (itemId: string) =>
    studioRequest<void>(`/api/explore/${encodeURIComponent(itemId)}`, { method: "DELETE" }),
};

