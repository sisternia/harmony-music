// API (cover_studio/app.py) types & authenticated client
import { isAccessTokenExpired, loadAuthSession, refreshAuthSession } from "../../../auth/api";

export type Params = {
  channel: number;
  temperature: number;
  top_p: number;
  source_cfg: number;
  channel_cfg: number;
  onset_bias: number;
  onset_bias_width: number;
  dynamics: number;
  density: number;
  fill: number;
  above: number;
  span: number;
  arrangement: boolean;
  seconds: number | null;
  // 好みのベクトル (Style) の id。あれば演奏者の番号 (channel) の代わりに使う
  style: string | null;
};

export type ModelEntry = {
  id: string;
  label: string;
  kind: "export" | "checkpoint" | "hub";
  spec: string;
  planner: string | null;
  num_channels: number | null;
};

// cover_studio/app.py の API_VERSION と同じにする (違えばサーバが古い)
export const API_VERSION = 5;

export type ComplianceProfile = {
  commercial_safe_mode: boolean;
  mode: "commercial_safe" | "research_prototype";
  mode_label: string;
  youtube_import_allowed: boolean;
  nc_weights_allowed: boolean;
  features: {
    byo_midi_projects: boolean;
    byo_audio_songscription: boolean;
    inline_midi_editor: boolean;
    adaptive_difficulty_fingering: boolean;
    instant_sheet_music: boolean;
    piano_coach_and_share: boolean;
    audio_to_piano_nc: boolean;
    ai_cover_generation_nc: boolean;
    ai_gpu_score_nc: boolean;
    youtube_import: boolean;
  };
  licenses: Record<string, string>;
};

export type CreditPricingMeta = {
  tier_unit_sec: number;
  tier_unit_min: number;
  max_tier: number;
  duration_scaled_kinds: string[];
  costs: Record<string, number>;
  generate_per_take: number;
};

export type CreditEstimate = {
  kind: string;
  count: number;
  base_credits: number;
  duration_sec: number | null;
  duration_tier: number;
  tier_unit_sec: number;
  scales_with_duration: boolean;
  credits: number;
  explanation: string;
};

export type PlanEntitlements = {
  plan: "free" | "pro" | "academy" | string;
  label: string;
  monthly_credits: number;
  queue_priority: number;
  queue_label: string;
  priority_queue: boolean;
  max_takes_per_batch: number;
  max_public_shares: number | null;
  max_songscriptions: number | null;
  storage_quota_mb: number;
  batch_four_levels: boolean;
  commercial_license: boolean;
  plan_expires_at?: string | null;
  is_admin?: boolean;
};

export type BillingCatalogItem = {
  sku: string;
  kind: "plan" | "pack";
  plan: string | null;
  billing_cycle: "monthly" | "yearly" | "once";
  duration_days?: number;
  title: string;
  subtitle: string;
  credits: number;
  amount_vnd: number;
  badge: string | null;
  popular: boolean;
};

export type BillingGatewayInfo = {
  active_provider?: "payos" | "vietqr" | "sandbox" | string;
  payos_configured?: boolean;
  vietqr_configured: boolean;
  webhook_configured: boolean;
  sandbox_enabled: boolean;
  bank_id: string;
  account_no: string;
  account_name: string;
  template: string;
  currency: string;
};

export type BillingCatalogResponse = {
  items: BillingCatalogItem[];
  gateway: BillingGatewayInfo;
  credit_pricing: CreditPricingMeta;
  plan_entitlements?: Record<string, PlanEntitlements>;
};

export type PaymentOrder = {
  order_code: string;
  user_id: number;
  user_email: string;
  sku: string;
  item_kind: "plan" | "pack";
  title: string;
  plan_grant: string | null;
  credits_grant: number;
  amount_vnd: number;
  provider: string;
  status: "pending" | "paid" | "cancelled" | "expired" | "refunded";
  transfer_content: string;
  qr_url: string;
  payos_order_code?: number | null;
  payment_link_id?: string;
  checkout_url?: string;
  qr_code?: string;
  provider_tx_id?: string | null;
  created_at: string;
  paid_at?: string | null;
  expires_at: string;
  bank_id?: string;
  account_no?: string;
  account_name?: string;
  sandbox_enabled?: boolean;
  vietqr_configured?: boolean;
  payos_configured?: boolean;
  refund_status?: "pending" | "approved" | "rejected" | null;
  refund_request_id?: number | null;
  refund_reason?: string | null;
  refund_admin_note?: string | null;
  refund_tx_ref?: string | null;
};

export type RefundRequestRecord = {
  id: number;
  order_code: string;
  user_id: number;
  user_email: string;
  order_title: string;
  item_kind: "plan" | "pack" | string;
  plan_grant?: string | null;
  amount_vnd: number;
  credits_grant: number;
  reason: string;
  bank_name: string;
  bank_account_no: string;
  bank_account_name: string;
  status: "pending" | "approved" | "rejected";
  admin_id?: number | null;
  admin_email?: string;
  admin_note?: string;
  refund_tx_ref?: string;
  credits_reclaimed: number;
  plan_reverted_to?: string | null;
  created_at: string;
  reviewed_at?: string | null;
  current_credits_balance: number;
  current_plan: string;
  can_full_reclaim: boolean;
  shortfall_credits: number;
};

export type WalletTransaction = {
  id: number;
  user_id?: number;
  user_email?: string;
  tx_type: "signup_bonus" | "purchase" | "job_charge" | "job_refund" | "admin_adjust" | string;
  credits_delta: number;
  balance_after: number;
  amount_vnd: number;
  reference_id: string;
  note: string;
  created_at: string;
};

export type ServerStatus = {
  is_closed: boolean;
  status: "open" | "closed";
  message: string;
  estimated_reopen: string;
  updated_at: string | null;
  updated_by: string;
  active_jobs_count?: number;
  queued_jobs_count?: number;
  cancelled_queued_jobs?: number;
};

export type Config = {
  models: ModelEntry[];
  // 楽譜化のモデル (先頭が既定)
  score_models: ModelEntry[];
  loaded: string | null;
  device: string;
  tsumugi: boolean;
  defaults: Params;
  busy: boolean;
  api_version?: number;
  auth_required?: boolean;
  compute_backend?: string;
  storage_backend?: string;
  storage_bucket?: string | null;
  commercial_safe_mode?: boolean;
  youtube_import_allowed?: boolean;
  compliance?: ComplianceProfile;
  credit_pricing?: CreditPricingMeta;
  server_status?: ServerStatus;
};

