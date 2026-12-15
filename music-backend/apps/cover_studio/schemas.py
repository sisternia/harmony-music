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
    assignment_id: int | None = None


class AcademyClassroomCreateIn(BaseModel):
    name: str
    description: str = ""
    level_tag: str = "mixed"
    teacher_name: str = ""


class AcademyClassroomPatchIn(BaseModel):
    name: str | None = None
    description: str | None = None
    level_tag: str | None = None
    archived: bool | None = None
    regenerate_invite: bool = False


class AcademyJoinIn(BaseModel):
    invite_code: str
    display_name: str = ""


class AcademyAssignmentCreateIn(BaseModel):
    project_id: str
    take_id: str
    title: str = ""
    instructions: str = ""
    hand_size: str = "medium"
    include_fingering: bool = True
    target_score: int = Field(default=80, ge=0, le=100)
    target_tempo_pct: int = Field(default=100, ge=25, le=150)
    practice_hand: str = "both"
    due_at: str | None = None


class AcademyFeedbackIn(BaseModel):
    feedback: str = ""

