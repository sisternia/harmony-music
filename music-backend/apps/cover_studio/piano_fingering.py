"""Biomechanical Viterbi Auto-Fingering (1-5) & Grand-Staff MusicXML Engine.

Academic Core Contribution for Harmony Auralis:
  1. Smooth Dynamic-Programming Hand Separation (`split_notes_to_hands`) with
     moving hand centroids, ergonomic span constraints, and non-crossing invariants.
  2. Monophonic + Polyphonic Hidden Markov / Viterbi Dynamic Programming solver
     (`solve_hand_fingering`) grounded in piano biomechanics (Parncutt et al. 1997;
     Nakamura et al. 2014/2020) over real physical keyboard geometry (white-key
     lattice coordinates + black-key elevation) parameterized by Hand Size
     (`small`, `medium`, `large`).
  3. Direct MusicXML 3.1 `<notations><technical><fingering>` injection for
     existing `piano_perf2score` scores (`annotate_musicxml_with_fingering`) AND
     instant quantized Grand-Staff MusicXML export (`midi_to_fingered_musicxml`)
     for immediate Verovio WASM rendering and A4 PDF printing.
"""

from __future__ import annotations

import itertools
import math
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import numpy as np

MIN_PIANO_PITCH = 21  # A0
MAX_PIANO_PITCH = 108  # C8
VALID_HAND_SIZES = ("small", "medium", "large")

# Physical keyboard geometry within an octave (in white-key width units; 1 octave = 7.0 units ≈ 164.5 mm)
# Matches physical acoustic piano keytop centers: C=0.0, C#=0.6, D=1.0, D#=1.4, E=2.0, F=3.0, F#=3.6, G=4.0, G#=4.5, A=5.0, A#=5.4, B=6.0
_OCTAVE_KEY_X: tuple[float, ...] = (0.0, 0.6, 1.0, 1.4, 2.0, 3.0, 3.6, 4.0, 4.5, 5.0, 5.4, 6.0)
_BLACK_PITCH_CLASSES: frozenset[int] = frozenset({1, 3, 6, 8, 10})

# Anatomical finger-pair span limits for an average ("medium") pianist in white-key units.
# Tuple format for pair (f_lo, f_hi) with 1 <= f_lo < f_hi <= 5:
#   (min_comf, ideal, max_comf, min_prac, max_prac)
# Negative min_prac for thumb pairs (1, 2..5) encodes physical thumb-under crossing capability.
_BASE_PAIR_SPANS: dict[tuple[int, int], tuple[float, float, float, float, float]] = {
    (1, 2): (0.9, 1.9, 3.6, -2.6, 5.1),
    (1, 3): (1.8, 3.1, 5.0, -3.2, 6.5),
    (1, 4): (2.7, 4.4, 6.2, -3.4, 7.6),
    (1, 5): (3.7, 5.8, 7.3, -1.6, 8.6),
    (2, 3): (0.7, 1.15, 2.2, 0.35, 3.2),
    (2, 4): (1.5, 2.3, 3.6, 0.9, 4.6),
    (2, 5): (2.4, 3.7, 5.3, 1.6, 6.3),
    (3, 4): (0.65, 1.1, 2.0, 0.35, 2.8),
    (3, 5): (1.5, 2.35, 3.6, 0.95, 4.7),
    (4, 5): (0.65, 1.1, 2.2, 0.35, 3.1),
}

_HAND_SIZE_SCALE: dict[str, float] = {
    "small": 0.86,
    "medium": 1.00,
    "large": 1.14,
}

# Precomputed ordered finger combinations by hand & chord cardinality k in 1..5
_RH_COMBOS: dict[int, tuple[tuple[int, ...], ...]] = {
    k: tuple(itertools.combinations((1, 2, 3, 4, 5), k)) for k in range(1, 6)
}
_LH_COMBOS: dict[int, tuple[tuple[int, ...], ...]] = {
    k: tuple(tuple(reversed(c)) for c in itertools.combinations((1, 2, 3, 4, 5), k)) for k in range(1, 6)
}

# Pitch spelling tables indexed by circle-of-fifths key signature (-7..+7)
_SHARP_SPELLING: tuple[tuple[str, int], ...] = (
    ("C", 0), ("C", 1), ("D", 0), ("D", 1), ("E", 0), ("F", 0),
    ("F", 1), ("G", 0), ("G", 1), ("A", 0), ("A", 1), ("B", 0),
)
_FLAT_SPELLING: tuple[tuple[str, int], ...] = (
    ("C", 0), ("D", -1), ("D", 0), ("E", -1), ("E", 0), ("F", 0),
    ("G", -1), ("G", 0), ("A", -1), ("A", 0), ("B", -1), ("B", 0),
)


def normalize_hand_size(raw: str | None) -> str:
    val = str(raw or "medium").strip().lower()
    return val if val in VALID_HAND_SIZES else "medium"