export type UsageJobLog = {
  job_id: string;
  user_id?: number | null;
  user_email?: string;
  job_kind: string;
  project_id: string;
  compute_backend: string;
  status: string;
  credits_charged: number;
  credits_refunded: number;
  duration_sec: number;
  audio_duration_sec?: number;
  duration_tier?: number;
  estimated_cost_usd: number;
  created_at: string;
  finished_at?: string | null;
  error?: string | null;
};

export type MyStorageUsage = {
  backend: "s3" | "local";
  bucket: string | null;
  folder: string;
  total_files: number;
  total_bytes: number;
  total_mb: number;
  quota_mb: number;
  breakdown: {
    audio_mb: number;
    midi_mb: number;
    score_mb: number;
    other_mb: number;
  };
};

export type UserUsageSummary = {
  authenticated: boolean;
  user: { user_id: number; email: string; role: string } | null;
  wallet: {
    user_id?: number;
    email?: string;
    plan: string;
    plan_expires_at?: string | null;
    credits_balance: number;
    credits_used: number;
  };
  entitlements?: PlanEntitlements;
  stats?: {
    total_jobs: number;
    total_gpu_sec: number;
    total_cost_usd: number;
  };
  credit_costs: Record<string, number>;
  credit_pricing?: CreditPricingMeta;
  recent_jobs: UsageJobLog[];
  recent_transactions?: WalletTransaction[];
};

export type AdminPublicShareRecord = {
  token: string;
  project_id: string;
  take_id: string;
  owner_id?: number | null;
  owner_email?: string;
  title: string;
  subtitle: string;
  difficulty_level?: string | null;
  difficulty_score?: number | null;
  ergonomic_score?: number | null;
  hand_size?: string;
  views: number;
  created_at: string;
};

export type AdminPracticeSessionRecord = PracticeSessionRecord & {
  user_email?: string;
};

export type AdminUsageAnalytics = {
  summary: {
    total_jobs: number;
    completed_jobs: number;
    failed_jobs: number;
    cancelled_jobs: number;
    total_gpu_sec: number;
    total_estimated_cost_usd: number;
    avg_cost_per_completed_job_usd: number;
    net_credits_consumed: number;
    active_wallets: number;
  };
  revenue_summary?: {
    total_orders: number;
    paid_orders: number;
    pending_orders: number;
    refunded_orders?: number;
    pending_refunds?: number;
    total_revenue_vnd: number;
    total_refunded_vnd?: number;
    total_revenue_usd: number;
    total_credits_sold: number;
    estimated_cogs_vnd: number;
    gross_margin_vnd: number;
    gross_margin_pct: number | null;
  };
  rates_usd_per_hour: Record<string, number>;
  credit_costs: Record<string, number>;
  credit_pricing?: CreditPricingMeta;
  breakdown_by_kind: { job_kind: string; jobs: number; completed: number; total_sec: number; total_cost_usd: number }[];
  breakdown_by_backend: { compute_backend: string; jobs: number; total_sec: number; total_cost_usd: number }[];
  wallets: { user_id: number; email: string; plan: string; credits_balance: number; credits_used: number; updated_at: string }[];
  recent_logs: UsageJobLog[];
  recent_orders?: PaymentOrder[];
  refund_requests?: RefundRequestRecord[];
  recent_transactions?: WalletTransaction[];
  practice_summary?: {
    total_sessions: number;
    avg_score: number;
    total_practice_sec: number;
    unique_learners: number;
    recent_sessions: AdminPracticeSessionRecord[];
  };
  shares_summary?: {
    total_shares: number;
    total_views: number;
  };
  public_shares?: AdminPublicShareRecord[];
};

export type StudioJob = {
  id: string;
  kind: string;
  project: string;
  takes: string[];
  state: "queued" | "running" | "done" | "error" | "cancelled";
  progress: number | null;
  message: string;
  error: string | null;
  log: string[];
  created: string;
  started: string | null;
  finished: string | null;
  owner_id: number | null;
  compute_backend: string | null;
  duration_sec: number;
};

export type PracticeWeakSpot = {
  start: number;
  end: number;
  misses: number;
  label: string;
};

export type PracticeSessionRecord = {
  id: number;
  user_id?: number | null;
  project_id: string;
  take_id: string;
  song_title: string;
  mode: "wait" | "flow";
  practice_hand: "both" | "R" | "L";
  speed: number;
  score_total: number;
  pitch_accuracy: number;
  timing_accuracy: number;
  avg_timing_ms: number;
  hits: number;
  misses: number;
  extra_notes: number;
  max_streak: number;
  duration_sec: number;
  weak_spots: PracticeWeakSpot[];
  created_at: string;
};

export type PracticeHistoryResponse = {
  summary: {
    total_sessions: number;
    best_score: number;
    avg_score: number;
    total_practice_sec: number;
  };
  sessions: PracticeSessionRecord[];
};

export type PublicShareRecord = {
  token: string;
  project_id: string;
  take_id: string;
  title: string;
  subtitle: string;
  difficulty_level?: string | null;
  difficulty_score?: number | null;
  ergonomic_score?: number | null;
  hand_size?: string;
  views: number;
  created_at: string;
};

export type PublicShareBundle = {
  share: {
    token: string;
    title: string;
    subtitle: string;
    author: string;
    difficulty_level?: string | null;
    difficulty_score?: number | null;
    ergonomic_score?: number | null;
    hand_size?: string;
    views: number;
    created_at: string;
  };
  cover: CoverView;
  source?: {
    beats: number[];
    downbeats: number[];
    chords: [number, string][];
  };
  musicxml?: string | null;
};

export type TakeState = "queued" | "running" | "done" | "error" | "cancelled";

export type ContinueFrom = { take: string; seconds: number };

export type HandSize = "small" | "medium" | "large";
export type DifficultyLevel = "beginner" | "intermediate" | "concert" | "vocal_accompaniment";

export type MusicalKeyInfo = {
  tonic_pc: number;
  mode: "major" | "minor";
  label: string;
  label_vi: string;
  fifths: number;
  white_key_shift: number;
  confidence?: number;
};

