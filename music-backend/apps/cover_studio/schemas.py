"""Pydantic request schemas and shared API constants for Harmony Auralis Cover Studio."""

from __future__ import annotations

from dataclasses import asdict

from pydantic import BaseModel, Field

from .music_asr_engine import DEFAULT_MODEL_ID

# Bump when breaking API contract changes; frontend checks API_VERSION for staleness.
API_VERSION = 5
AUDIO_EXTS = (".mp3", ".wav", ".flac", ".m4a", ".ogg", ".opus", ".aac")
MEDIA_EXTS = (*AUDIO_EXTS, ".mp4", ".webm", ".mkv")
MIDI_EXTS = (".mid", ".midi")

# Cover Studio default generation parameters over CoverParams defaults.
STUDIO_DEFAULTS = {
    "onset_bias": 4.0,
    "dynamics": 1.0,
    "fill": 0.0,
    "span": 0.0,
    "channel": 227,
    "top_p": 1.0,
}


def studio_params(values: dict | None = None) -> dict:
    """Resolve generation parameters including optional Cover Studio style vector id."""
    from piano_cover.generate import CoverParams

    values = values or {}
    return {
        **asdict(CoverParams.from_dict({**STUDIO_DEFAULTS, **values})),
        "style": values.get("style") or None,
    }


class ContinueFrom(BaseModel):
    take: str
    seconds: float = Field(ge=0)


class GenerateIn(BaseModel):
    params: dict = {}
    model: str | None = None
    count: int = Field(default=2, ge=1, le=4)
    seed: int | None = None
    continue_from: ContinueFrom | None = None


class ProjectPatch(BaseModel):
    title: str | None = None


class ScoreIn(BaseModel):
    model: str | None = None


class StyleIn(BaseModel):
    name: str = ""
    model: str | None = None


class StylePatch(BaseModel):
    name: str


class TakePatch(BaseModel):
    name: str | None = None
    favorite: bool | None = None
    memo: str | None = None


class SongscriptionPatch(BaseModel):
    title: str | None = None
    segments: list[dict] | None = None
    youtube_url: str | None = None


class SongscriptionAlignIn(BaseModel):
    lyrics_text: str
    language: str = "auto"
    model: str = DEFAULT_MODEL_ID
    isolate_vocals: bool = True


class SongscriptionRetranscribeIn(BaseModel):
    segment_ids: list[int] | None = None
    model: str | None = None
    language: str | None = None


class MidiRepairPreviewIn(BaseModel):
    target: str = "take"
    take_id: str | None = None
    options: dict = Field(default_factory=dict)
    manual_deletes: list[int] = Field(default_factory=list)
    manual_keeps: list[int] = Field(default_factory=list)
    manual_updates: list[dict] = Field(default_factory=list)
    manual_adds: list[dict] = Field(default_factory=list)


class AdaptiveArrangePreviewIn(BaseModel):
    target: str = "take"
    take_id: str | None = None
    level: str = "intermediate"
    hand_size: str = "medium"
    auto_transpose_easy_key: bool | None = None
    transpose_semitones: int = 0
    include_fingering: bool = True


class AdaptiveArrangeApplyIn(AdaptiveArrangePreviewIn):
    name: str | None = None


class AdaptiveArrangeBatchIn(BaseModel):
    target: str = "take"
    take_id: str | None = None
    hand_size: str = "medium"
    include_fingering: bool = True


class InstantScoreIn(BaseModel):
    hand_size: str = "medium"
    include_fingering: bool = True


class MidiRepairApplyIn(MidiRepairPreviewIn):
    save_mode: str = "new_take"
    name: str | None = None


class MidiRepairRevertIn(BaseModel):
    target: str = "take"
    take_id: str | None = None


class AdminWalletTopupIn(BaseModel):
    add_credits: int = Field(default=0, ge=-10000, le=100000)
    plan: str | None = None
    email: str = ""


class BillingOrderCreateIn(BaseModel):
    sku: str