def keyboard_x(pitch: int) -> float:
    """Physical horizontal coordinate on the piano keyboard in white-key width units."""
    p = int(pitch)
    return (p // 12) * 7.0 + _OCTAVE_KEY_X[p % 12]


def is_black_key(pitch: int) -> bool:
    return (int(pitch) % 12) in _BLACK_PITCH_CLASSES


def _pair_bounds(f_lo: int, f_hi: int, hand_size: str) -> tuple[float, float, float, float, float]:
    """Return scaled anatomical span limits `(min_comf, ideal, max_comf, min_prac, max_prac)`."""
    lo, hi = (f_lo, f_hi) if f_lo < f_hi else (f_hi, f_lo)
    min_c, ideal, max_c, min_p, max_p = _BASE_PAIR_SPANS[(lo, hi)]
    scale = _HAND_SIZE_SCALE.get(hand_size, 1.0)
    # Scaling primarily affects reach & maximum comfortable/practical stretch; keep small-interval compression gentle
    return (
        min_c * (0.95 + 0.05 * scale),
        ideal * (0.65 + 0.35 * scale),
        max_c * scale,
        min_p * (scale if min_p > 0 else (0.85 + 0.15 * scale)),
        max_p * scale,
    )


def split_notes_to_hands(
    notes: list[dict[str, Any]],
    *,
    split_pitch: int = 60,
    max_hand_span: int = 14,
    window_sec: float = 0.035,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Assign simultaneous onset slices smoothly into Left Hand (LH) and Right Hand (RH).

    Uses a moving-centroid minimum-cost partition at every onset slice, ensuring
    non-crossing `max(LH) <= min(RH)` while keeping legato phrases unified in the
    same hand even when melodies briefly dip below Middle C (60).
    """
    if not notes:
        return [], []

    indexed = sorted(
        (
            {
                "idx": int(n.get("idx", i)),
                "onset": float(n["onset"]),
                "duration": max(0.02, float(n.get("duration", 0.25))),
                "pitch": int(n["pitch"]),
                "velocity": int(n.get("velocity", 80)),
            }
            for i, n in enumerate(notes)
        ),
        key=lambda x: (x["onset"], x["pitch"]),
    )

    slices: list[list[dict[str, Any]]] = [[indexed[0]]]
    for item in indexed[1:]:
        if item["onset"] - slices[-1][0]["onset"] <= window_sec:
            slices[-1].append(item)
        else:
            slices.append([item])

    lh_notes: list[dict[str, Any]] = []
    rh_notes: list[dict[str, Any]] = []
    lh_centroid = float(split_pitch - 12)  # C3
    rh_centroid = float(split_pitch + 9)  # A4
    last_lh_t = -10.0
    last_rh_t = -10.0

    for sl in slices:
        sl.sort(key=lambda x: x["pitch"])
        m = len(sl)
        t_cur = sl[0]["onset"]
        rec_l = math.exp(-max(0.0, t_cur - last_lh_t) / 1.8)
        rec_r = math.exp(-max(0.0, t_cur - last_rh_t) / 1.8)

        best_k = 0
        best_cost = float("inf")
        for k in range(m + 1):
            left = sl[:k]
            right = sl[k:]
            cost = 0.0

            if left:
                l_span = left[-1]["pitch"] - left[0]["pitch"]
                if l_span > max_hand_span:
                    cost += 20.0 + (l_span - max_hand_span) * 5.0
                if len(left) > 5:
                    cost += (len(left) - 5) * 28.0
                l_mean = sum(x["pitch"] for x in left) / len(left)
                cost += abs(l_mean - lh_centroid) * (0.28 + 0.45 * rec_l)
                # Register gravity: penalize LH climbing high above split_pitch
                for x in left:
                    if x["pitch"] > split_pitch + 4:
                        cost += (x["pitch"] - (split_pitch + 4)) * 1.15
                    elif x["pitch"] > split_pitch:
                        cost += (x["pitch"] - split_pitch) * 0.35

            if right:
                r_span = right[-1]["pitch"] - right[0]["pitch"]
                if r_span > max_hand_span:
                    cost += 20.0 + (r_span - max_hand_span) * 5.0
                if len(right) > 5:
                    cost += (len(right) - 5) * 28.0
                r_mean = sum(x["pitch"] for x in right) / len(right)
                cost += abs(r_mean - rh_centroid) * (0.28 + 0.45 * rec_r)
                # Register gravity: penalize RH dropping far below split_pitch
                for x in right:
                    if x["pitch"] < split_pitch - 4:
                        cost += ((split_pitch - 4) - x["pitch"]) * 1.15
                    elif x["pitch"] < split_pitch:
                        cost += (split_pitch - x["pitch"]) * 0.35

            # Prefer natural two-hand separation when total span exceeds one comfortable hand
            if m >= 2 and (k == 0 or k == m):
                full_span = sl[-1]["pitch"] - sl[0]["pitch"]
                if full_span > max_hand_span - 2:
                    cost += 6.0

            if cost < best_cost:
                best_cost = cost
                best_k = k

        left_chosen = sl[:best_k]
        right_chosen = sl[best_k:]
        if left_chosen:
            l_mean = sum(x["pitch"] for x in left_chosen) / len(left_chosen)
            lh_centroid = 0.65 * lh_centroid + 0.35 * l_mean
            last_lh_t = t_cur
            for x in left_chosen:
                lh_notes.append({**x, "hand": "L"})
        if right_chosen:
            r_mean = sum(x["pitch"] for x in right_chosen) / len(right_chosen)
            rh_centroid = 0.65 * rh_centroid + 0.35 * r_mean
            last_rh_t = t_cur
            for x in right_chosen:
                rh_notes.append({**x, "hand": "R"})

    return lh_notes, rh_notes


def _span_strain_cost(dx: float, f_lo: int, f_hi: int, hand_size: str, *, chord: bool) -> float:
    """Biomechanical stretch/compression cost for positive keyboard distance `dx` between `f_lo < f_hi`."""
    min_c, ideal, max_c, min_p, max_p = _pair_bounds(f_lo, f_hi, hand_size)
    if dx < min_p:
        return 18.0 + (min_p - dx) * 6.0
    if dx > max_p:
        return (26.0 if chord else 14.0) + (dx - max_p) * (7.5 if chord else 4.0)
    if dx < min_c:
        return ((min_c - dx) ** 2) * (1.8 if chord else 0.9)
    if dx > max_c:
        return ((dx - max_c) ** 2) * (2.6 if chord else 1.5)
    # Mild preference for natural hand-arch spacing inside the comfortable zone
    return abs(dx - ideal) * (0.14 if chord else 0.08)


def _emission_cost(
    pitches: tuple[int, ...],
    fingers: tuple[int, ...],
    velocities: tuple[int, ...],
    *,
    hand: str,
    hand_size: str,
) -> float:
    """Intra-slice biomechanical cost for playing `pitches` (sorted ascending) with `fingers`."""
    k = len(pitches)
    cost = 0.0
    blacks = [is_black_key(p) for p in pitches]
    has_white = any(not b for b in blacks)

    # 1. Black-key & weak-finger ergonomic posture cost
    for i in range(k):
        f = fingers[i]
        blk = blacks[i]
        if blk:
            if f == 1:
                # Parncutt rule: thumb on black key is uncomfortable, especially combined with white keys in a chord
                cost += 2.3 if (k >= 2 and has_white) else 1.45
            elif f == 5:
                cost += 1.2 if (k >= 2 and has_white) else 0.75
        # Slight preference for strong fingers (1, 2, 3) on loud accents; central fingers on single notes
        if velocities[i] >= 98 and f in (4, 5):
            cost += 0.22
        if k == 1 and f in (4, 5):
            cost += 0.14 if f == 4 else 0.24

    # 2. Chord pairwise biomechanical span constraints
    if k >= 2:
        xs = [keyboard_x(p) for p in pitches]
        for i in range(k - 1):
            dx = xs[i + 1] - xs[i]
            fa, fb = fingers[i], fingers[i + 1]
            # For RH, fa < fb; for LH, fa > fb (symmetric mirror)
            f_lo, f_hi = (fa, fb) if hand == "R" else (fb, fa)
            cost += _span_strain_cost(dx, f_lo, f_hi, hand_size, chord=True)
        # Also verify outer span of the entire chord (lowest to highest finger)
        outer_dx = xs[-1] - xs[0]
        f_lo_o, f_hi_o = (fingers[0], fingers[-1]) if hand == "R" else (fingers[-1], fingers[0])
        cost += _span_strain_cost(outer_dx, f_lo_o, f_hi_o, hand_size, chord=True) * 0.75

    return cost


def _single_transition_cost(
    p_prev: int,
    f_prev: int,
    p_curr: int,
    f_curr: int,
    *,
    dt: float,
    gap: float,
    hand: str,
    hand_size: str,
) -> tuple[float, bool, bool]:
    """Compute transition cost from `(p_prev, f_prev)` to `(p_curr, f_curr)`.

    Returns `(cost, is_hand_shift, is_awkward_crossing)`.
    """
    # Sign convention: positive `signed_dx` means moving toward higher finger number
    # (upward pitch for RH 1->5; downward pitch for LH 1->5).
    raw_dx = keyboard_x(p_curr) - keyboard_x(p_prev)
    signed_dx = raw_dx if hand == "R" else -raw_dx
    abs_dx = abs(raw_dx)

    # Relax biomechanical stretch penalties when a real rest/breath lets the hand lift cleanly
    breath_scale = 1.0 if gap <= 0.30 else max(0.18, math.exp(-(gap - 0.30) / 0.55))
    tempo_urgency = min(2.2, max(0.75, 0.26 / max(0.08, dt)))

    # Case A: Repeated pitch
    if p_curr == p_prev:
        if f_curr == f_prev:
            # Fast repeated notes slightly encourage alternating fingers (3-2-1), slow repeats fine on same finger
            return (0.45 * tempo_urgency if dt < 0.20 else 0.08), False, False
        return (0.35 if dt >= 0.22 else 0.15), False, False

    # Case B: Same finger forced to jump to a different pitch
    if f_curr == f_prev:
        is_shift = abs_dx >= 1.5
        base = (3.2 + abs_dx * 1.15) * breath_scale * tempo_urgency
        return base, is_shift, False

    df = f_curr - f_prev  # >0: moving toward pinky (1->5); <0: moving toward thumb (5->1)
    prev_black = is_black_key(p_prev)
    curr_black = is_black_key(p_curr)

    # Case C: Natural monotonic progression (finger order agrees with pitch direction)
    if (df > 0 and signed_dx > 0) or (df < 0 and signed_dx < 0):
        f_lo, f_hi = (f_prev, f_curr) if f_prev < f_curr else (f_curr, f_prev)
        strain = _span_strain_cost(abs_dx, f_lo, f_hi, hand_size, chord=False)
        _, _, max_c, _, max_p = _pair_bounds(f_lo, f_hi, hand_size)
        is_shift = abs_dx > max_c + 1.0
        # Slight penalty for weak-finger 4<->5 rapid alternation
        weak_alt = 0.35 if ({f_prev, f_curr} == {4, 5} and dt < 0.25) else 0.0
        # Black-key hand-height transition smoothing
        blk_step = 0.0
        if (f_curr == 1 and curr_black) or (f_prev == 1 and prev_black):
            blk_step = 0.85
        return (strain * breath_scale + weak_alt + blk_step) * (1.0 if abs_dx <= max_p else tempo_urgency), is_shift, False

    # Case D: Finger crossing (finger order opposite to pitch direction)
    # 1. Standard thumb-under (e.g. RH ascending: 2/3/4 -> 1) or finger-over (RH descending: 1 -> 2/3/4)
    if (f_curr == 1 and f_prev in (2, 3, 4) and signed_dx > 0) or (f_prev == 1 and f_curr in (2, 3, 4) and signed_dx < 0):
        # Natural pivot distance for thumb crossing is 0.5..2.5 white-key units
        if abs_dx <= 3.0:
            cross_base = {2: 1.45, 3: 1.20, 4: 1.55}[f_prev if f_curr == 1 else f_curr]
            dist_pen = max(0.0, abs_dx - 1.6) * 0.9
            # Classic Parncutt rule: avoid thumb-on-black crossing or white-to-black thumb pass
            black_pen = 0.0
            if (f_curr == 1 and curr_black) or (f_prev == 1 and prev_black):
                black_pen += 4.2
            elif (prev_black != curr_black) and abs_dx <= 1.2:
                # White-to-black finger-over (e.g. thumb on white -> 3 on black) is actually comfortable!
                black_pen += 0.15
            return (cross_base + dist_pen + black_pen) * breath_scale, True, (black_pen >= 4.0)
        # Large leap after thumb: true hand reposition
        return (2.8 + abs_dx * 0.85) * breath_scale * tempo_urgency, True, False

    # 2. Pinky-thumb crossing (5->1 ascending or 1->5 descending) — legitimate only as a hand shift/reposition
    if (f_curr == 1 and f_prev == 5 and signed_dx > 0) or (f_prev == 1 and f_curr == 5 and signed_dx < 0):
        if gap > 0.25 or abs_dx >= 3.5:
            return (2.6 + abs_dx * 0.65) * breath_scale, True, False
        return (6.8 + abs_dx * 1.1) * breath_scale * tempo_urgency, True, True

    # 3. Non-thumb reverse crossing (e.g. 3 over 4 on a black key occasionally, otherwise anatomically awkward)
    if {f_prev, f_curr} == {3, 4} and abs_dx <= 1.5 and (curr_black and not prev_black):
        return 3.4 * breath_scale, False, False

    # General reverse crossing without a rest is anatomically awkward -> penalize heavily
    if gap > 0.30:
        return (2.4 + abs_dx * 0.55) * breath_scale, True, False
    return (10.5 + abs_dx * 1.4) * breath_scale * tempo_urgency, True, True


def _slice_transition_cost(
    prev_pitches: tuple[int, ...],
    prev_fingers: tuple[int, ...],
    curr_pitches: tuple[int, ...],
    curr_fingers: tuple[int, ...],
    *,
    dt: float,
    gap: float,
    hand: str,
    hand_size: str,
) -> tuple[float, bool, bool]:
    """Transition cost between two monophonic or polyphonic slices of the same hand."""
    if len(prev_pitches) == 1 and len(curr_pitches) == 1:
        return _single_transition_cost(
            prev_pitches[0], prev_fingers[0], curr_pitches[0], curr_fingers[0],
            dt=dt, gap=gap, hand=hand, hand_size=hand_size,
        )

    # Anchor voice-leading on outer boundaries (lowest-to-lowest & highest-to-highest)
    # — captures hand-frame motion faithfully for both single-to-chord and chord-to-chord transitions.
    c_lo, s_lo, a_lo = _single_transition_cost(
        prev_pitches[0], prev_fingers[0], curr_pitches[0], curr_fingers[0],
        dt=dt, gap=gap, hand=hand, hand_size=hand_size,
    )
    c_hi, s_hi, a_hi = _single_transition_cost(
        prev_pitches[-1], prev_fingers[-1], curr_pitches[-1], curr_fingers[-1],
        dt=dt, gap=gap, hand=hand, hand_size=hand_size,
    )
    # Relax legato-crossing penalty slightly on thick chords (pianists briefly lift between block chords)
    chord_relax = 0.78 if (len(prev_pitches) >= 2 and len(curr_pitches) >= 2) else 0.90
    total = 0.5 * (c_lo + c_hi) * chord_relax
    return total, (s_lo or s_hi), (a_lo and a_hi)


def solve_hand_fingering(
    hand_notes: list[dict[str, Any]],
    *,
    hand: str,
    hand_size: str = "medium",
    slice_window_sec: float = 0.035,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Run exact Viterbi Dynamic Programming to find globally minimum-cost piano fingerings (1-5).

    Returns `(fingered_notes, metrics)` where each note carries `"finger": 1..5` and `"hand": "R"|"L"`.
    """
    h_size = normalize_hand_size(hand_size)
    if not hand_notes:
        return [], {
            "hand": hand,
            "note_count": 0,
            "slice_count": 0,
            "total_cost": 0.0,
            "avg_cost_per_slice": 0.0,
            "ergonomic_score": 100,
            "hand_shifts": 0,
            "awkward_crossings": 0,
            "thumb_on_black": 0,
            "max_span_semitones": 0,
            "finger_counts": {"1": 0, "2": 0, "3": 0, "4": 0, "5": 0},
        }

    ordered = sorted(hand_notes, key=lambda x: (float(x["onset"]), int(x["pitch"])))

    # Group simultaneous attacks in this hand into chords/slices
    raw_slices: list[list[dict[str, Any]]] = [[ordered[0]]]
    for n in ordered[1:]:
        if float(n["onset"]) - float(raw_slices[-1][0]["onset"]) <= slice_window_sec:
            raw_slices[-1].append(n)
        else:
            raw_slices.append([n])

    combos_map = _RH_COMBOS if hand == "R" else _LH_COMBOS

    # Prepare normalized pitch tuples & candidate states for every slice
    slice_meta: list[dict[str, Any]] = []
    for sl in raw_slices:
        # Deduplicate unison pitches inside same onset slice while keeping back-links
        by_pitch: dict[int, list[dict[str, Any]]] = {}
        for item in sl:
            by_pitch.setdefault(int(item["pitch"]), []).append(item)
        unique_pitches = sorted(by_pitch.keys())
        # Cap simultaneous playable fingers in one hand at 5 (selecting outer + evenly spaced inner pitches)
        if len(unique_pitches) > 5:
            pick_idxs = sorted({0, len(unique_pitches) - 1, 1, len(unique_pitches) // 2, len(unique_pitches) - 2})[:5]
            active_pitches = tuple(unique_pitches[i] for i in pick_idxs)
        else:
            active_pitches = tuple(unique_pitches)
        vels = tuple(max(int(x.get("velocity", 80)) for x in by_pitch[p]) for p in active_pitches)
        onset = float(sl[0]["onset"])
        end_t = max(float(x["onset"]) + max(0.02, float(x.get("duration", 0.25))) for x in sl)
        states = combos_map[len(active_pitches)]
        emits = tuple(
            _emission_cost(active_pitches, st, vels, hand=hand, hand_size=h_size)
            for st in states
        )
        slice_meta.append(
            {
                "notes": sl,
                "by_pitch": by_pitch,
                "pitches": active_pitches,
                "onset": onset,
                "end": end_t,
                "states": states,
                "emits": emits,
            }
        )

    n_slices = len(slice_meta)
    dp: list[list[float]] = [list(slice_meta[0]["emits"])]
    backptr: list[list[int]] = [[-1] * len(slice_meta[0]["states"])]

    # Exact Viterbi forward pass: V_t(s) = E(s) + min_{s'} [ V_{t-1}(s') + T(s' -> s) ]
    for t in range(1, n_slices):
        prev = slice_meta[t - 1]
        curr = slice_meta[t]
        dt = max(0.02, curr["onset"] - prev["onset"])
        gap = max(0.0, curr["onset"] - prev["end"])

        prev_dp = dp[t - 1]
        prev_states = prev["states"]
        curr_states = curr["states"]
        curr_emits = curr["emits"]

        cur_dp = [0.0] * len(curr_states)
        cur_bp = [0] * len(curr_states)

        for j, st_curr in enumerate(curr_states):
            best_val = float("inf")
            best_i = 0
            for i, st_prev in enumerate(prev_states):
                t_cost, _, _ = _slice_transition_cost(
                    prev["pitches"], st_prev, curr["pitches"], st_curr,
                    dt=dt, gap=gap, hand=hand, hand_size=h_size,
                )
                val = prev_dp[i] + t_cost
                if val < best_val:
                    best_val = val
                    best_i = i
            cur_dp[j] = best_val + curr_emits[j]
            cur_bp[j] = best_i

        dp.append(cur_dp)
        backptr.append(cur_bp)

    # Exact backtracking from globally optimal terminal state
    best_last = int(min(range(len(dp[-1])), key=lambda j: dp[-1][j]))
    chosen_idxs = [0] * n_slices
    chosen_idxs[-1] = best_last
    for t in range(n_slices - 1, 0, -1):
        chosen_idxs[t - 1] = backptr[t][chosen_idxs[t]]

    # Collect per-note fingerings and biomechanical telemetry
    finger_counts = {str(f): 0 for f in range(1, 6)}
    hand_shifts = 0
    awkward_crossings = 0
    thumb_on_black = 0
    max_span = 0
    robust_cost_sum = 0.0
    out_notes: list[dict[str, Any]] = []

    for t, meta in enumerate(slice_meta):
        st = meta["states"][chosen_idxs[t]]
        pitches = meta["pitches"]
        if len(pitches) >= 2:
            max_span = max(max_span, pitches[-1] - pitches[0])
        pitch_to_finger = dict(zip(pitches, st))
        slice_cost = float(meta["emits"][chosen_idxs[t]])

        if t > 0:
            prev_m = slice_meta[t - 1]
            prev_st = prev_m["states"][chosen_idxs[t - 1]]
            dt = max(0.02, meta["onset"] - prev_m["onset"])
            gap = max(0.0, meta["onset"] - prev_m["end"])
            t_cost, shifted, awkward = _slice_transition_cost(
                prev_m["pitches"], prev_st, pitches, st,
                dt=dt, gap=gap, hand=hand, hand_size=h_size,
            )
            slice_cost += t_cost
            if shifted:
                hand_shifts += 1
            if awkward:
                awkward_crossings += 1
        # Cap isolated outlier chord bursts (e.g., AI rolled arpeggios > 20 semitones) so one extreme bar
        # doesn't saturate the entire piece's ergonomic score while still penalizing unplayable spans strongly.
        robust_cost_sum += min(20.0, slice_cost)

        for orig_n in meta["notes"]:
            p = int(orig_n["pitch"])
            if p in pitch_to_finger:
                f_assigned = pitch_to_finger[p]
            else:
                nearest_p = min(pitches, key=lambda ap: abs(ap - p))
                f_assigned = pitch_to_finger[nearest_p]
            finger_counts[str(f_assigned)] += 1
            if f_assigned == 1 and is_black_key(p):
                thumb_on_black += 1
            out_notes.append({**orig_n, "hand": hand, "finger": int(f_assigned)})

    total_cost = float(dp[-1][best_last])
    avg_cost = total_cost / max(1, n_slices)
    robust_avg = robust_cost_sum / max(1, n_slices)
    # Smooth exponential ergonomic score (0-100): 96+ for textbook scales, 75-90 Beginner,
    # 55-75 Intermediate, 30-55 Virtuoso, <30 for biomechanically strained raw AI scores.
    ergonomic_score = int(round(max(15.0, min(100.0, 100.0 * math.exp(-0.16 * robust_avg)))))

    metrics = {
        "hand": hand,
        "note_count": len(out_notes),
        "slice_count": n_slices,
        "total_cost": round(total_cost, 3),
        "avg_cost_per_slice": round(avg_cost, 3),
        "ergonomic_score": ergonomic_score,
        "hand_shifts": hand_shifts,
        "awkward_crossings": awkward_crossings,
        "thumb_on_black": thumb_on_black,
        "max_span_semitones": max_span,
        "finger_counts": finger_counts,
    }
    return out_notes, metrics


def compute_piano_fingering(
    notes: list[dict[str, Any]],
    *,
    hand_size: str = "medium",
    split_pitch: int = 60,
    max_hand_span: int = 14,
) -> dict[str, Any]:
    """Run full two-hand separation + Viterbi Auto-Fingering on a list of MIDI notes."""
    h_size = normalize_hand_size(hand_size)
    # Respect pre-assigned hand labels ("L"/"R") when present; otherwise run smooth DP hand separation
    if notes and all(n.get("hand") in ("L", "R") for n in notes):
        lh_in = [dict(n) for n in notes if n["hand"] == "L"]
        rh_in = [dict(n) for n in notes if n["hand"] == "R"]
    else:
        lh_in, rh_in = split_notes_to_hands(notes, split_pitch=split_pitch, max_hand_span=max_hand_span)

    lh_out, lh_metrics = solve_hand_fingering(lh_in, hand="L", hand_size=h_size)
    rh_out, rh_metrics = solve_hand_fingering(rh_in, hand="R", hand_size=h_size)

    combined = sorted(lh_out + rh_out, key=lambda x: (float(x["onset"]), int(x["pitch"])))
    total_slices = lh_metrics["slice_count"] + rh_metrics["slice_count"]
    weighted_ergo = (
        int(
            round(
                (
                    lh_metrics["ergonomic_score"] * max(1, lh_metrics["slice_count"])
                    + rh_metrics["ergonomic_score"] * max(1, rh_metrics["slice_count"])
                )
                / max(1, max(1, lh_metrics["slice_count"]) + max(1, rh_metrics["slice_count"]))
            )
        )
        if total_slices > 0
        else 100
    )

    return {
        "algorithm": "viterbi-biomechanical-hmm-v1",
        "hand_size": h_size,
        "note_count": len(combined),
        "ergonomic_score": weighted_ergo,
        "total_cost": round(lh_metrics["total_cost"] + rh_metrics["total_cost"], 3),
        "avg_cost_per_slice": round(
            (lh_metrics["total_cost"] + rh_metrics["total_cost"]) / max(1, total_slices), 3
        ),
        "hand_shifts": lh_metrics["hand_shifts"] + rh_metrics["hand_shifts"],
        "awkward_crossings": lh_metrics["awkward_crossings"] + rh_metrics["awkward_crossings"],
        "thumb_on_black": lh_metrics["thumb_on_black"] + rh_metrics["thumb_on_black"],
        "max_rh_span": rh_metrics["max_span_semitones"],
        "max_lh_span": lh_metrics["max_span_semitones"],
        "left_hand": lh_metrics,
        "right_hand": rh_metrics,
        "notes": combined,
    }


# ================================================================== MusicXML Integration (Verovio WASM)
_STEP_TO_SEMITONE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _find_child(elem: ET.Element, name: str) -> ET.Element | None:
    for child in elem:
        if _strip_ns(child.tag) == name:
            return child
    return None


def _note_elem_midi_pitch(note_el: ET.Element) -> int | None:
    pitch_el = _find_child(note_el, "pitch")
    if pitch_el is None:
        return None
    step_el = _find_child(pitch_el, "step")
    oct_el = _find_child(pitch_el, "octave")
    if step_el is None or oct_el is None or not step_el.text or not oct_el.text:
        return None
    step = step_el.text.strip().upper()
    if step not in _STEP_TO_SEMITONE:
        return None
    alt_el = _find_child(pitch_el, "alter")
    alter = int(round(float(alt_el.text.strip()))) if (alt_el is not None and alt_el.text) else 0
    octave = int(oct_el.text.strip())
    return (octave + 1) * 12 + _STEP_TO_SEMITONE[step] + alter


def _remove_existing_fingering(note_el: ET.Element) -> None:
    for not_el in list(note_el):
        if _strip_ns(not_el.tag) != "notations":
            continue
        for tech_el in list(not_el):
            if _strip_ns(tech_el.tag) != "technical":
                continue
            for fing_el in list(tech_el):
                if _strip_ns(fing_el.tag) == "fingering":
                    tech_el.remove(fing_el)
            if len(tech_el) == 0:
                not_el.remove(tech_el)
        if len(not_el) == 0:
            note_el.remove(not_el)


def _attach_fingering(note_el: ET.Element, finger: int, hand: str) -> None:
    not_el = _find_child(note_el, "notations")
    if not_el is None:
        # Strict MusicXML 3.1 DTD child order: <notations> MUST precede <lyric> and <play>
        not_el = ET.Element("notations")
        insert_at = len(note_el)
        for idx, ch in enumerate(note_el):
            if _strip_ns(ch.tag) in ("lyric", "play"):
                insert_at = idx
                break
        note_el.insert(insert_at, not_el)
    tech_el = _find_child(not_el, "technical")
    if tech_el is None:
        tech_el = ET.SubElement(not_el, "technical")
    fing_el = ET.SubElement(tech_el, "fingering")
    fing_el.set("placement", "above" if hand == "R" else "below")
    fing_el.text = str(int(finger))


def annotate_musicxml_with_fingering(
    xml_text: str,
    *,
    hand_size: str = "medium",
    include_fingering: bool = True,
) -> tuple[str, dict[str, Any]]:
    """Parse any Grand-Staff MusicXML score, run Viterbi Auto-Fingering per staff,
    and inject standard `<notations><technical><fingering>1..5</fingering>` marks.

    Idempotent: existing `<fingering>` tags are cleanly cleared first so toggling
    `include_fingering` or switching `hand_size` never duplicates markings.
    """
    h_size = normalize_hand_size(hand_size)
    # Preserve XML declaration & DOCTYPE header when present
    doctype_prefix = ""
    root_start = xml_text.find("<score-partwise")
    if root_start > 0:
        doctype_prefix = xml_text[:root_start]
    root = ET.fromstring(xml_text)

    elem_by_id: dict[int, ET.Element] = {}
    lh_records: list[dict[str, Any]] = []
    rh_records: list[dict[str, Any]] = []
    note_uid = 0

    for part in root:
        if _strip_ns(part.tag) != "part":
            continue
        divisions = 4
        beats_num = 4
        beat_type = 4
        tempo_bpm = 120.0
        measure_start_sec = 0.0

        for measure in part:
            if _strip_ns(measure.tag) != "measure":
                continue
            cursor_div = 0
            last_onset_div = 0
            max_end_div = 0

            for child in measure:
                tag = _strip_ns(child.tag)
                if tag == "attributes":
                    div_el = _find_child(child, "divisions")
                    if div_el is not None and div_el.text:
                        try:
                            divisions = max(1, int(round(float(div_el.text.strip()))))
                        except ValueError:
                            pass
                    time_el = _find_child(child, "time")
                    if time_el is not None:
                        b_el = _find_child(time_el, "beats")
                        bt_el = _find_child(time_el, "beat-type")
                        if b_el is not None and bt_el is not None and b_el.text and bt_el.text:
                            try:
                                beats_num = max(1, int(round(float(b_el.text.strip()))))
                                beat_type = max(1, int(round(float(bt_el.text.strip()))))
                            except ValueError:
                                pass
                elif tag == "direction":
                    sound_el = _find_child(child, "sound")
                    if sound_el is not None and sound_el.attrib.get("tempo"):
                        try:
                            tempo_bpm = max(30.0, min(260.0, float(sound_el.attrib["tempo"])))
                        except ValueError:
                            pass
                elif tag == "sound" and child.attrib.get("tempo"):
                    try:
                        tempo_bpm = max(30.0, min(260.0, float(child.attrib["tempo"])))
                    except ValueError:
                        pass
                elif tag == "backup":
                    dur_el = _find_child(child, "duration")
                    if dur_el is not None and dur_el.text:
                        cursor_div = max(0, cursor_div - int(round(float(dur_el.text.strip()))))
                elif tag == "forward":
                    dur_el = _find_child(child, "duration")
                    if dur_el is not None and dur_el.text:
                        cursor_div += int(round(float(dur_el.text.strip())))
                        max_end_div = max(max_end_div, cursor_div)
                elif tag == "note":
                    _remove_existing_fingering(child)
                    is_chord = _find_child(child, "chord") is not None
                    is_rest = _find_child(child, "rest") is not None
                    is_grace = _find_child(child, "grace") is not None
                    dur_el = _find_child(child, "duration")
                    dur_div = int(round(float(dur_el.text.strip()))) if (dur_el is not None and dur_el.text) else 0

                    onset_div = last_onset_div if is_chord else cursor_div
                    if not is_chord and not is_grace:
                        last_onset_div = cursor_div
                        cursor_div += dur_div
                        max_end_div = max(max_end_div, cursor_div)

                    if is_rest or is_grace:
                        continue
                    # Skip tied continuations (`<tie type="stop"/>`) — pianists only finger note attacks
                    is_tie_stop = any(
                        _strip_ns(c.tag) == "tie" and c.attrib.get("type") == "stop"
                        for c in child
                    )
                    if is_tie_stop:
                        continue

                    midi_pitch = _note_elem_midi_pitch(child)
                    if midi_pitch is None:
                        continue

                    staff_el = _find_child(child, "staff")
                    staff_num = int(staff_el.text.strip()) if (staff_el is not None and staff_el.text) else (1 if midi_pitch >= 60 else 2)
                    hand = "L" if staff_num == 2 else "R"

                    sec_per_div = (60.0 / tempo_bpm) / max(1, divisions)
                    onset_sec = measure_start_sec + onset_div * sec_per_div
                    dur_sec = max(0.05, dur_div * sec_per_div)

                    note_uid += 1
                    elem_by_id[note_uid] = child
                    rec = {
                        "idx": note_uid,
                        "onset": round(onset_sec, 4),
                        "duration": round(dur_sec, 4),
                        "pitch": midi_pitch,
                        "velocity": 80,
                        "hand": hand,
                    }
                    if hand == "L":
                        lh_records.append(rec)
                    else:
                        rh_records.append(rec)

            sec_per_div = (60.0 / tempo_bpm) / max(1, divisions)
            nominal_div = int(round(divisions * beats_num * (4.0 / max(1, beat_type))))
            measure_start_sec += max(nominal_div, max_end_div) * sec_per_div

    report = compute_piano_fingering(lh_records + rh_records, hand_size=h_size)
    if include_fingering:
        for fn in report["notes"]:
            el = elem_by_id.get(int(fn["idx"]))
            if el is not None:
                _attach_fingering(el, int(fn["finger"]), str(fn["hand"]))

    xml_body = ET.tostring(root, encoding="unicode")
    out_xml = (doctype_prefix if doctype_prefix else '<?xml version="1.0" encoding="UTF-8"?>\n') + xml_body
    # Omit bulky per-note list in XML report summary
    summary = {k: v for k, v in report.items() if k != "notes"}
    return out_xml, summary


def _duration_to_xml_type(dur_slots: int) -> tuple[str, bool]:
    """Map quantized 16th-note slots (1..16 in divisions=4) to `(MusicXML type, dotted)`."""
    table = {
        16: ("whole", False),
        12: ("half", True),
        8: ("half", False),
        6: ("quarter", True),
        4: ("quarter", False),
        3: ("eighth", True),
        2: ("eighth", False),
        1: ("16th", False),
    }
    if dur_slots in table:
        return table[dur_slots]
    # Pick closest valid rhythmic notation duration <= dur_slots
    for k in (16, 12, 8, 6, 4, 3, 2, 1):
        if dur_slots >= k:
            return table[k]
    return ("16th", False)


def _split_rest_slots(total_slots: int) -> list[int]:
    out: list[int] = []
    rem = int(total_slots)
    while rem > 0:
        for k in (16, 8, 4, 2, 1):
            if rem >= k:
                out.append(k)
                rem -= k
                break
    return out


def midi_to_fingered_musicxml(
    midi_path: Path,
    *,
    title: str = "Harmony Auralis Piano Score",
    hand_size: str = "medium",
    include_fingering: bool = True,
    fifths: int = 0,
    split_pitch: int = 60,
    max_hand_span: int = 14,
    precomputed_fingering: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Convert any piano MIDI directly into a clean Grand-Staff MusicXML 3.1 score
    annotated with Viterbi Auto-Fingering (1-5) — ready for Verovio WASM in <0.3s."""
    from symusic import Score

    score = Score(str(midi_path)).to("second")
    tempos = sorted(((max(0.0, float(t.time)), float(t.qpm)) for t in score.tempos), key=lambda x: x[0])
    bpm = float(np.clip(tempos[0][1] if tempos else 120.0, 40.0, 220.0))
    beats_per_measure = 4
    beat_type = 4
    if score.time_signatures:
        ts = score.time_signatures[0]
        if 2 <= int(ts.numerator) <= 12 and int(ts.denominator) in (2, 4, 8):
            beats_per_measure = int(ts.numerator)
            beat_type = int(ts.denominator)

    # Reuse exact precomputed Viterbi fingerings & LH/RH hand split when supplied (e.g. from Adaptive Arranger)
    if precomputed_fingering is not None and "notes" in precomputed_fingering:
        fing_report = precomputed_fingering
    else:
        raw_notes: list[dict[str, Any]] = []
        idx_counter = 0
        for track in score.tracks:
            if track.is_drum:
                continue
            for n in track.notes:
                idx_counter += 1
                raw_notes.append(
                    {
                        "idx": idx_counter,
                        "onset": max(0.0, float(n.time)),
                        "duration": max(0.04, float(n.duration)),
                        "pitch": int(np.clip(int(n.pitch), MIN_PIANO_PITCH, MAX_PIANO_PITCH)),
                        "velocity": int(np.clip(int(n.velocity), 1, 127)),
                    }
                )
        fing_report = compute_piano_fingering(
            raw_notes,
            hand_size=hand_size,
            split_pitch=split_pitch,
            max_hand_span=max_hand_span,
        )
    fingered_notes: list[dict[str, Any]] = fing_report["notes"]

    # Quantize onto 16th-note slots (divisions=4 per quarter note)
    divisions = 4
    quarter_sec = 60.0 / bpm
    slot_sec = quarter_sec / divisions
    measure_slots = int(round(beats_per_measure * (4.0 / beat_type) * divisions))
    measure_slots = max(4, measure_slots)

    # Group quantized note events by (measure_idx, hand, slot_in_measure)
    by_measure_hand: dict[tuple[int, str], dict[int, list[dict[str, Any]]]] = {}
    max_measure = 0
    for n in fingered_notes:
        abs_slot = max(0, int(round(float(n["onset"]) / slot_sec)))
        m_idx = abs_slot // measure_slots
        local_slot = abs_slot % measure_slots
        dur_slots = max(1, min(measure_slots - local_slot, int(round(float(n["duration"]) / slot_sec))))
        max_measure = max(max_measure, m_idx)
        hand = str(n["hand"])
        slot_map = by_measure_hand.setdefault((m_idx, hand), {})
        slot_map.setdefault(local_slot, []).append({**n, "dur_slots": dur_slots})

    spelling = _FLAT_SPELLING if fifths < 0 else _SHARP_SPELLING
    # Map diatonic letter -> default alteration from key signature (`fifths`)
    sharp_order = ("F", "C", "G", "D", "A", "E", "B")
    flat_order = ("B", "E", "A", "D", "G", "C", "F")
    key_step_alter: dict[str, int] = {s: 0 for s in sharp_order}
    if fifths > 0:
        for s in sharp_order[: min(7, fifths)]:
            key_step_alter[s] = 1
    elif fifths < 0:
        for s in flat_order[: min(7, -fifths)]:
            key_step_alter[s] = -1
    alter_to_acc = {-1: "flat", 0: "natural", 1: "sharp"}

    root = ET.Element("score-partwise", {"version": "3.1"})
    work = ET.SubElement(root, "work")
    ET.SubElement(work, "work-title").text = title
    ident = ET.SubElement(root, "identification")
    enc = ET.SubElement(ident, "encoding")
    ET.SubElement(enc, "software").text = "Harmony Auralis Viterbi Auto-Fingering Engine"
    part_list = ET.SubElement(root, "part-list")
    sp = ET.SubElement(part_list, "score-part", {"id": "P1"})
    ET.SubElement(sp, "part-name").text = "Piano"
    part = ET.SubElement(root, "part", {"id": "P1"})

    total_measures = max(1, max_measure + 1)

    def _emit_staff(measure_el: ET.Element, m_idx: int, hand: str) -> None:
        staff_num = "1" if hand == "R" else "2"
        voice_num = "1" if hand == "R" else "2"
        slot_map = by_measure_hand.get((m_idx, hand), {})
        if not slot_map:
            rest_note = ET.SubElement(measure_el, "note")
            ET.SubElement(rest_note, "rest", {"measure": "yes"})
            ET.SubElement(rest_note, "duration").text = str(measure_slots)
            ET.SubElement(rest_note, "voice").text = voice_num
            ET.SubElement(rest_note, "staff").text = staff_num
            return

        sorted_slots = sorted(slot_map.keys())
        cursor = 0
        # Track active alteration per (step, octave) within the measure to emit exact MusicXML <accidental> marks
        measure_alter: dict[tuple[str, int], int] = {}
        for s_i, slot in enumerate(sorted_slots):
            if slot > cursor:
                for r_dur in _split_rest_slots(slot - cursor):
                    r_type, r_dot = _duration_to_xml_type(r_dur)
                    rn = ET.SubElement(measure_el, "note")
                    ET.SubElement(rn, "rest")
                    ET.SubElement(rn, "duration").text = str(r_dur)
                    ET.SubElement(rn, "voice").text = voice_num
                    ET.SubElement(rn, "type").text = r_type
                    if r_dot:
                        ET.SubElement(rn, "dot")
                    ET.SubElement(rn, "staff").text = staff_num
                cursor = slot

            next_slot = sorted_slots[s_i + 1] if s_i + 1 < len(sorted_slots) else measure_slots
            max_avail = max(1, next_slot - slot)
            chord_notes = sorted(slot_map[slot], key=lambda x: int(x["pitch"]))
            # Deduplicate identical pitches in same quantized chord
            dedup: dict[int, dict[str, Any]] = {}
            for cn in chord_notes:
                dedup.setdefault(int(cn["pitch"]), cn)
            chord_list = list(dedup.values())

            raw_dur = min(max_avail, max(int(c["dur_slots"]) for c in chord_list))
            # Snap duration to clean printable rhythmic unit <= max_avail
            q_dur = 1
            for cand_d in (16, 12, 8, 6, 4, 3, 2, 1):
                if raw_dur >= cand_d:
                    q_dur = cand_d
                    break
            n_type, n_dot = _duration_to_xml_type(q_dur)

            for c_idx, cn in enumerate(chord_list):
                p = int(cn["pitch"])
                step, alter = spelling[p % 12]
                octave = (p // 12) - 1
                ne = ET.SubElement(measure_el, "note")
                if c_idx > 0:
                    ET.SubElement(ne, "chord")
                pe = ET.SubElement(ne, "pitch")
                ET.SubElement(pe, "step").text = step
                if alter != 0:
                    ET.SubElement(pe, "alter").text = str(alter)
                ET.SubElement(pe, "octave").text = str(octave)
                ET.SubElement(ne, "duration").text = str(q_dur)
                ET.SubElement(ne, "voice").text = voice_num
                ET.SubElement(ne, "type").text = n_type
                if n_dot:
                    ET.SubElement(ne, "dot")
                cur_alter = measure_alter.get((step, octave), key_step_alter[step])
                if alter != cur_alter:
                    ET.SubElement(ne, "accidental").text = alter_to_acc.get(alter, "natural")
                    measure_alter[(step, octave)] = alter
                ET.SubElement(ne, "staff").text = staff_num
                if include_fingering:
                    _attach_fingering(ne, int(cn["finger"]), hand)

            cursor = slot + q_dur

        if cursor < measure_slots:
            for r_dur in _split_rest_slots(measure_slots - cursor):
                r_type, r_dot = _duration_to_xml_type(r_dur)
                rn = ET.SubElement(measure_el, "note")
                ET.SubElement(rn, "rest")
                ET.SubElement(rn, "duration").text = str(r_dur)
                ET.SubElement(rn, "voice").text = voice_num
                ET.SubElement(rn, "type").text = r_type
                if r_dot:
                    ET.SubElement(rn, "dot")
                ET.SubElement(rn, "staff").text = staff_num

    for m_idx in range(total_measures):
        m_el = ET.SubElement(part, "measure", {"number": str(m_idx + 1)})
        if m_idx == 0:
            attrs = ET.SubElement(m_el, "attributes")
            ET.SubElement(attrs, "divisions").text = str(divisions)
            key_el = ET.SubElement(attrs, "key")
            ET.SubElement(key_el, "fifths").text = str(int(np.clip(fifths, -7, 7)))
            time_el = ET.SubElement(attrs, "time")
            ET.SubElement(time_el, "beats").text = str(beats_per_measure)
            ET.SubElement(time_el, "beat-type").text = str(beat_type)
            ET.SubElement(attrs, "staves").text = "2"
            clef1 = ET.SubElement(attrs, "clef", {"number": "1"})
            ET.SubElement(clef1, "sign").text = "G"
            ET.SubElement(clef1, "line").text = "2"
            clef2 = ET.SubElement(attrs, "clef", {"number": "2"})
            ET.SubElement(clef2, "sign").text = "F"
            ET.SubElement(clef2, "line").text = "4"

            direction = ET.SubElement(m_el, "direction", {"placement": "above"})
            dt_el = ET.SubElement(direction, "direction-type")
            met = ET.SubElement(dt_el, "metronome")
            ET.SubElement(met, "beat-unit").text = "quarter"
            ET.SubElement(met, "per-minute").text = str(int(round(bpm)))
            ET.SubElement(direction, "sound", {"tempo": str(round(bpm, 1))})

        _emit_staff(m_el, m_idx, "R")
        backup = ET.SubElement(m_el, "backup")
        ET.SubElement(backup, "duration").text = str(measure_slots)
        _emit_staff(m_el, m_idx, "L")

    xml_str = '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode")
    summary = {k: v for k, v in fing_report.items() if k != "notes"}
    summary["measures"] = total_measures
    summary["bpm"] = round(bpm, 1)
    summary["fifths"] = int(np.clip(fifths, -7, 7))
    return xml_str, summary