export type PianoDifficultyMetrics = {
  difficulty_score: number;
  grade_label: string;
  tier: string;
  duration_sec: number;
  note_count: number;
  notes_per_sec: number;
  avg_polyphony: number;
  p95_polyphony: number;
  max_polyphony: number;
  max_rh_span: number;
  max_lh_span: number;
  avg_leap_semitones: number;
  black_key_ratio: number;
  axes: {
    note_density: number;
    polyphony: number;
    hand_span: number;
    hand_leaps: number;
    black_keys: number;
  };
  fingering: {
    hand_size: HandSize;
    ergonomic_score: number;
    avg_cost_per_slice: number;
    hand_shifts: number;
    awkward_crossings: number;
    thumb_on_black: number;
    left_hand_counts?: Record<string, number>;
    right_hand_counts?: Record<string, number>;
  };
};

// [onset, duration, pitch, velocity, hand ("L"|"R"), finger (1..5)]
export type FingeredNoteTuple = [number, number, number, number, "L" | "R", number];

export type AdaptiveArrangePreviewResponse = {
  options: {
    level: DifficultyLevel;
    hand_size: HandSize;
    auto_transpose_easy_key: boolean | null;
    transpose_semitones: number;
    include_fingering: boolean;
  };
  level_spec: {
    id: DifficultyLevel;
    label: string;
    grade: string;
    tagline: string;
    default_auto_transpose: boolean;
  };
  detected_key: MusicalKeyInfo;
  target_key: MusicalKeyInfo;
  transpose_semitones: number;
  beats: number[];
  chords: [number, string][];
  before: {
    duration: number;
    note_count: number;
    notes: CoverNote[];
    difficulty: PianoDifficultyMetrics;
  };
  after: {
    duration: number;
    note_count: number;
    notes: CoverNote[];
    fingered_notes: FingeredNoteTuple[];
    difficulty: PianoDifficultyMetrics;
  };
  delta: {
    note_delta_pct: number;
    difficulty_delta: number;
    ergonomic_delta: number;
    max_span_before: number;
    max_span_after: number;
    awkward_crossings_delta: number;
  };
};

export type AdaptiveArrangeApplyResponse = {
  project: ProjectDetail;
  created_take_id: string;
  summary: {
    level: DifficultyLevel;
    detected_key: MusicalKeyInfo;
    target_key: MusicalKeyInfo;
    transpose_semitones: number;
    note_count: number;
    pedal_count: number;
    duration: number;
    difficulty: PianoDifficultyMetrics;
    musicxml?: Record<string, unknown> | null;
  };
};

export type AdaptiveArrangeBatchResponse = {
  project: ProjectDetail;
  count: number;
  created_takes: {
    id: string;
    name: string;
    level: DifficultyLevel;
    grade_label: string;
    difficulty_score: number;
    ergonomic_score: number;
    target_key: string;
  }[];
};

export type TakeFingeringResponse = {
  take_id: string;
  hand_size: HandSize;
  detected_key: MusicalKeyInfo;
  difficulty: PianoDifficultyMetrics;
  fingering: {
    algorithm: string;
    hand_size: HandSize;
    note_count: number;
    ergonomic_score: number;
    total_cost: number;
    avg_cost_per_slice: number;
    hand_shifts: number;
    awkward_crossings: number;
    thumb_on_black: number;
    max_rh_span: number;
    max_lh_span: number;
  };
  notes: FingeredNoteTuple[];
};

export type TakeScore = {
  state: "queued" | "running" | "done" | "error" | "cancelled";
  error: string | null;
  model: { id: string; label: string };
  measures?: number | null;
  created?: string | null;
  job?: string;
  progress?: number | null;
  message?: string;
  hand_size?: HandSize | null;
  fingering_enabled?: boolean | null;
  ergonomic_score?: number | null;
};

export type Take = {
  id: string;
  number: number;
  name: string;
  created: string;
  state: TakeState;
  error: string | null;
  batch: number;
  batch_index: number;
  favorite: boolean;
  memo: string;
  duration: number | null;
  notes: number | null;
  params: Params;
  model: { id: string; label: string };
  seed: number;
  count: number;
  continue_from: ContinueFrom | null;
  score?: TakeScore | null;
  job?: string;
  progress?: number | null;
  message?: string;
  repaired_from?: string | null;
  repair_score?: number | null;
  arranged_from?: string | null;
  difficulty_level?: DifficultyLevel | null;
  difficulty_score?: number | null;
  grade_label?: string | null;
  ergonomic_score?: number | null;
  hand_size?: HandSize | null;
  target_key?: string | null;
  transpose_semitones?: number | null;
};

export type Transcribe = {
  state: "queued" | "running" | "done" | "error" | "cancelled";
  error: string | null;
  job?: string;
  message?: string;
  log?: string[];
};

export type ProjectDetail = {
  id: string;
  title: string;
  created: string;
  audio: string | null;
  source: { origin: string; created: string } | null;
  transcribe: Transcribe | null;
  takes: Take[];
  busy: boolean;
};

export type ProjectSummary = {
  id: string;
  title: string;
  created: string;
  owner_id?: number | null;
  owner_email?: string | null;
  audio: string | null;
  has_source: boolean;
  transcribe: Transcribe | null;
  takes: number;
  favorites: number;
  busy: boolean;
};

// [onset 秒, 長さ 秒, pitch, velocity, 種類 (groups の番号)]
export type SourceNote = [number, number, number, number, number];
export type SourceView = {
  duration: number;
  groups: string[];
  notes: SourceNote[];
  beats: number[];
  downbeats: number[];
  chords: [number, string][];
};

// [onset 秒, 長さ 秒, pitch, velocity, 鳴り終わり 秒 (ペダルで延びた所まで)]
export type CoverNote = [number, number, number, number, number];
export type CoverView = { duration: number; notes: CoverNote[]; pedals: [number, number][] };

export type MidiRepairOptions = {
  remove_ghost_notes: boolean;
  min_duration_ms: number;
  min_velocity: number;
  fix_overlaps: boolean;
  duplicate_window_ms: number;
  rearticulate_gap_ms: number;
  clamp_piano_range: boolean;
  fix_hand_span: boolean;
  split_pitch: number;
  max_hand_span: number;
  max_polyphony: number;
  smart_quantize: boolean;
  quantize_strength: number;
  grid_subdivision: "8th" | "16th" | "triplet";
  normalize_velocity: boolean;
  vel_min: number;
  vel_max: number;
  melody_boost: number;
  clean_pedals: boolean;
  max_pedal_sec: number;
  repedal_on_chord: boolean;
};

export type MidiRepairIssueType =
  | "ghost_notes"
  | "overlapping_notes"
  | "out_of_range"
  | "hand_span"
  | "timing_jitter"
  | "velocity_spikes"
  | "pedal_glitches";

