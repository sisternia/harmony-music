"""Adaptive Difficulty Arranger ("1 Song — 4 Levels") & Key Detection Engine.

Academic Core Contribution for Harmony Auralis:
  1. Krumhansl-Schmuckler tonal key detection (`detect_musical_key`) across all 24
     major/minor keys with duration, velocity, and bass-register root weighting.
  2. Transparent 5-axis quantitative Piano Difficulty Model (`evaluate_piano_difficulty`):
     note density, polyphony complexity, intra-hand span strain, inter-onset leap
     velocity, and black-key complexity -> Grade 1.0..10.0 + biomechanical Viterbi
     ergonomics.
  3. 4 Pedagogical Real-Time Arranging Algorithms (`arrange_for_difficulty`):
     - `beginner`            (Nhập môn · Grade 1-2): optional white-key transposition
                             to C Major / A Minor, skyline melody preservation, beat-anchored
                             LH bass/shell reduction, span <= 8 semitones.
     - `intermediate`        (Trung cấp · Grade 4-5): expressive melody + 3rd/6th voicings,
                             arpeggiated LH accompaniment, span <= 11 semitones, polyphony <= 5.
     - `concert`             (Biểu diễn · Grade 7-8+): full virtuoso texture & dynamics
                             within human biomechanical feasibility (span <= 14, poly <= 8).
     - `vocal_accompaniment` (Đệm hát · Sing & Play): attenuates redundant lead-melody
                             hits while enriching mid-register chordal comping & bass foundation.
"""

from __future__ import annotations

import math
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np

from .midi_repair import (
    MAX_PIANO_PITCH,
    MIN_PIANO_PITCH,
    _NoteItem,
    _compute_releases,
    _load_midi_elements,
)
from .piano_fingering import (
    compute_piano_fingering,
    is_black_key,
    midi_to_fingered_musicxml,
    normalize_hand_size,
    split_notes_to_hands,
)

DIFFICULTY_LEVELS = ("beginner", "intermediate", "concert", "vocal_accompaniment")

DIFFICULTY_SPECS: tuple[dict[str, Any], ...] = (
    {
        "id": "beginner",
        "label": "Nhập môn (Beginner)",
        "grade": "Grade 1–2",
        "tagline": "Đổi về Đô trưởng / La thứ, giữ trọn giai điệu, tay trái nhẹ nhàng (quãng ≤ 8).",
        "default_auto_transpose": True,
    },
    {
        "id": "intermediate",
        "label": "Trung cấp (Intermediate)",
        "grade": "Grade 4–5",
        "tagline": "Giữ giọng gốc, đệm arpeggio/pop hài hòa, tối đa 5 nốt đồng thời (quãng ≤ 11).",
        "default_auto_transpose": False,
    },
    {
        "id": "concert",
        "label": "Biểu diễn (Concert)",
        "grade": "Grade 7–8+",
        "tagline": "Giữ trọn hòa âm dày, câu lót & sắc thái mạnh trong giới hạn sinh cơ học bàn tay.",
        "default_auto_transpose": False,
    },
    {
        "id": "vocal_accompaniment",
        "label": "Đệm hát (Sing & Play)",
        "grade": "Accompaniment",
        "tagline": "Giảm nốt giai điệu chính, làm dày hợp âm đệm giữa & bè trầm để vừa đàn vừa hát.",
        "default_auto_transpose": False,
    },
)

# Krumhansl-Kessler tonal hierarchy profiles (C=0 .. B=11)
_KK_MAJOR = np.asarray([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88], dtype=np.float64)
_KK_MINOR = np.asarray([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17], dtype=np.float64)

_MAJOR_KEY_META: tuple[tuple[str, str, int], ...] = (
    ("C Major", "Đô trưởng (C)", 0),
    ("Db Major", "Rê giáng trưởng (Db)", -5),
    ("D Major", "Rê trưởng (D)", 2),
    ("Eb Major", "Mi giáng trưởng (Eb)", -3),
    ("E Major", "Mi trưởng (E)", 4),
    ("F Major", "Fa trưởng (F)", -1),
    ("F# Major", "Fa thăng trưởng (F#)", 6),
    ("G Major", "Son trưởng (G)", 1),
    ("Ab Major", "La giáng trưởng (Ab)", -4),
    ("A Major", "La trưởng (A)", 3),
    ("Bb Major", "Si giáng trưởng (Bb)", -2),
    ("B Major", "Si trưởng (B)", 5),
)

_MINOR_KEY_META: tuple[tuple[str, str, int], ...] = (
    ("C Minor", "Đô thứ (Cm)", -3),
    ("C# Minor", "Đô thăng thứ (C#m)", 4),
    ("D Minor", "Rê thứ (Dm)", -1),
    ("Eb Minor", "Mi giáng thứ (Ebm)", -6),
    ("E Minor", "Mi thứ (Em)", 1),
    ("F Minor", "Fa thứ (Fm)", -4),
    ("F# Minor", "Fa thăng thứ (F#m)", 3),
    ("G Minor", "Son thứ (Gm)", -2),
    ("G# Minor", "Son thăng thứ (G#m)", 5),
    ("A Minor", "La thứ (Am)", 0),
    ("Bb Minor", "Si giáng thứ (Bbm)", -5),
    ("B Minor", "Si thứ (Bm)", 2),
)