class RefundRequestCreateIn(BaseModel):
    reason: str
    bank_name: str
    bank_account_no: str
    bank_account_name: str


class AdminRefundApproveIn(BaseModel):
    admin_note: str = ""
    refund_tx_ref: str = ""
    force_if_insufficient_credits: bool = False


class AdminRefundRejectIn(BaseModel):
    admin_note: str


class AdminServerStatusIn(BaseModel):
    is_closed: bool
    message: str | None = None
    estimated_reopen: str | None = None
    cancel_queued_jobs: bool = False


class AdminUserLockIn(BaseModel):
    locked: bool
    reason: str = ""


class PracticeSessionIn(BaseModel):
    project_id: str = ""
    take_id: str = ""
    explore_id: str | None = None
    song_title: str = ""
    mode: str = "wait"
    practice_hand: str = "both"
    speed: float = 1.0
    score_total: int = Field(default=0, ge=0, le=100)
    pitch_accuracy: float = Field(default=0.0, ge=0.0, le=100.0)
    timing_accuracy: float = Field(default=0.0, ge=0.0, le=100.0)
    avg_timing_ms: float = Field(default=0.0, ge=0.0)
    hits: int = Field(default=0, ge=0)
    misses: int = Field(default=0, ge=0)
    extra_notes: int = Field(default=0, ge=0)
    max_streak: int = Field(default=0, ge=0)
    duration_sec: float = Field(default=0.0, ge=0.0)
    weak_spots: list[dict] = Field(default_factory=list)


class ExplorePublishIn(BaseModel):
    project_id: str
    take_id: str
    title: str = ""
    composer: str = ""
    description: str = ""
    genre: str = "other"
    allow_clone: bool = True


class ComposeLyricsIn(BaseModel):
    topic: str = Field(max_length=1000)
    section_tags: list[str] = Field(default_factory=list, max_length=48)
    language: str = "vi"
    line_count: int = Field(default=12, ge=4, le=48)
    genre: str = "ballad"
    mood: str = "emotional"
    vocal_style: str = "female_warm"
    instrumental: bool = False
    duration_sec: int = Field(default=90, ge=15, le=300)
    composition_id: str | None = None


class CompositionCreateIn(BaseModel):
    title: str = Field(default="", max_length=140)
    topic: str = Field(default="", max_length=1000)
    language: str = "vi"
    line_count: int = Field(default=12, ge=0, le=64)
    genre: str = "ballad"
    mood: str = "emotional"
    vocal_style: str = "female_warm"
    instrumental: bool = False
    duration_sec: int = Field(default=90, ge=15, le=300)
    bpm: int = Field(default=90, ge=50, le=200)
    key_label: str = "C major"
    chords: list[str] = Field(default_factory=list)
    style_tags: str = Field(default="", max_length=600)
    lyrics_text: str = Field(default="", max_length=8000)


class CompositionPatchIn(BaseModel):
    title: str | None = None
    topic: str | None = None
    language: str | None = None
    genre: str | None = None
    mood: str | None = None
    vocal_style: str | None = None
    instrumental: bool | None = None
    duration_sec: int | None = Field(default=None, ge=15, le=300)
    bpm: int | None = Field(default=None, ge=50, le=200)
    key_label: str | None = None
    chords: list[str] | None = None
    style_tags: str | None = None
    lyrics_text: str | None = None


class CompositionGenerateIn(BaseModel):
    title: str | None = None
    lyrics_text: str | None = None
    style_tags: str | None = None
    language: str | None = None
    genre: str | None = None
    mood: str | None = None
    vocal_style: str | None = None
    instrumental: bool | None = None
    duration_sec: int | None = Field(default=None, ge=15, le=300)
    bpm: int | None = Field(default=None, ge=50, le=200)
    key_label: str | None = None
    chords: list[str] | None = None
    seed: int = -1
    inference_steps: int = Field(default=8, ge=4, le=32)


class CompositionSendStudioIn(BaseModel):
    auto_transcribe: bool = True
    force_new: bool = False