export type MidiRepairIssue = {
  id: string;
  type: MidiRepairIssueType;
  severity: "high" | "medium" | "low";
  time: number;
  pitch: number;
  note_idx: number | null;
  label: string;
};

export type MidiRepairScores = {
  overall: number;
  cleanliness: number;
  playability: number;
  timing: number;
  expression: number;
};

export type MidiRepairSnapshot = {
  duration: number;
  note_count: number;
  pedal_count: number;
  notes: CoverNote[];
  pedals: [number, number][];
  issue_counts: Record<MidiRepairIssueType, number>;
  total_issues: number;
  scores: MidiRepairScores;
  issues: MidiRepairIssue[];
};

export type MidiRepairDiffNote = {
  idx: number;
  onset: number;
  duration: number;
  pitch: number;
  velocity: number;
  orig_onset: number;
  orig_duration: number;
  orig_pitch: number;
  status: "kept" | "modified" | "removed" | "manual_deleted" | "manual_added";
  reasons: string[];
};

export type MidiRepairManualAdd = {
  idx: number;
  onset: number;
  duration: number;
  pitch: number;
  velocity: number;
};

export type MidiRepairPreviewResponse = {
  options: MidiRepairOptions;
  beats: number[];
  chords: [number, string][];
  has_backup: boolean;
  before: MidiRepairSnapshot;
  after: MidiRepairSnapshot;
  diff: {
    kept_count: number;
    modified_count: number;
    removed_count: number;
    added_count?: number;
    actions: {
      ghosts_removed: number;
      overlaps_fixed: number;
      range_clamped: number;
      hand_spans_fixed: number;
      notes_quantized: number;
      velocities_balanced: number;
      pedals_cleaned: number;
      manual_added?: number;
      manual_edits: number;
    };
    notes: MidiRepairDiffNote[];
  };
};

export type MidiRepairManualUpdate = {
  idx: number;
  onset?: number;
  duration?: number;
  pitch?: number;
  velocity?: number;
};

export type MidiRepairApplyResponse = {
  project: ProjectDetail;
  created_take_id?: string;
  updated_take_id?: string;
  has_backup?: boolean;
  summary: {
    note_count: number;
    pedal_count: number;
    duration: number;
    actions: MidiRepairPreviewResponse["diff"]["actions"];
    issue_counts: Record<MidiRepairIssueType, number>;
    scores: MidiRepairScores;
  };
};

// お気に入りから学習した好みのベクトル (cover_studio/styles.py)。学習したモデルでだけ使える
export type Style = {
  id: string;
  name: string;
  created: string;
  state: "queued" | "running" | "done" | "error" | "cancelled";
  error: string | null;
  model: { id: string; label: string };
  takes: { project: string; take: string }[];
  init: number[];
  used?: number;
  loss_before?: number;
  loss_after?: number;
  distance?: number;
  trained?: string;
  job?: string;
  progress?: number | null;
  message?: string;
  log?: string[];
};

// 全曲のお気に入り (学習に使う候補)
export type FavoriteTake = {
  project: string;
  title: string;
  take: string;
  number: number;
  name: string;
  model: string;
  channel: number;
  style: string | null;
  audio: boolean;
};

export type StylesData = { styles: Style[]; favorites: FavoriteTake[] };

export type SongscriptionWord = {
  word: string;
  start: number;
  end: number;
  probability: number | null;
  uncertain?: boolean;
  timing_source?: string;
};

export type ReviewStatus = "needs_review" | "verified" | "edited" | "skipped";
export type VocalEventType = "lyric" | "vocable" | "humming" | "unknown_vocal";
export type VocalRole = "lead" | "backing" | "unknown";

export type SongscriptionCandidate = {
  candidate_id: string;
  text: string;
  event_type?: VocalEventType;
  language?: string | null;
  source_audio_variant?: string;
  config?: Record<string, unknown>;
  avg_logprob?: number | null;
  no_speech_prob?: number | null;
  confidence?: number | null;
  coverage?: number | null;
  status?: "pending" | "accepted" | "rejected";
};

export type SongscriptionStreamInfo = {
  id: string;
  label: string;
  has_isolated_audio?: boolean;
  audio_url?: string | null;
};

export type MultiSingerSeparationStatus = {
  available: boolean;
  provider: string | null;
  status: string;
  note?: string;
};

export type SongscriptionSegment = {
  id: number;
  start: number;
  end: number;
  text: string;
  text_raw?: string;
  text_edited?: string | null;
  event_type?: VocalEventType;
  vocal_role?: VocalRole;
  is_adlib?: boolean | null;
  stream_id?: string;
  overlap_group_id?: string | null;
  language?: string | null;
  lang: string;
  section?: string | null;
  chord?: string | null;
  confidence?: number | null;
  low_confidence?: boolean;
  review_status?: ReviewStatus | null;
  review_reasons?: string[];
  review_reason?: string | null;
  timing_source?: string;
  timing_granularity?: "word" | "line" | "region";
  source_audio_variant?: string;
  candidates?: SongscriptionCandidate[];
  words?: SongscriptionWord[];
};

export type SongscriptionDetectedLanguage = {
  code: string;
  name: string;
  probability: number;
};

export type SongscriptionTranscript = {
  schema_version?: number;
  mode?: "extract" | "align";
  model?: string;
  config_hash?: string;
  language: string;
  language_name: string;
  language_confidence: number;
  detected_languages: SongscriptionDetectedLanguage[];
  is_multilingual: boolean;
  vocal_isolated: boolean;
  vocal_cached?: boolean;
  instrumental_cached?: boolean;
  alignment_method?: "word" | "line";
  duration: number;
  streams?: SongscriptionStreamInfo[];
  multi_singer_separation?: MultiSingerSeparationStatus;
  segments: SongscriptionSegment[];
  raw_asr_segments?: Record<string, unknown>[];
  diagnostics?: Record<string, unknown>;
  edit_history?: Record<string, unknown>[];
  full_text: string;
  structured_text?: string;
};

export type SongscriptionItem = {
  id: string;
  title: string;
  created: string;
  completed?: string | null;
  updated?: string | null;
  state: "queued" | "running" | "done" | "error" | "cancelled";
  mode?: "extract" | "align";
  error: string | null;
  source_kind: "project" | "youtube" | "upload";
  project_id: string | null;
  youtube_url?: string | null;
  youtube_id?: string | null;
  requested_language: string;
  model: string;
  isolate_vocals: boolean;
  language: string | null;
  language_name: string | null;
  language_confidence: number | null;
  detected_languages: SongscriptionDetectedLanguage[];
  vocal_isolated: boolean;
  vocal_cached?: boolean;
  instrumental_cached?: boolean;
  available_streams?: string[];
  alignment_method?: "word" | "line" | null;
  duration: number | null;
  segment_count: number;
  review_needs_count?: number;
  review_done_count?: number;
  job?: string;
  progress?: number | null;
  message?: string;
  log?: string[];
  transcript?: SongscriptionTranscript;
};