@dataclass
class ArrangeOptions:
    level: str = "intermediate"
    hand_size: str = "medium"
    auto_transpose_easy_key: bool | None = None  # Defaults True for beginner, False otherwise
    transpose_semitones: int = 0
    include_fingering: bool = True

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> ArrangeOptions:
        data = raw or {}
        level = str(data.get("level") or "intermediate").strip().lower()
        if level not in DIFFICULTY_LEVELS:
            level = "intermediate"
        hand_size = normalize_hand_size(data.get("hand_size"))
        raw_auto = data.get("auto_transpose_easy_key")
        auto_tr: bool | None = None if raw_auto is None else bool(raw_auto)
        tr = int(np.clip(int(data.get("transpose_semitones") or 0), -12, 12))
        inc_f = bool(data.get("include_fingering", True))
        return cls(
            level=level,
            hand_size=hand_size,
            auto_transpose_easy_key=auto_tr,
            transpose_semitones=tr,
            include_fingering=inc_f,
        )


def normalize_difficulty_level(raw: str | None) -> str:
    val = str(raw or "intermediate").strip().lower()
    return val if val in DIFFICULTY_LEVELS else "intermediate"


def _shortest_semitone_shift(from_pc: int, to_pc: int) -> int:
    diff = (int(to_pc) - int(from_pc)) % 12
    return diff - 12 if diff > 6 else diff


def key_info_for(tonic_pc: int, mode: str) -> dict[str, Any]:
    pc = int(tonic_pc) % 12
    m = "minor" if str(mode).lower() == "minor" else "major"
    en, vi, fifths = (_MINOR_KEY_META if m == "minor" else _MAJOR_KEY_META)[pc]
    target_white_pc = 9 if m == "minor" else 0  # A minor or C major
    return {
        "tonic_pc": pc,
        "mode": m,
        "label": en,
        "label_vi": vi,
        "fifths": fifths,
        "white_key_shift": _shortest_semitone_shift(pc, target_white_pc),
    }


def detect_musical_key(notes: list[dict[str, Any]]) -> dict[str, Any]:
    """Estimate musical key (tonic + major/minor) using Krumhansl-Schmuckler tonal profiles."""
    if not notes:
        return {**key_info_for(0, "major"), "confidence": 0.0}

    hist = np.zeros(12, dtype=np.float64)
    bass_hist = np.zeros(12, dtype=np.float64)
    for n in notes:
        p = int(n["pitch"])
        dur = min(2.5, max(0.05, float(n.get("duration", 0.25))))
        vel = float(n.get("velocity", 80))
        w = dur * (0.45 + 0.55 * (vel / 127.0))
        pc = p % 12
        hist[pc] += w
        if p < 52:  # Below E3 — bass roots carry strong harmonic tonic evidence
            bass_hist[pc] += w

    if float(hist.sum()) <= 1e-9:
        return {**key_info_for(0, "major"), "confidence": 0.0}

    combined = hist + 0.35 * bass_hist
    c_mean = float(combined.mean())
    c_std = float(combined.std())
    if c_std <= 1e-9:
        return {**key_info_for(0, "major"), "confidence": 0.0}
    c_norm = (combined - c_mean) / c_std

    best_score = -2.0
    second_score = -2.0
    best_pc = 0
    best_mode = "major"

    for mode, base_prof in (("major", _KK_MAJOR), ("minor", _KK_MINOR)):
        p_norm = (base_prof - base_prof.mean()) / max(1e-9, float(base_prof.std()))
        for tonic in range(12):
            rotated = np.roll(p_norm, tonic)
            corr = float(np.dot(c_norm, rotated) / 12.0)
            if corr > best_score:
                second_score = best_score
                best_score = corr
                best_pc = tonic
                best_mode = mode
            elif corr > second_score:
                second_score = corr

    # Confidence combines correlation strength and margin over runner-up key
    margin = max(0.0, best_score - second_score)
    conf = round(float(np.clip(0.55 * max(0.0, best_score) + 0.45 * min(1.0, margin * 4.0), 0.0, 1.0)), 3)
    return {**key_info_for(best_pc, best_mode), "confidence": conf}


def _difficulty_grade_label(score: float) -> tuple[str, str]:
    if score < 2.8:
        return "Grade 1–2 · Nhập môn", "beginner"
    if score < 4.5:
        return "Grade 3–4 · Sơ trung cấp", "elementary"
    if score < 6.4:
        return "Grade 5–6 · Trung cấp", "intermediate"
    if score < 8.1:
        return "Grade 7–8 · Nâng cao", "advanced"
    return "Grade 9–10 · Biểu diễn (Virtuoso)", "virtuoso"