export type SongscriptionsResponse = {
  models: { id: string; label: string }[];
  vocal_isolation_available: boolean;
  youtube_import_allowed?: boolean;
  commercial_safe_mode?: boolean;
  quota?: {
    used: number;
    limit: number | null;
    plan: string;
    label: string;
  };
  items: SongscriptionItem[];
};

export type RetranscribeLineResult = {
  id: number;
  old_text: string;
  new_text: string;
  old_confidence: number;
  new_confidence: number;
  improved: boolean;
  changed: boolean;
  auto_resolved: boolean;
  variant: string;
};

export type RetranscribeFlaggedResponse = {
  item: SongscriptionItem;
  retranscribed_count: number;
  improved_count: number;
  auto_resolved_count: number;
  results: RetranscribeLineResult[];
};

export type LiveStem = { stem: string; duration: number; pos: number; done: boolean };
// 今の段階の進み具合 (ステム分離の "分離し終えた塊 / 全体の塊")
export type LiveProgress = { done: number; total: number };
export type LiveTranscriptionData = {
  seq: number;
  // [id, stem, start 秒, end 秒, pitch, final (0/1)]
  events: [string, string, number, number, number, number][];
  stems: LiveStem[];
  stage: string | null;
  progress: LiveProgress | null;
  active: boolean;
};

export type SystemAlertRecord = {
  id: number;
  severity: "info" | "warning" | "critical";
  category: string;
  title: string;
  message: string;
  service: string;
  job_id: string | null;
  job_kind: string | null;
  compute_backend: string | null;
  request_id: string | null;
  duration_sec: number | null;
  expected_max_sec: number | null;
  metadata: Record<string, unknown>;
  acknowledged: boolean;
  acknowledged_by: string | null;
  acknowledged_at: string | null;
  created_at: string;
};

export type AdminMonitoringSnapshot = {
  service: string;
  started_at: string;
  uptime_sec: number;
  integrations: {
    log_format: string;
    log_level: string;
    sentry_enabled: boolean;
    sentry_error: string | null;
    logtail_enabled: boolean;
    webhook_enabled: boolean;
    slow_http_ms: number;
    gpu_anomaly_ratio: number;
    gpu_sla_thresholds_sec: Record<string, number>;
  };
  http: {
    total_requests: number;
    status_2xx: number;
    status_4xx: number;
    status_5xx: number;
    slow_requests: number;
    error_rate_pct: number;
    latency_ms: {
      avg: number;
      p50: number;
      p95: number;
      p99: number;
      max: number;
    };
    slowest_routes: {
      route: string;
      count: number;
      errors: number;
      avg_ms: number;
      max_ms: number;
    }[];
  };
  jobs: {
    active_running: number;
    active_queued: number;
    completed_since_boot: number;
    failed_since_boot: number;
    cancelled_since_boot: number;
    gpu_anomalies_since_boot: number;
    consecutive_failures: number;
  };
  stalled_jobs: {
    job_id: string;
    job_kind: string;
    compute_backend: string | null;
    elapsed_sec: number;
    sla_sec: number;
    worker_id: string | null;
  }[];
  alerts: SystemAlertRecord[];
  alerts_summary: {
    unacknowledged_total: number;
    unacknowledged_critical: number;
    unacknowledged_warning: number;
  };
};

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

let apiBase = "";

export function configureApiBase(base: string) {
  apiBase = base.replace(/\/$/, "");
}

export const studioApiUrl = (path: string) => `${apiBase}${path}`;
const apiUrl = studioApiUrl;

function withAuthHeaders(init?: RequestInit, accessToken?: string | null): RequestInit {
  const token = accessToken ?? loadAuthSession()?.access ?? null;
  if (!token) return init ?? {};
  const headers = new Headers(init?.headers);
  if (!headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  return { ...init, headers };
}

function appendMediaToken(url: string): string {
  const token = loadAuthSession()?.access;
  if (!token) return url;
  const sep = url.includes("?") ? "&" : "?";
  return `${url}${sep}token=${encodeURIComponent(token)}`;
}

async function fetchWithAutoRefresh(url: string, init?: RequestInit): Promise<Response> {
  let session = loadAuthSession();
  if (session?.access && session?.refresh && isAccessTokenExpired(session.access)) {
    const preRefreshed = await refreshAuthSession();
    if (preRefreshed) session = preRefreshed;
  }
  let res = await fetch(url, withAuthHeaders(init, session?.access));
  if (res.status === 401 && session?.refresh) {
    const refreshed = await refreshAuthSession();
    if (refreshed?.access) {
      res = await fetch(url, withAuthHeaders(init, refreshed.access));
    }
  }
  return res;
}

function stripMediaToken(url: string): string {
  try {
    const parsed = new URL(url, typeof window !== "undefined" ? window.location.origin : "http://localhost");
    parsed.searchParams.delete("token");
    return parsed.toString();
  } catch {
    return url.replace(/([?&])token=[^&]*(&|$)/, (_m, p1: string, p2: string) => (p2 ? p1 : "")).replace(/[?&]$/, "");
  }
}

function buildMediaQueryUrl(url: string, key: string, value: string): string {
  const stripToken = Boolean(loadAuthSession()?.access);
  try {
    const parsed = new URL(url, typeof window !== "undefined" ? window.location.origin : "http://localhost");
    if (stripToken) parsed.searchParams.delete("token");
    parsed.searchParams.set(key, value);
    return parsed.toString();
  } catch {
    const sep = url.includes("?") ? "&" : "?";
    return `${url}${sep}${key}=${value}`;
  }
}

/**
 * Resolve a fresh, authenticated playback URL for `<audio>` elements.
 * Uses `fetchWithAutoRefresh` on `?resolve=1` so expired JWT access tokens are
 * refreshed automatically:
 * - In R2 mode: returns the 1-hour SigV4 presigned URL directly (no JWT in `<audio src>`).
 * - In local mode: rebuilds the URL with the freshly refreshed access token.
 */
export async function resolveMediaPlaybackUrl(url: string, signal?: AbortSignal): Promise<string> {
  if (!url) return "";
  try {
    const res = await fetchWithAutoRefresh(buildMediaQueryUrl(url, "resolve", "1"), { signal });
    if (res.ok) {
      const ct = (res.headers.get("content-type") || "").toLowerCase();
      if (ct.includes("application/json")) {
        const payload = (await res.json()) as { url?: string | null };
        if (payload.url) return payload.url;
      }
    }
  } catch (err) {
    if (signal?.aborted) throw err;
  }
  return appendMediaToken(stripMediaToken(url));
}

/**
 * Fetch binary/text media (Original audio, MusicXML, MIDI) safely across Cloudflare R2.
 * Resolves the R2 SigV4 presigned URL via JSON first, then fetches directly from R2 so
 * the browser sends the real page Origin (avoiding WHATWG Fetch tainted `Origin: null`
 * on cross-origin 307 redirects). Falls back transparently to backend direct streaming
 * if R2 CORS rejects the current origin or storage is local.
 */
export async function fetchMedia(url: string, init?: RequestInit): Promise<Response> {
  const res = await fetchWithAutoRefresh(buildMediaQueryUrl(url, "resolve", "1"), init);
  if (!res.ok) return res;
  const ct = (res.headers.get("content-type") || "").toLowerCase();
  if (ct.includes("application/json")) {
    const payload = (await res.json()) as { url?: string | null };
    if (payload.url) {
      try {
        const directRes = await fetch(payload.url, { signal: init?.signal });
        if (directRes.ok) return directRes;
      } catch (err) {
        if (init?.signal?.aborted) throw err;
        // Fallback when R2 CORS policy has not yet whitelisted the active domain
      }
    }
    return fetchWithAutoRefresh(buildMediaQueryUrl(url, "direct", "1"), init);
  }
  return res;
}

export async function studioRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetchWithAutoRefresh(apiUrl(path), init);
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") message = body.detail;
    } catch {
      // Non-JSON error body
    }
    throw new ApiError(res.status, message);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

const request = studioRequest;

export const studioJson = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

const json = studioJson;

const p = (pid: string) => `/api/projects/${encodeURIComponent(pid)}`;

export const api = {
  config: () => request<Config>("/api/config"),
  unload: () => request<Config>("/api/engine/unload", { method: "POST" }),
  projects: () => request<ProjectSummary[]>("/api/projects"),
  project: (pid: string) => request<ProjectDetail>(p(pid)),
  createProject: (form: FormData) => request<ProjectDetail>("/api/projects", { method: "POST", body: form }),
  renameProject: (pid: string, title: string) => request<ProjectDetail>(p(pid), json("PATCH", { title })),
  deleteProject: (pid: string) => request<void>(p(pid), { method: "DELETE" }),
  transcribe: (pid: string) => request<ProjectDetail>(`${p(pid)}/transcribe`, { method: "POST" }),
  transcribeLive: (pid: string, since: number) =>
    request<LiveTranscriptionData>(`${p(pid)}/transcribe/live?since=${since}`),
  uploadSource: (pid: string, file: File) => {
    const form = new FormData();
    form.append("midi", file);
    return request<ProjectDetail>(`${p(pid)}/source`, { method: "PUT", body: form });
  },
  sourceView: (pid: string) => request<SourceView>(`${p(pid)}/source/view`),
  generate: (
    pid: string,
    body: { params: Params; model: string | null; count: number; seed: number | null; continue_from: ContinueFrom | null },
  ) => request<ProjectDetail>(`${p(pid)}/takes`, json("POST", body)),
  updateTake: (pid: string, tid: string, body: Partial<Pick<Take, "name" | "favorite" | "memo">>) =>
    request<Take>(`${p(pid)}/takes/${tid}`, json("PATCH", body)),
  deleteTake: (pid: string, tid: string) => request<void>(`${p(pid)}/takes/${tid}`, { method: "DELETE" }),
  takeView: (pid: string, tid: string) => request<CoverView>(`${p(pid)}/takes/${tid}/view`),
  previewMidiRepair: (
    pid: string,
    body: {
      target: "take" | "source";
      take_id?: string | null;
      options: Partial<MidiRepairOptions>;
      manual_deletes?: number[];
      manual_keeps?: number[];
      manual_updates?: MidiRepairManualUpdate[];
      manual_adds?: MidiRepairManualAdd[];
    },
  ) => request<MidiRepairPreviewResponse>(`${p(pid)}/midi-repair/preview`, json("POST", body)),
  applyMidiRepair: (
    pid: string,
    body: {
      target: "take" | "source";
      take_id?: string | null;
      save_mode: "new_take" | "overwrite_take" | "overwrite_source";
      name?: string;
      options: Partial<MidiRepairOptions>;
      manual_deletes?: number[];
      manual_keeps?: number[];
      manual_updates?: MidiRepairManualUpdate[];
      manual_adds?: MidiRepairManualAdd[];
    },
  ) => request<MidiRepairApplyResponse>(`${p(pid)}/midi-repair/apply`, json("POST", body)),
  revertMidiRepair: (pid: string, body: { target: "take" | "source"; take_id?: string | null }) =>
    request<{ project: ProjectDetail; reverted: boolean }>(`${p(pid)}/midi-repair/revert`, json("POST", body)),
  score: (pid: string, tid: string, model: string | null) =>
    request<ProjectDetail>(`${p(pid)}/takes/${tid}/score`, json("POST", { model })),
  instantScore: (pid: string, tid: string, body?: { hand_size?: HandSize; include_fingering?: boolean }) =>
    request<{ project: ProjectDetail; summary: Record<string, unknown>; detected_key: MusicalKeyInfo }>(
      `${p(pid)}/takes/${tid}/instant-score`,
      json("POST", body ?? { hand_size: "medium", include_fingering: true }),
    ),
  takeFingering: (pid: string, tid: string, handSize: HandSize = "medium") =>
    request<TakeFingeringResponse>(`${p(pid)}/takes/${tid}/fingering?hand_size=${encodeURIComponent(handSize)}`),
  previewAdaptiveDifficulty: (
    pid: string,
    body: {
      target: "take" | "source";
      take_id?: string | null;
      level: DifficultyLevel;
      hand_size: HandSize;
      auto_transpose_easy_key?: boolean | null;
      transpose_semitones?: number;
      include_fingering?: boolean;
    },
  ) => request<AdaptiveArrangePreviewResponse>(`${p(pid)}/adaptive-difficulty/preview`, json("POST", body)),
  applyAdaptiveDifficulty: (
    pid: string,
    body: {
      target: "take" | "source";
      take_id?: string | null;
      level: DifficultyLevel;
      hand_size: HandSize;
      auto_transpose_easy_key?: boolean | null;
      transpose_semitones?: number;
      include_fingering?: boolean;
      name?: string;
    },
  ) => request<AdaptiveArrangeApplyResponse>(`${p(pid)}/adaptive-difficulty/apply`, json("POST", body)),
  applyAdaptiveDifficultyBatch: (
    pid: string,
    body: {
      target: "take" | "source";
      take_id?: string | null;
      hand_size: HandSize;
      include_fingering?: boolean;
    },
  ) => request<AdaptiveArrangeBatchResponse>(`${p(pid)}/adaptive-difficulty/batch`, json("POST", body)),
  scoreXml: async (pid: string, tid: string, opts?: { fingering?: boolean; handSize?: HandSize }) => {
    const qs = new URLSearchParams();
    if (opts?.fingering !== undefined) qs.set("fingering", opts.fingering ? "true" : "false");
    if (opts?.handSize) qs.set("hand_size", opts.handSize);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    const res = await fetchMedia(apiUrl(`${p(pid)}/takes/${tid}/score.musicxml${suffix}`), {
      cache: "no-store",
    });
    if (!res.ok) throw new ApiError(res.status, `${res.status} ${res.statusText}`);
    return res.text();
  },
  styles: () => request<StylesData>("/api/styles"),
  createStyle: (body: { name: string; model: string | null }) => request<Style>("/api/styles", json("POST", body)),
  renameStyle: (sid: string, name: string) => request<Style>(`/api/styles/${sid}`, json("PATCH", { name })),
  deleteStyle: (sid: string) => request<void>(`/api/styles/${sid}`, { method: "DELETE" }),
  songscriptions: () => request<SongscriptionsResponse>("/api/songscriptions"),
  songscription: (sid: string) => request<SongscriptionItem>(`/api/songscriptions/${encodeURIComponent(sid)}`),
  createSongscription: (form: FormData) =>
    request<SongscriptionItem>("/api/songscriptions", { method: "POST", body: form }),
  retrySongscription: (sid: string) =>
    request<SongscriptionItem>(`/api/songscriptions/${encodeURIComponent(sid)}/retry`, { method: "POST" }),
  alignSongscription: (
    sid: string,
    body: { lyrics_text: string; language: string; model: string; isolate_vocals: boolean },
  ) => request<SongscriptionItem>(`/api/songscriptions/${encodeURIComponent(sid)}/align`, json("POST", body)),
  updateSongscription: (sid: string, body: { title?: string; segments?: SongscriptionSegment[]; youtube_url?: string }) =>
    request<SongscriptionItem>(`/api/songscriptions/${encodeURIComponent(sid)}`, json("PATCH", body)),
  retranscribeSongscriptionFlagged: (
    sid: string,
    body?: { segment_ids?: number[]; model?: string; language?: string },
  ) =>
    request<RetranscribeFlaggedResponse>(
      `/api/songscriptions/${encodeURIComponent(sid)}/retranscribe-flagged`,
      json("POST", body ?? {}),
    ),
  deleteSongscription: (sid: string) =>
    request<void>(`/api/songscriptions/${encodeURIComponent(sid)}`, { method: "DELETE" }),
  jobs: () => request<StudioJob[]>("/api/jobs"),
  cancelJob: (jobId: string) => request<unknown>(`/api/jobs/${jobId}`, { method: "DELETE" }),
  myUsage: () => request<UserUsageSummary>("/api/usage/me"),
  estimateCredits: (kind: string, opts?: { count?: number; durationSec?: number | null }) => {
    const qs = new URLSearchParams({ kind });
    if (opts?.count != null) qs.set("count", String(opts.count));
    if (opts?.durationSec != null && opts.durationSec > 0) qs.set("duration_sec", String(opts.durationSec));
    return request<CreditEstimate>(`/api/usage/estimate?${qs.toString()}`);
  },
  billingCatalog: () => request<BillingCatalogResponse>("/api/billing/catalog"),
  createBillingOrder: (sku: string) => request<PaymentOrder>("/api/billing/orders", json("POST", { sku })),
  listBillingOrders: (limit = 20) => request<{ orders: PaymentOrder[] }>(`/api/billing/orders?limit=${limit}`),
  getBillingOrder: (orderCode: string) =>
    request<PaymentOrder>(`/api/billing/orders/${encodeURIComponent(orderCode)}`),
  syncPayosOrder: (payosOrderCode: number) =>
    request<PaymentOrder>(`/api/billing/orders/sync-payos/${encodeURIComponent(String(payosOrderCode))}`, {
      method: "POST",
    }),
  cancelBillingOrder: (orderCode: string) =>
    request<PaymentOrder>(`/api/billing/orders/${encodeURIComponent(orderCode)}/cancel`, { method: "POST" }),
  simulateBillingOrderPaid: (orderCode: string) =>
    request<{ order: PaymentOrder; wallet: UserUsageSummary["wallet"]; transaction?: WalletTransaction; already_paid: boolean }>(
      `/api/billing/orders/${encodeURIComponent(orderCode)}/simulate-paid`,
      { method: "POST" },
    ),
  listWalletTransactions: (limit = 40) =>
    request<{ transactions: WalletTransaction[] }>(`/api/billing/transactions?limit=${limit}`),
  createRefundRequest: (
    orderCode: string,
    body: { reason: string; bank_name: string; bank_account_no: string; bank_account_name: string },
  ) => request<RefundRequestRecord>(`/api/billing/orders/${encodeURIComponent(orderCode)}/refund-request`, json("POST", body)),
  listMyRefunds: (limit = 30) => request<{ refunds: RefundRequestRecord[] }>(`/api/billing/refunds?limit=${limit}`),
  myStorage: () => request<MyStorageUsage>("/api/storage/me"),
  myShares: () => request<{ shares: AdminPublicShareRecord[]; limit?: number | null; plan?: string }>("/api/shares/me"),
  systemStatus: () => request<ServerStatus>("/api/system/status"),
  adminGetServerStatus: () => request<ServerStatus>("/api/admin/server-status"),
  adminSetServerStatus: (body: {
    is_closed: boolean;
    message?: string;
    estimated_reopen?: string;
    cancel_queued_jobs?: boolean;
  }) => request<ServerStatus>("/api/admin/server-status", json("POST", body)),
  adminUsage: () => request<AdminUsageAnalytics>("/api/admin/usage"),
  adminTopupWallet: (userId: number, body: { add_credits: number; plan?: string; email?: string }) =>
    request<UserUsageSummary["wallet"]>(`/api/admin/wallets/${userId}/credits`, json("POST", body)),
  adminSetUserLock: (userId: number, body: { locked: boolean; reason?: string }) =>
    request<{ user_id: number; locked: boolean; reason: string; locked_at: string | null }>(
      `/api/admin/users/${userId}/lock`,
      json("POST", body),
    ),
  adminListRefunds: (status?: string) =>
    request<{ refunds: RefundRequestRecord[] }>(`/api/admin/refunds${status ? `?status=${encodeURIComponent(status)}` : ""}`),
  adminApproveRefund: (
    refundId: number,
    body: { admin_note?: string; refund_tx_ref?: string; force_if_insufficient_credits?: boolean },
  ) =>
    request<{ order: PaymentOrder; wallet: UserUsageSummary["wallet"]; refund: RefundRequestRecord }>(
      `/api/admin/refunds/${refundId}/approve`,
      json("POST", body),
    ),
  adminRejectRefund: (refundId: number, body: { admin_note: string }) =>
    request<RefundRequestRecord>(`/api/admin/refunds/${refundId}/reject`, json("POST", body)),
  adminSyncPayosOrders: (opts?: { includeRecentExpired?: boolean; limit?: number }) => {
    const qs = new URLSearchParams();
    if (opts?.includeRecentExpired !== undefined) {
      qs.set("include_recent_expired", opts.includeRecentExpired ? "true" : "false");
    }
    if (opts?.limit !== undefined) qs.set("limit", String(opts.limit));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return request<{
      payos_configured: boolean;
      checked: number;
      paid: number;
      expired: number;
      cancelled: number;
      unchanged: number;
      orders: PaymentOrder[];
    }>(`/api/admin/orders/sync-payos${suffix}`, { method: "POST" });
  },
  adminSyncPayosOrder: (orderCode: string) =>
    request<PaymentOrder>(`/api/admin/orders/${encodeURIComponent(orderCode)}/sync-payos`, {
      method: "POST",
    }),
  adminDirectRefundOrder: (
    orderCode: string,
    body: { admin_note?: string; refund_tx_ref?: string; force_if_insufficient_credits?: boolean },
  ) =>
    request<{ order: PaymentOrder; wallet: UserUsageSummary["wallet"]; refund: RefundRequestRecord }>(
      `/api/admin/orders/${encodeURIComponent(orderCode)}/refund`,
      json("POST", body),
    ),
  adminMonitoring: (limit = 40) =>
    request<AdminMonitoringSnapshot>(`/api/admin/monitoring?limit=${limit}`),
  adminAckAlert: (alertId: number) =>
    request<SystemAlertRecord>(`/api/admin/monitoring/alerts/${alertId}/ack`, { method: "POST" }),
  adminAckAllAlerts: () =>
    request<{ acknowledged_count: number; acknowledged_by: string; acknowledged_at: string }>(
      "/api/admin/monitoring/alerts/ack-all",
      { method: "POST" },
    ),
  adminSendTestAlert: () =>
    request<SystemAlertRecord>("/api/admin/monitoring/test-alert", { method: "POST" }),
  savePracticeSession: (body: {
    project_id?: string;
    take_id?: string;
    explore_id?: string | null;
    song_title: string;
    mode: "wait" | "flow";
    practice_hand: "both" | "R" | "L";
    speed: number;
    score_total: number;
    pitch_accuracy: number;
    timing_accuracy: number;
    avg_timing_ms: number;
    hits: number;
    misses: number;
    extra_notes: number;
    max_streak: number;
    duration_sec: number;
    weak_spots: PracticeWeakSpot[];
  }) =>
    request<{
      session: PracticeSessionRecord;
      summary: PracticeHistoryResponse["summary"];
      sessions: PracticeSessionRecord[];
      leaderboard_entry?: {
        item_id: string;
        item_title: string;
        rank: number;
        total_players: number;
        is_new_best: boolean;
        score_total: number;
        best_score: number;
      } | null;
    }>("/api/practice/sessions", json("POST", body)),
  practiceSessions: (projectId?: string) => {
    const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
    return request<PracticeHistoryResponse>(`/api/practice/sessions${qs}`);
  },
  createTakeShare: (pid: string, tid: string) =>
    request<PublicShareRecord>(`${p(pid)}/takes/${encodeURIComponent(tid)}/share`, { method: "POST" }),
  revokeShare: (token: string) =>
    request<void>(`/api/shares/${encodeURIComponent(token)}`, { method: "DELETE" }),
  getPublicShare: (token: string) =>
    request<PublicShareBundle>(`/api/public/shares/${encodeURIComponent(token)}`),
};