def evaluate_piano_difficulty(
    notes: list[dict[str, Any]],
    *,
    hand_size: str = "medium",
    split_pitch: int = 60,
    precomputed_fingering: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute a transparent 5-axis quantitative Piano Difficulty score (1.0..10.0)
    plus biomechanical Viterbi Auto-Fingering telemetry."""
    h_size = normalize_hand_size(hand_size)
    if not notes:
        return {
            "difficulty_score": 1.0,
            "grade_label": "Grade 1–2 · Nhập môn",
            "tier": "beginner",
            "duration_sec": 0.0,
            "note_count": 0,
            "notes_per_sec": 0.0,
            "avg_polyphony": 0.0,
            "p95_polyphony": 0,
            "max_polyphony": 0,
            "max_rh_span": 0,
            "max_lh_span": 0,
            "avg_leap_semitones": 0.0,
            "black_key_ratio": 0.0,
            "axes": {
                "note_density": 0,
                "polyphony": 0,
                "hand_span": 0,
                "hand_leaps": 0,
                "black_keys": 0,
            },
            "fingering": {
                "hand_size": h_size,
                "ergonomic_score": 100,
                "avg_cost_per_slice": 0.0,
                "hand_shifts": 0,
                "awkward_crossings": 0,
                "thumb_on_black": 0,
            },
        }

    ordered = sorted(notes, key=lambda x: (float(x["onset"]), int(x["pitch"])))
    t_start = float(ordered[0]["onset"])
    t_end = max(float(n["onset"]) + max(0.05, float(n.get("duration", 0.25))) for n in ordered)
    span_sec = max(1.0, t_end - t_start)

    # 1. Note density (overall NPS + p95 2-second burst density)
    nps = len(ordered) / span_sec
    n_bins = max(1, int(math.ceil(span_sec / 2.0)))
    bin_counts = np.zeros(n_bins, dtype=np.float64)
    for n in ordered:
        b = min(n_bins - 1, max(0, int((float(n["onset"]) - t_start) / 2.0)))
        bin_counts[b] += 0.5  # notes per second in 2s window
    burst_nps = float(np.percentile(bin_counts, 95)) if bin_counts.size > 0 else nps
    density_axis = int(round(float(np.clip((0.55 * nps + 0.45 * burst_nps) / 14.0 * 100.0, 0.0, 100.0))))

    # 2. Simultaneous polyphony slices
    slices: list[list[dict[str, Any]]] = [[ordered[0]]]
    for n in ordered[1:]:
        if float(n["onset"]) - float(slices[-1][0]["onset"]) <= 0.035:
            slices[-1].append(n)
        else:
            slices.append([n])
    poly_sizes = np.asarray([len(sl) for sl in slices], dtype=np.float64)
    avg_poly = float(poly_sizes.mean())
    p95_poly = int(round(float(np.percentile(poly_sizes, 95))))
    max_poly = int(poly_sizes.max())
    poly_axis = int(round(float(np.clip(((avg_poly - 1.0) * 18.0 + max(0, p95_poly - 2) * 11.0), 0.0, 100.0))))

    # 3. Hand separation (respect pre-assigned "L"/"R" labels from arranger!), intra-hand span, & leaps
    if ordered and all(n.get("hand") in ("L", "R") for n in ordered):
        lh = [n for n in ordered if n["hand"] == "L"]
        rh = [n for n in ordered if n["hand"] == "R"]
    else:
        lh, rh = split_notes_to_hands(ordered, split_pitch=split_pitch, max_hand_span=15)

    def _hand_spans_and_leaps(h_notes: list[dict[str, Any]]) -> tuple[int, float, float]:
        if not h_notes:
            return 0, 0.0, 0.0
        hs = sorted(h_notes, key=lambda x: (float(x["onset"]), int(x["pitch"])))
        hsl: list[list[dict[str, Any]]] = [[hs[0]]]
        for item in hs[1:]:
            if float(item["onset"]) - float(hsl[-1][0]["onset"]) <= 0.035:
                hsl[-1].append(item)
            else:
                hsl.append([item])
        spans = [max(x["pitch"] for x in g) - min(x["pitch"] for x in g) for g in hsl if len(g) >= 2]
        max_sp = max(spans) if spans else 0
        p90_sp = float(np.percentile(spans, 90)) if spans else 0.0
        leaps: list[float] = []
        leap_vel: list[float] = []
        for i in range(1, len(hsl)):
            prev_c = sum(x["pitch"] for x in hsl[i - 1]) / len(hsl[i - 1])
            curr_c = sum(x["pitch"] for x in hsl[i]) / len(hsl[i])
            dist = abs(curr_c - prev_c)
            dt = max(0.08, float(hsl[i][0]["onset"]) - float(hsl[i - 1][0]["onset"]))
            leaps.append(dist)
            leap_vel.append(dist / min(dt, 1.0))
        avg_leap = float(np.mean(leaps)) if leaps else 0.0
        p90_vel = float(np.percentile(leap_vel, 90)) if leap_vel else 0.0
        return max_sp, p90_sp, (0.5 * avg_leap + 0.5 * min(30.0, p90_vel * 0.45))

    lh_max_sp, lh_p90_sp, lh_leap_metric = _hand_spans_and_leaps(lh)
    rh_max_sp, rh_p90_sp, rh_leap_metric = _hand_spans_and_leaps(rh)
    max_sp_overall = max(lh_max_sp, rh_max_sp)
    p90_sp_overall = max(lh_p90_sp, rh_p90_sp)
    span_axis = int(round(float(np.clip((0.45 * max_sp_overall + 0.55 * p90_sp_overall) / 14.0 * 100.0, 0.0, 100.0))))

    leap_combined = max(lh_leap_metric, rh_leap_metric)
    leap_axis = int(round(float(np.clip(leap_combined / 14.0 * 100.0, 0.0, 100.0))))

    # 4. Black-key ratio (proxy for tonal & fingering complexity)
    black_ratio = sum(1 for n in ordered if is_black_key(int(n["pitch"]))) / max(1, len(ordered))
    black_axis = int(round(float(np.clip((black_ratio / 0.50) * 100.0, 0.0, 100.0))))

    # 5. Biomechanical Viterbi fingering telemetry (reuse precomputed result when available)
    fing = precomputed_fingering if precomputed_fingering is not None else compute_piano_fingering(lh + rh, hand_size=h_size)
    ergo_strain = 100.0 - float(fing["ergonomic_score"])

    # Weighted 1.0..10.0 difficulty index
    composite_0_100 = (
        0.26 * density_axis
        + 0.22 * poly_axis
        + 0.20 * span_axis
        + 0.16 * leap_axis
        + 0.08 * black_axis
        + 0.08 * ergo_strain
    )
    difficulty_score = round(float(np.clip(1.0 + (composite_0_100 / 100.0) * 9.0, 1.0, 10.0)), 1)
    grade_label, tier = _difficulty_grade_label(difficulty_score)

    return {
        "difficulty_score": difficulty_score,
        "grade_label": grade_label,
        "tier": tier,
        "duration_sec": round(t_end, 3),
        "note_count": len(ordered),
        "notes_per_sec": round(nps, 2),
        "avg_polyphony": round(avg_poly, 2),
        "p95_polyphony": p95_poly,
        "max_polyphony": max_poly,
        "max_rh_span": rh_max_sp,
        "max_lh_span": lh_max_sp,
        "avg_leap_semitones": round(leap_combined, 2),
        "black_key_ratio": round(black_ratio, 3),
        "axes": {
            "note_density": density_axis,
            "polyphony": poly_axis,
            "hand_span": span_axis,
            "hand_leaps": leap_axis,
            "black_keys": black_axis,
        },
        "fingering": {
            "hand_size": h_size,
            "ergonomic_score": fing["ergonomic_score"],
            "avg_cost_per_slice": fing["avg_cost_per_slice"],
            "hand_shifts": fing["hand_shifts"],
            "awkward_crossings": fing["awkward_crossings"],
            "thumb_on_black": fing["thumb_on_black"],
            "left_hand_counts": fing["left_hand"]["finger_counts"],
            "right_hand_counts": fing["right_hand"]["finger_counts"],
        },
    }


def _dedup_and_trim_overlaps(notes: list[dict[str, Any]], *, min_gap: float = 0.015) -> list[dict[str, Any]]:
    by_pitch: dict[int, list[dict[str, Any]]] = {}
    for n in notes:
        by_pitch.setdefault(int(n["pitch"]), []).append(dict(n))
    out: list[dict[str, Any]] = []
    for plist in by_pitch.values():
        plist.sort(key=lambda x: (float(x["onset"]), -int(x["velocity"])))
        kept: list[dict[str, Any]] = []
        for item in plist:
            if kept and float(item["onset"]) - float(kept[-1]["onset"]) <= 0.03:
                if int(item["velocity"]) > int(kept[-1]["velocity"]):
                    kept[-1] = item
                continue
            if kept:
                prev = kept[-1]
                max_end = float(item["onset"]) - min_gap
                if float(prev["onset"]) + float(prev["duration"]) > max_end:
                    prev["duration"] = max(0.03, round(max_end - float(prev["onset"]), 4))
            kept.append(item)
        out.extend(kept)
    out.sort(key=lambda x: (float(x["onset"]), int(x["pitch"])))
    return out


def _cap_hand_chord(
    chord: list[dict[str, Any]],
    *,
    hand: str,
    max_notes: int,
    max_span: int,
) -> list[dict[str, Any]]:
    """Reduce a single hand's simultaneous chord to satisfy `max_notes` & `max_span`
    while preserving the musical melody (RH top) or harmonic bass root (LH bottom)."""
    if not chord:
        return []
    ordered = sorted(chord, key=lambda x: int(x["pitch"]))
    # Remove duplicate pitches inside the slice
    uniq: dict[int, dict[str, Any]] = {}
    for n in ordered:
        p = int(n["pitch"])
        if p not in uniq or int(n["velocity"]) > int(uniq[p]["velocity"]):
            uniq[p] = n
    items = [uniq[p] for p in sorted(uniq.keys())]

    if hand == "R":
        # Anchor on top melody note (highest pitch)
        anchor = items[-1]
        in_span = [n for n in items if anchor["pitch"] - n["pitch"] <= max_span]
        if len(in_span) <= max_notes:
            return in_span
        if max_notes == 1:
            return [anchor]
        if max_notes == 2:
            # Prefer a rich harmonic 3rd/6th/4th/5th below melody when available
            below = in_span[:-1]
            preferred = min(
                below,
                key=lambda n: (
                    0 if (anchor["pitch"] - n["pitch"]) in (3, 4, 8, 9) else 1,
                    abs((anchor["pitch"] - n["pitch"]) - 4),
                    -int(n["velocity"]),
                ),
            )
            return sorted([preferred, anchor], key=lambda x: int(x["pitch"]))
        # Keep top anchor + bottom within span + strongest inner harmony tones
        picks = [in_span[0], anchor]
        mid = sorted(in_span[1:-1], key=lambda n: (-int(n["velocity"]), abs((anchor["pitch"] - n["pitch"]) - 4)))
        picks.extend(mid[: max(0, max_notes - 2)])
        return sorted(picks, key=lambda x: int(x["pitch"]))

    # Left Hand: anchor on lowest bass root
    anchor = items[0]
    in_span = [n for n in items if n["pitch"] - anchor["pitch"] <= max_span]
    if len(in_span) <= max_notes:
        return in_span
    if max_notes == 1:
        return [anchor]
    if max_notes == 2:
        above = in_span[1:]
        # Prefer stable open 5th (7), octave (12 if allowed), or 3rd (3/4) above bass root
        preferred = min(
            above,
            key=lambda n: (
                0 if (n["pitch"] - anchor["pitch"]) in (7, 12, 4, 3) else 1,
                abs((n["pitch"] - anchor["pitch"]) - 7),
                -int(n["velocity"]),
            ),
        )
        return sorted([anchor, preferred], key=lambda x: int(x["pitch"]))
    picks = [anchor, in_span[-1]]
    mid = sorted(in_span[1:-1], key=lambda n: (-int(n["velocity"]), abs((n["pitch"] - anchor["pitch"]) - 7)))
    picks.extend(mid[: max(0, max_notes - 2)])
    return sorted(picks, key=lambda x: int(x["pitch"]))


def _group_hand_slices(notes: list[dict[str, Any]], window_sec: float = 0.035) -> list[list[dict[str, Any]]]:
    if not notes:
        return []
    ordered = sorted(notes, key=lambda x: (float(x["onset"]), int(x["pitch"])))
    slices: list[list[dict[str, Any]]] = [[ordered[0]]]
    for n in ordered[1:]:
        if float(n["onset"]) - float(slices[-1][0]["onset"]) <= window_sec:
            slices[-1].append(n)
        else:
            slices.append([n])
    return slices


def _nearest_beat_dist(onset: float, beats: list[float]) -> float:
    if not beats:
        return 0.0
    arr = np.asarray(beats, dtype=np.float64)
    idx = int(np.clip(np.searchsorted(arr, onset), 0, len(arr) - 1))
    d1 = abs(onset - float(arr[idx]))
    d2 = abs(onset - float(arr[max(0, idx - 1)]))
    return min(d1, d2)


def _clean_pedals_for_level(
    pedals: list[tuple[float, float]],
    chords: list[tuple[float, str]],
    *,
    max_dur: float,
    keep_pedals: bool = True,
) -> list[tuple[float, float]]:
    if not keep_pedals or not pedals:
        return []
    chord_times = sorted(c[0] for c in chords)
    out: list[tuple[float, float]] = []
    for s, e in sorted(pedals):
        if e - s < 0.09:
            continue
        cur = s
        for ct in chord_times:
            if cur + 0.25 < ct < e - 0.20:
                out.append((round(cur, 3), round(min(cur + max_dur, ct - 0.03), 3)))
                cur = ct
        if e - cur >= 0.09:
            out.append((round(cur, 3), round(min(e, cur + max_dur), 3)))
    return out


def arrange_for_difficulty(
    orig_notes: list[dict[str, Any]],
    orig_pedals: list[tuple[float, float]],
    beats: list[float],
    chords: list[tuple[float, str]],
    options: ArrangeOptions,
) -> tuple[list[dict[str, Any]], list[tuple[float, float]], dict[str, Any]]:
    """Transform piano MIDI notes & pedals into the requested pedagogical difficulty level."""
    level = normalize_difficulty_level(options.level)
    detected_key = detect_musical_key(orig_notes)

    auto_tr = options.auto_transpose_easy_key
    if auto_tr is None:
        auto_tr = (level == "beginner")

    effective_shift = int(options.transpose_semitones)
    if effective_shift == 0 and auto_tr:
        effective_shift = int(detected_key["white_key_shift"])

    target_key = key_info_for((int(detected_key["tonic_pc"]) + effective_shift) % 12, str(detected_key["mode"]))

    # Step 1: Remove extreme transcription noise & apply pitch transposition safely inside 88 keys
    base_notes: list[dict[str, Any]] = []
    for i, n in enumerate(orig_notes):
        dur = max(0.02, float(n.get("duration", 0.25)))
        vel = int(np.clip(int(n.get("velocity", 80)), 1, 127))
        if dur < 0.032 and vel < 32:
            continue
        p = int(n["pitch"]) + effective_shift
        while p < MIN_PIANO_PITCH:
            p += 12
        while p > MAX_PIANO_PITCH:
            p -= 12
        base_notes.append(
            {
                "idx": i,
                "onset": max(0.0, float(n["onset"])),
                "duration": dur,
                "pitch": p,
                "velocity": vel,
            }
        )

    base_notes = _dedup_and_trim_overlaps(base_notes)
    if not base_notes:
        return [], [], {
            "level": level,
            "detected_key": detected_key,
            "target_key": target_key,
            "transpose_semitones": effective_shift,
        }

    # Estimate median beat duration for rhythmic thinning decisions
    beat_sec = float(np.median(np.diff(beats))) if len(beats) >= 2 else 0.5
    beat_sec = float(np.clip(beat_sec, 0.25, 1.2))

    # Step 2: Smooth DP Hand Separation
    lh_raw, rh_raw = split_notes_to_hands(base_notes, split_pitch=60, max_hand_span=14)
    lh_slices = _group_hand_slices(lh_raw)
    rh_slices = _group_hand_slices(rh_raw)

    arranged: list[dict[str, Any]] = []
    pedals_out: list[tuple[float, float]] = list(orig_pedals)

    if level == "beginner":
        # RIGHT HAND: Clear singable single-note skyline melody (strictly playable at beginner tempo)
        last_rh_onset = -10.0
        min_rh_ioi = max(0.16, beat_sec * 0.36)
        rh_kept: list[dict[str, Any]] = []
        for sl in rh_slices:
            onset = float(sl[0]["onset"])
            top = max(sl, key=lambda x: (int(x["pitch"]), int(x["velocity"])))
            if onset - last_rh_onset < min_rh_ioi and int(top["velocity"]) < 88:
                continue
            vel = int(np.clip(int(round(62 + (top["velocity"] / 127.0) * 34)) + 8, 52, 102))
            rh_kept.append({**top, "hand": "R", "velocity": vel, "duration": max(0.16, float(top["duration"]))})
            last_rh_onset = onset

        # LEFT HAND: Beat/half-bar anchored bass root + gentle shell (<= 2 notes, span <= 8 semitones, strictly below RH)
        last_lh_onset = -10.0
        min_lh_ioi = max(0.38, beat_sec * 0.85)
        lh_kept: list[dict[str, Any]] = []
        rh_onsets_arr = np.asarray([float(n["onset"]) for n in rh_kept], dtype=np.float64) if rh_kept else np.zeros((0,), dtype=np.float64)
        for sl in lh_slices:
            onset = float(sl[0]["onset"])
            if onset - last_lh_onset < min_lh_ioi:
                continue
            chosen = _cap_hand_chord(sl, hand="L", max_notes=2, max_span=8)
            # Determine lowest nearby RH melody pitch so LH never crosses above RH after transposition
            rh_ceiling = 62
            if rh_onsets_arr.size > 0:
                idx_r = int(np.clip(np.searchsorted(rh_onsets_arr, onset), 0, rh_onsets_arr.size - 1))
                nearby = [
                    int(rh_kept[k]["pitch"])
                    for k in range(max(0, idx_r - 1), min(len(rh_kept), idx_r + 2))
                    if abs(float(rh_kept[k]["onset"]) - onset) <= 0.25
                ]
                if nearby:
                    rh_ceiling = min(nearby) - 2
            adj_lh: list[dict[str, Any]] = []
            for c in chosen:
                p = int(c["pitch"])
                if p < 36:
                    p += 12
                while p > rh_ceiling and p - 12 >= 36:
                    p -= 12
                if p <= rh_ceiling:
                    vel = int(np.clip(int(round(44 + (c["velocity"] / 127.0) * 30)), 38, 76))
                    dur = max(float(c["duration"]), min(beat_sec * 1.2, 0.55))
                    adj_lh.append({**c, "hand": "L", "pitch": p, "velocity": vel, "duration": dur})
            if adj_lh:
                lh_kept.extend(_cap_hand_chord(adj_lh, hand="L", max_notes=2, max_span=8))
                last_lh_onset = onset

        arranged = _enforce_per_hand_bounds(rh_kept + lh_kept, max_rh_notes=1, max_rh_span=7, max_lh_notes=2, max_lh_span=8)
        arranged = _enforce_global_polyphony(arranged, max_polyphony=3)
        pedals_out = _clean_pedals_for_level(orig_pedals, chords, max_dur=2.4, keep_pedals=True)

    elif level == "intermediate":
        # RIGHT HAND: Melody + tasteful 3rd/6th harmonic support (<= 3 notes, span <= 11 semitones)
        for sl in rh_slices:
            chosen = _cap_hand_chord(sl, hand="R", max_notes=3, max_span=11)
            top_p = max(x["pitch"] for x in chosen)
            for c in chosen:
                vel = int(np.clip(c["velocity"] + (8 if c["pitch"] == top_p else -3), 40, 110))
                arranged.append({**c, "hand": "R", "velocity": vel})

        # LEFT HAND: Flowing arpeggio/pop accompaniment (<= 3 notes, span <= 12 semitones / 1 octave)
        last_lh_onset = -10.0
        min_lh_ioi = max(0.085, beat_sec * 0.19)
        for sl in lh_slices:
            onset = float(sl[0]["onset"])
            if onset - last_lh_onset < min_lh_ioi and len(sl) == 1 and int(sl[0]["velocity"]) < 62:
                continue
            chosen = _cap_hand_chord(sl, hand="L", max_notes=3, max_span=12)
            for c in chosen:
                vel = int(np.clip(c["velocity"] - 4, 36, 98))
                arranged.append({**c, "hand": "L", "velocity": vel})
            last_lh_onset = onset

        arranged = _enforce_per_hand_bounds(arranged, max_rh_notes=3, max_rh_span=11, max_lh_notes=3, max_lh_span=12)
        arranged = _enforce_global_polyphony(arranged, max_polyphony=5)
        pedals_out = _clean_pedals_for_level(orig_pedals, chords, max_dur=3.2, keep_pedals=True)

    elif level == "concert":
        # Full expressive concert texture within human biomechanical reach (span <= 14, poly <= 8)
        for sl in rh_slices:
            chosen = _cap_hand_chord(sl, hand="R", max_notes=4, max_span=14)
            top_p = max(x["pitch"] for x in chosen)
            for c in chosen:
                vel = int(np.clip(c["velocity"] + (7 if c["pitch"] == top_p else 0), 30, 118))
                arranged.append({**c, "hand": "R", "velocity": vel})

        for sl in lh_slices:
            chosen = _cap_hand_chord(sl, hand="L", max_notes=4, max_span=14)
            for c in chosen:
                vel = int(np.clip(c["velocity"], 28, 114))
                arranged.append({**c, "hand": "L", "velocity": vel})

        arranged = _enforce_per_hand_bounds(arranged, max_rh_notes=4, max_rh_span=14, max_lh_notes=4, max_lh_span=14)
        arranged = _enforce_global_polyphony(arranged, max_polyphony=8)
        pedals_out = _clean_pedals_for_level(orig_pedals, chords, max_dur=4.0, keep_pedals=True)

    else:  # vocal_accompaniment ("Đệm hát · Sing & Play")
        # Thin redundant high single-note melody hits so the singer has sonic headroom;
        # preserve chordal guide tones on downbeats & warm mid-register rhythmic comping + bass!
        last_comp_onset = -10.0
        for sl in rh_slices:
            onset = float(sl[0]["onset"])
            on_beat = _nearest_beat_dist(onset, beats) <= 0.09
            top = max(sl, key=lambda x: int(x["pitch"]))

            if len(sl) == 1:
                if not on_beat or (onset - last_comp_onset) < beat_sec * 0.45:
                    continue
                p = int(top["pitch"])
                if p > 76:
                    p -= 12
                vel = int(np.clip(int(round(top["velocity"] * 0.68)), 42, 74))
                arranged.append({**top, "hand": "R", "pitch": p, "velocity": vel, "duration": max(0.22, float(top["duration"]))})
                last_comp_onset = onset
            else:
                inner = sorted(sl, key=lambda x: int(x["pitch"]))
                if len(inner) >= 3 and inner[-1]["pitch"] >= 65:
                    inner = inner[:-1]
                elif len(inner) == 2 and inner[-1]["pitch"] >= 72:
                    inner = [inner[0], {**inner[1], "pitch": inner[1]["pitch"] - 12}]
                chosen = _cap_hand_chord(inner, hand="R", max_notes=3, max_span=10)
                for c in chosen:
                    vel = int(np.clip(int(round(c["velocity"] * 0.84)), 44, 86))
                    arranged.append({**c, "hand": "R", "velocity": vel})
                last_comp_onset = onset

        for sl in lh_slices:
            chosen = _cap_hand_chord(sl, hand="L", max_notes=3, max_span=12)
            low_p = min(x["pitch"] for x in chosen)
            for c in chosen:
                vel = int(np.clip(c["velocity"] + (4 if c["pitch"] == low_p else -2), 46, 94))
                arranged.append({**c, "hand": "L", "velocity": vel})

        arranged = _enforce_per_hand_bounds(arranged, max_rh_notes=3, max_rh_span=10, max_lh_notes=3, max_lh_span=12)
        arranged = _enforce_global_polyphony(arranged, max_polyphony=6)
        pedals_out = _clean_pedals_for_level(orig_pedals, chords, max_dur=3.0, keep_pedals=True)

    arranged = _dedup_and_trim_overlaps(arranged)
    # Re-index cleanly
    for i, n in enumerate(arranged):
        n["idx"] = i

    meta = {
        "level": level,
        "detected_key": detected_key,
        "target_key": target_key,
        "transpose_semitones": effective_shift,
    }
    return arranged, pedals_out, meta


def _enforce_per_hand_bounds(
    notes: list[dict[str, Any]],
    *,
    max_rh_notes: int,
    max_rh_span: int,
    max_lh_notes: int,
    max_lh_span: int,
) -> list[dict[str, Any]]:
    """Guarantee every simultaneous LH/RH slice strictly satisfies the level's note & span invariants."""
    out: list[dict[str, Any]] = []
    for hand, m_notes, m_span in (("L", max_lh_notes, max_lh_span), ("R", max_rh_notes, max_rh_span)):
        h_items = [n for n in notes if n.get("hand") == hand]
        for sl in _group_hand_slices(h_items, window_sec=0.04):
            out.extend(_cap_hand_chord(sl, hand=hand, max_notes=m_notes, max_span=m_span))
    out.sort(key=lambda x: (float(x["onset"]), int(x["pitch"])))
    return out


def _enforce_global_polyphony(notes: list[dict[str, Any]], *, max_polyphony: int) -> list[dict[str, Any]]:
    """Trim excess simultaneous notes across both hands while always keeping lowest bass & highest melody."""
    slices = _group_hand_slices(notes)
    out: list[dict[str, Any]] = []
    for sl in slices:
        if len(sl) <= max_polyphony:
            out.extend(sl)
            continue
        ordered = sorted(sl, key=lambda x: int(x["pitch"]))
        kept = [ordered[0], ordered[-1]]
        inner = sorted(ordered[1:-1], key=lambda x: -int(x["velocity"]))
        kept.extend(inner[: max(0, max_polyphony - 2)])
        out.extend(sorted(kept, key=lambda x: int(x["pitch"])))
    return out


def _notes_to_cover_view(notes: list[dict[str, Any]], pedals: list[tuple[float, float]]) -> list[list[float | int]]:
    items = [
        _NoteItem(
            orig_idx=int(n.get("idx", i)),
            onset=float(n["onset"]),
            duration=float(n["duration"]),
            pitch=int(n["pitch"]),
            velocity=int(n["velocity"]),
        )
        for i, n in enumerate(notes)
    ]
    return _compute_releases(items, pedals)


def _copy_score_metadata(out_score: Any, meta_ref: Any) -> None:
    """Copy tempo, time signature, key signature, and chord markers cleanly without requiring tsumugi."""
    try:
        from piano_cover.metadata import apply_metadata

        apply_metadata(out_score, meta_ref)
        return
    except Exception:
        pass
    for t in getattr(meta_ref, "tempos", []):
        out_score.tempos.append(t)
    for ts in getattr(meta_ref, "time_signatures", []):
        out_score.time_signatures.append(ts)
    for ks in getattr(meta_ref, "key_signatures", []):
        out_score.key_signatures.append(ks)
    for m in getattr(meta_ref, "markers", []):
        out_score.markers.append(m)


def preview_adaptive_arrangement(
    midi_path: Path,
    options: ArrangeOptions,
    *,
    source_beats: list[float] | None = None,
    source_chords: list[tuple[float, str]] | None = None,
) -> dict[str, Any]:
    """Compute non-destructive Before/After difficulty grading, Viterbi Auto-Fingering,
    and CoverView playable notes for live Studio auditioning."""
    orig_items, orig_pedals, midi_beats, midi_chords = _load_midi_elements(midi_path)
    beats = source_beats if (source_beats and len(source_beats) >= 2) else midi_beats
    chords = source_chords if source_chords else midi_chords

    orig_dicts = [
        {
            "idx": n.orig_idx,
            "onset": n.onset,
            "duration": n.duration,
            "pitch": n.pitch,
            "velocity": n.velocity,
        }
        for n in orig_items
    ]

    before_diff = evaluate_piano_difficulty(orig_dicts, hand_size=options.hand_size)
    arranged_notes, arranged_pedals, meta = arrange_for_difficulty(orig_dicts, orig_pedals, beats, chords, options)
    fing_full = compute_piano_fingering(arranged_notes, hand_size=options.hand_size)
    after_diff = evaluate_piano_difficulty(
        arranged_notes,
        hand_size=options.hand_size,
        precomputed_fingering=fing_full,
    )

    before_cover = _notes_to_cover_view(orig_dicts, orig_pedals)
    after_cover = _notes_to_cover_view(arranged_notes, arranged_pedals)

    # Compact per-note fingering preview payload: [onset, duration, pitch, velocity, hand, finger]
    fingered_preview = [
        [
            round(float(n["onset"]), 3),
            round(float(n["duration"]), 3),
            int(n["pitch"]),
            int(n["velocity"]),
            str(n["hand"]),
            int(n["finger"]),
        ]
        for n in fing_full["notes"]
    ]

    note_delta_pct = (
        round((len(arranged_notes) - len(orig_dicts)) / max(1, len(orig_dicts)) * 100.0, 1)
        if orig_dicts
        else 0.0
    )

    return {
        "options": asdict(options),
        "level_spec": next((s for s in DIFFICULTY_SPECS if s["id"] == meta["level"]), DIFFICULTY_SPECS[1]),
        "detected_key": meta["detected_key"],
        "target_key": meta["target_key"],
        "transpose_semitones": meta["transpose_semitones"],
        "beats": [round(float(b), 3) for b in beats],
        "chords": [[round(float(t), 3), name] for t, name in chords],
        "before": {
            "duration": before_diff["duration_sec"],
            "note_count": len(orig_dicts),
            "notes": before_cover,
            "difficulty": before_diff,
        },
        "after": {
            "duration": after_diff["duration_sec"],
            "note_count": len(arranged_notes),
            "notes": after_cover,
            "fingered_notes": fingered_preview,
            "difficulty": after_diff,
        },
        "delta": {
            "note_delta_pct": note_delta_pct,
            "difficulty_delta": round(after_diff["difficulty_score"] - before_diff["difficulty_score"], 1),
            "ergonomic_delta": after_diff["fingering"]["ergonomic_score"] - before_diff["fingering"]["ergonomic_score"],
            "max_span_before": max(before_diff["max_rh_span"], before_diff["max_lh_span"]),
            "max_span_after": max(after_diff["max_rh_span"], after_diff["max_lh_span"]),
            "awkward_crossings_delta": (
                after_diff["fingering"]["awkward_crossings"] - before_diff["fingering"]["awkward_crossings"]
            ),
        },
    }


def write_adaptive_arrangement(
    input_path: Path,
    output_midi_path: Path,
    options: ArrangeOptions,
    *,
    title: str = "Harmony Auralis",
    output_musicxml_path: Path | None = None,
    metadata_source_path: Path | None = None,
    source_beats: list[float] | None = None,
    source_chords: list[tuple[float, str]] | None = None,
) -> dict[str, Any]:
    """Arrange MIDI for the target difficulty, write `cover.mid` atomically,
    and optionally write a ready-to-render Viterbi-fingered `score.musicxml`."""
    from symusic import ControlChange, Note, Score, Track

    orig_items, orig_pedals, midi_beats, midi_chords = _load_midi_elements(input_path)
    beats = source_beats if (source_beats and len(source_beats) >= 2) else midi_beats
    chords = source_chords if source_chords else midi_chords

    orig_dicts = [
        {
            "idx": n.orig_idx,
            "onset": n.onset,
            "duration": n.duration,
            "pitch": n.pitch,
            "velocity": n.velocity,
        }
        for n in orig_items
    ]
    arranged_notes, arranged_pedals, meta = arrange_for_difficulty(orig_dicts, orig_pedals, beats, chords, options)
    fing_full = compute_piano_fingering(arranged_notes, hand_size=options.hand_size)
    after_diff = evaluate_piano_difficulty(
        arranged_notes,
        hand_size=options.hand_size,
        precomputed_fingering=fing_full,
    )

    orig_score = Score(str(input_path)).to("second")
    out_score = Score(ttype="second")
    piano_track = Track(name="Piano", program=0, ttype="second")
    for n in sorted(arranged_notes, key=lambda x: (float(x["onset"]), int(x["pitch"]))):
        piano_track.notes.append(
            Note(float(n["onset"]), max(0.025, float(n["duration"])), int(n["pitch"]), int(n["velocity"]), "second")
        )
    for p_start, p_end in sorted(arranged_pedals):
        if p_end > p_start + 0.02:
            piano_track.controls.append(ControlChange(p_start, 64, 127, "second"))
            piano_track.controls.append(ControlChange(p_end, 64, 0, "second"))
    out_score.tracks.append(piano_track)

    meta_ref = orig_score
    if metadata_source_path is not None and metadata_source_path.is_file():
        try:
            meta_ref = Score(str(metadata_source_path)).to("second")
        except Exception:
            meta_ref = orig_score
    _copy_score_metadata(out_score, meta_ref)

    output_midi_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_mid = output_midi_path.with_suffix(".mid.tmp")
    out_score.dump_midi(str(tmp_mid))
    os.replace(tmp_mid, output_midi_path)

    xml_summary: dict[str, Any] | None = None
    if output_musicxml_path is not None:
        xml_str, xml_summary = midi_to_fingered_musicxml(
            output_midi_path,
            title=title,
            hand_size=options.hand_size,
            include_fingering=options.include_fingering,
            fifths=int(meta["target_key"]["fifths"]),
            precomputed_fingering=fing_full,
        )
        output_musicxml_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_xml = output_musicxml_path.with_suffix(".musicxml.tmp")
        tmp_xml.write_text(xml_str, encoding="utf-8")
        os.replace(tmp_xml, output_musicxml_path)

    duration = max((float(n["onset"]) + float(n["duration"]) for n in arranged_notes), default=0.0)
    if arranged_pedals:
        duration = max(duration, max(p[1] for p in arranged_pedals))
    if not math.isfinite(duration):
        duration = 0.0

    return {
        "level": meta["level"],
        "detected_key": meta["detected_key"],
        "target_key": meta["target_key"],
        "transpose_semitones": meta["transpose_semitones"],
        "note_count": len(arranged_notes),
        "pedal_count": len(arranged_pedals),
        "duration": round(duration, 3),
        "difficulty": after_diff,
        "musicxml": xml_summary,
    }