export const urls = {
  audio: (pid: string) => appendMediaToken(apiUrl(`${p(pid)}/audio`)),
  sourceMidi: (pid: string) => appendMediaToken(apiUrl(`${p(pid)}/source.mid`)),
  takeMidi: (pid: string, tid: string) => appendMediaToken(apiUrl(`${p(pid)}/takes/${tid}/cover.mid`)),
  takeScore: (pid: string, tid: string, opts?: { fingering?: boolean; handSize?: HandSize }) => {
    const qs = new URLSearchParams();
    if (opts?.fingering !== undefined) qs.set("fingering", opts.fingering ? "true" : "false");
    if (opts?.handSize) qs.set("hand_size", opts.handSize);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return appendMediaToken(apiUrl(`${p(pid)}/takes/${tid}/score.musicxml${suffix}`));
  },
  songscriptionAudio: (sid: string) => appendMediaToken(apiUrl(`/api/songscriptions/${encodeURIComponent(sid)}/audio`)),
  songscriptionVocalAudio: (sid: string) => appendMediaToken(apiUrl(`/api/songscriptions/${encodeURIComponent(sid)}/vocal-audio`)),
  songscriptionInstrumentalAudio: (sid: string) =>
    appendMediaToken(apiUrl(`/api/songscriptions/${encodeURIComponent(sid)}/instrumental-audio?v=bsr`)),
  songscriptionStreamAudio: (sid: string, streamId: string) =>
    appendMediaToken(apiUrl(`/api/songscriptions/${encodeURIComponent(sid)}/streams/${encodeURIComponent(streamId)}/audio`)),
};
