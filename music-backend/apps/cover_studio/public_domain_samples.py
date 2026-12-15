"""Curated Public Domain Classical Piano MIDI generator for Harmony Auralis Explore & 10-second Onboarding (P1-03).

Generates 5 musically authentic, expressive two-hand Public Domain classical piano MIDI pieces
deterministically using `symusic`, cached cleanly under `<root>/_public_domain_samples/`.
Zero copyrighted audio or external downloads required — 100% legal for commercial & academic use.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from symusic import Note, Pedal, Score, Tempo, TimeSignature, Track


@dataclass(frozen=True)
class PublicDomainSpec:
    id: str
    slug: str
    title: str
    composer: str
    description: str
    genre: str
    difficulty_level: str
    key_label: str
    bpm: int
    meter_num: int
    meter_den: int
    hand_size: str
    builder: Callable[[], tuple[Score, list[tuple[float, str]]]]


def _make_score(bpm: int, meter_num: int, meter_den: int) -> tuple[Score, Track]:
    score = Score(ttype="second")
    score.tempos.append(Tempo(0.0, float(bpm), ttype="second"))
    score.time_signatures.append(TimeSignature(0.0, meter_num, meter_den, ttype="second"))
    track = Track(name="Grand Piano", program=0, ttype="second")
    score.tracks.append(track)
    return score, track


def _add_note(track: Track, onset: float, dur: float, pitch: int, vel: int) -> None:
    if dur <= 0.02 or pitch < 21 or pitch > 108:
        return
    track.notes.append(Note(round(onset, 4), round(dur, 4), int(pitch), max(24, min(118, int(vel))), "second"))


def _add_chord(track: Track, onset: float, dur: float, pitches: list[int] | tuple[int, ...], vel: int, roll: float = 0.0) -> None:
    for idx, p in enumerate(pitches):
        t = onset + idx * roll
        _add_note(track, t, max(0.05, dur - idx * roll), p, vel)


def _add_pedal(track: Track, onset: float, dur: float) -> None:
    if dur > 0.05:
        track.pedals.append(Pedal(round(onset, 4), round(dur, 4), "second"))


# ---------------------------------------------------------------------------
# 1. Canon in D — Johann Pachelbel (Nhập môn · D Major · 76 BPM · 4/4)
# ---------------------------------------------------------------------------
def _build_canon_in_d() -> tuple[Score, list[tuple[float, str]]]:
    bpm = 76
    beat = 60.0 / bpm
    score, track = _make_score(bpm, 4, 4)
    chords_timeline: list[tuple[float, str]] = []

    # Ground bass progression (each chord = 2 beats): D, A, Bm, F#m, G, D, G, A
    progression = [
        ("D", 50, (57, 62, 66)),
        ("A", 45, (52, 57, 61)),
        ("Bm", 47, (54, 59, 62)),
        ("F#m", 42, (49, 54, 57)),
        ("G", 43, (50, 55, 59)),
        ("D", 38, (45, 50, 54)),
        ("G", 43, (50, 55, 59)),
        ("A", 45, (52, 57, 61)),
    ]

    # Cycle 1: Warm half-note melody + gentle broken bass
    melody_c1 = [78, 76, 74, 73, 71, 69, 71, 73]  # F#5 E5 D5 C#5 B4 A4 B4 C#5
    t = 0.0
    for (lbl, bass, triad), mel in zip(progression, melody_c1):
        chords_timeline.append((round(t, 3), lbl))
        _add_pedal(track, t, beat * 1.9)
        _add_note(track, t, beat * 1.85, bass, 66)
        _add_note(track, t + beat * 0.5, beat * 1.3, triad[0], 56)
        _add_note(track, t + beat * 1.0, beat * 0.9, triad[1], 58)
        _add_note(track, t + beat * 1.5, beat * 0.45, triad[0], 52)
        _add_note(track, t, beat * 1.9, mel, 84)
        t += beat * 2.0

    # Cycle 2: Classic quarter-note melody descent + flowing LH arpeggios
    melody_c2 = [
        (74, 78),  # D5 F#5
        (73, 76),  # C#5 E5
        (71, 74),  # B4 D5
        (69, 73),  # A4 C#5
        (67, 71),  # G4 B4
        (66, 69),  # F#4 A4
        (67, 71),  # G4 B4
        (69, 73),  # A4 C#5
    ]
    for (lbl, bass, triad), (m1, m2) in zip(progression, melody_c2):
        chords_timeline.append((round(t, 3), lbl))
        _add_pedal(track, t, beat * 1.9)
        _add_note(track, t, beat * 1.85, bass, 68)
        _add_note(track, t + beat * 0.5, beat * 0.55, triad[0], 56)
        _add_note(track, t + beat * 1.0, beat * 0.55, triad[1], 60)
        _add_note(track, t + beat * 1.5, beat * 0.45, triad[2], 58)
        _add_note(track, t, beat * 0.95, m1, 82)
        _add_note(track, t + beat, beat * 0.95, m2, 86)
        t += beat * 2.0

    # Cycle 3: Flowing eighth-note variation (iconic soaring phrase)
    melody_c3 = [
        (78, 76, 78, 74),  # F#5 E5 F#5 D5
        (73, 76, 73, 69),  # C#5 E5 C#5 A4
        (71, 74, 71, 69),  # B4 D5 B4 A4
        (69, 73, 69, 66),  # A4 C#5 A4 F#4
        (67, 71, 74, 71),  # G4 B4 D5 B4
        (74, 73, 71, 69),  # D5 C#5 B4 A4
        (67, 71, 74, 76),  # G4 B4 D5 E5
        (73, 76, 79, 76),  # C#5 E5 G5 E5
    ]
    for (lbl, bass, triad), notes4 in zip(progression, melody_c3):
        chords_timeline.append((round(t, 3), lbl))
        _add_pedal(track, t, beat * 1.9)
        _add_note(track, t, beat * 1.85, bass, 70)
        _add_note(track, t + beat * 0.5, beat * 0.5, triad[0], 58)
        _add_note(track, t + beat * 1.0, beat * 0.5, triad[1], 62)
        _add_note(track, t + beat * 1.5, beat * 0.45, triad[0], 56)
        for i, p in enumerate(notes4):
            _add_note(track, t + i * beat * 0.5, beat * 0.48, p, 86 if i in (0, 2) else 79)
        t += beat * 2.0

    # Resolution cadence: D major arpeggiated warm chord
    chords_timeline.append((round(t, 3), "D"))
    _add_pedal(track, t, beat * 3.8)
    _add_chord(track, t, beat * 3.6, (38, 45, 50, 57, 62, 66, 74), 80, roll=0.045)
    return score, chords_timeline


# ---------------------------------------------------------------------------
# 2. Für Elise — L. v. Beethoven (Nhập môn · A Minor · 120 BPM · 3/8)
# ---------------------------------------------------------------------------
def _build_fur_elise() -> tuple[Score, list[tuple[float, str]]]:
    # Represent 1 eighth note = 1/3 beat at 120 BPM? Easier: 1 eighth = 0.27s (3/8 bar = 0.81s)
    bpm = 112
    e = 60.0 / bpm * 0.5  # eighth note (~0.268s)
    score, track = _make_score(bpm, 3, 8)
    chords_timeline: list[tuple[float, str]] = []
    t = 0.0

    def phrase_a(ending: str = "a") -> None:
        nonlocal t
        # Pickup: E5 D#5
        _add_note(track, t, e * 0.95, 76, 78)
        t += e
        _add_note(track, t, e * 0.95, 75, 76)
        t += e
        # Bar 1: E5 D#5 E5 B4 D5 C5 (6 eighths = 2 bars of 3/8)
        for p, v in ((76, 82), (75, 76), (76, 80), (71, 78), (74, 80), (72, 76)):
            _add_note(track, t, e * 0.95, p, v)
            t += e
        # Am bar: A4 (quarter) + LH A2 E3 A3 + RH C4 E4 A4
        chords_timeline.append((round(t, 3), "Am"))
        _add_pedal(track, t, e * 2.8)
        _add_note(track, t, e * 1.9, 69, 82)
        _add_note(track, t, e * 2.6, 45, 62)
        _add_note(track, t + e, e * 1.6, 52, 56)
        _add_note(track, t + e * 2, e * 0.95, 57, 58)
        t += e * 3
        # Pickup C4 E4 A4
        for p, v in ((60, 72), (64, 76), (69, 80)):
            _add_note(track, t, e * 0.95, p, v)
            t += e
        # E7 bar: B4 (quarter) + LH E2 E3 G#3
        chords_timeline.append((round(t, 3), "E"))
        _add_pedal(track, t, e * 2.8)
        _add_note(track, t, e * 1.9, 71, 82)
        _add_note(track, t, e * 2.6, 40, 62)
        _add_note(track, t + e, e * 1.6, 52, 56)
        _add_note(track, t + e * 2, e * 0.95, 56, 58)
        t += e * 3

        if ending == "a":
            # Pickup E4 G#4 B4
            for p, v in ((64, 74), (68, 78), (71, 82)):
                _add_note(track, t, e * 0.95, p, v)
                t += e
            # Am bar: C5 + LH A2 E3 A3 + RH E4
            chords_timeline.append((round(t, 3), "Am"))
            _add_pedal(track, t, e * 2.8)
            _add_note(track, t, e * 1.9, 72, 84)
            _add_note(track, t, e * 2.6, 45, 64)
            _add_note(track, t + e, e * 1.6, 52, 56)
            _add_note(track, t + e * 2, e * 0.95, 57, 58)
            t += e * 3
            _add_note(track, t, e * 0.95, 64, 72)
            t += e
        else:
            # Ending 2: E4 C5 B4 -> A4
            for p, v in ((64, 74), (72, 82), (71, 78)):
                _add_note(track, t, e * 0.95, p, v)
                t += e
            chords_timeline.append((round(t, 3), "Am"))
            _add_pedal(track, t, e * 2.8)
            _add_note(track, t, e * 2.6, 69, 82)
            _add_note(track, t, e * 2.6, 45, 64)
            _add_note(track, t + e, e * 1.6, 52, 56)
            _add_note(track, t + e * 2, e * 0.95, 57, 58)
            t += e * 3

    phrase_a("a")
    phrase_a("b")

    # Section B (C -> G -> Am -> E)
    for p, v in ((71, 76), (72, 80), (74, 82)):
        _add_note(track, t, e * 0.95, p, v)
        t += e

    b_bars = [
        ("C", (48, 55, 60), ((76, 1.5, 86), (67, 0.5, 74), (77, 1.0, 82))),
        ("G", (43, 55, 59), ((76, 1.0, 82), (74, 2.0, 80))),
        ("Am", (45, 52, 57), ((72, 1.0, 82), (71, 1.0, 78), (69, 1.0, 76))),
        ("E", (40, 52, 56), ((71, 2.5, 80),)),
    ]
    for lbl, lh, rh_notes in b_bars:
        chords_timeline.append((round(t, 3), lbl))
        _add_pedal(track, t, e * 2.8)
        _add_note(track, t, e * 2.5, lh[0], 64)
        _add_note(track, t + e, e * 1.5, lh[1], 56)
        _add_note(track, t + e * 2, e * 0.95, lh[2], 58)
        cur = t
        for pitch, mult, vel in rh_notes:
            _add_note(track, cur, e * mult * 0.95, pitch, vel)
            cur += e * mult
        t += e * 3

    # Return to A ending cleanly
    phrase_a("b")
    chords_timeline.append((round(t, 3), "Am"))
    _add_pedal(track, t, e * 5.0)
    _add_chord(track, t, e * 4.8, (45, 52, 57, 64, 69), 76, roll=0.04)
    return score, chords_timeline


# ---------------------------------------------------------------------------
# 3. Gymnopédie No. 1 — Erik Satie (Trung cấp · D Major · 76 BPM · 3/4)
# ---------------------------------------------------------------------------
def _build_gymnopedie_1() -> tuple[Score, list[tuple[float, str]]]:
    bpm = 76
    b = 60.0 / bpm
    score, track = _make_score(bpm, 3, 4)
    chords_timeline: list[tuple[float, str]] = []
    t = 0.0

    def waltz_bar(lbl: str, bass: int, mid_chord: tuple[int, ...], mel: list[tuple[float, float, int, int]]) -> None:
        nonlocal t
        chords_timeline.append((round(t, 3), lbl))
        _add_pedal(track, t, b * 2.9)
        _add_note(track, t, b * 2.8, bass, 58)
        _add_chord(track, t + b, b * 1.85, mid_chord, 56)
        for offset_b, dur_b, pitch, vel in mel:
            _add_note(track, t + offset_b * b, dur_b * b * 0.95, pitch, vel)
        t += b * 3.0

    # 4-bar dreamy intro (Gmaj7 <-> Dmaj7)
    waltz_bar("Gmaj7", 43, (59, 62, 66), [])
    waltz_bar("Dmaj7", 38, (57, 61, 66), [])
    waltz_bar("Gmaj7", 43, (59, 62, 66), [])
    waltz_bar("Dmaj7", 38, (57, 61, 66), [])

    # Main iconic melody (8 bars)
    waltz_bar("Gmaj7", 43, (59, 62, 66), [(1.0, 1.0, 78, 78), (2.0, 1.0, 81, 82)])
    waltz_bar("Dmaj7", 38, (57, 61, 66), [(0.0, 1.0, 79, 80), (1.0, 1.0, 78, 76), (2.0, 1.0, 73, 74)])
    waltz_bar("Gmaj7", 43, (59, 62, 66), [(0.0, 1.0, 71, 74), (1.0, 1.0, 73, 76), (2.0, 1.0, 74, 78)])
    waltz_bar("Dmaj7", 38, (57, 61, 66), [(0.0, 2.9, 69, 76)])

    waltz_bar("F#m", 42, (57, 61, 66), [(0.0, 2.9, 66, 74)])
    waltz_bar("Bm", 47, (54, 59, 62), [(0.0, 2.9, 66, 72)])
    waltz_bar("Em7", 40, (55, 59, 62), [(0.0, 2.9, 66, 72)])
    waltz_bar("A7", 45, (55, 61, 64), [(0.0, 1.0, 67, 74), (1.0, 1.0, 69, 76), (2.0, 1.0, 73, 78)])

    # Lush second phrase
    waltz_bar("Dmaj7", 38, (54, 57, 61), [(0.0, 2.9, 74, 80)])
    waltz_bar("Gmaj7", 43, (59, 62, 66), [(1.0, 1.0, 78, 78), (2.0, 1.0, 81, 82)])
    waltz_bar("Dmaj7", 38, (57, 61, 66), [(0.0, 1.0, 79, 78), (1.0, 1.0, 78, 76), (2.0, 1.0, 73, 72)])
    waltz_bar("Dmaj7", 38, (50, 57, 61, 66), [(0.0, 2.9, 74, 74)])
    return score, chords_timeline


# ---------------------------------------------------------------------------
# 4. Moonlight Sonata (Mvt. 1) — L. v. Beethoven (Trung cấp · C#m · 58 BPM · 4/4)
# ---------------------------------------------------------------------------
def _build_moonlight_sonata() -> tuple[Score, list[tuple[float, str]]]:
    bpm = 58
    b = 60.0 / bpm
    trip = b / 3.0
    score, track = _make_score(bpm, 4, 4)
    chords_timeline: list[tuple[float, str]] = []
    t = 0.0

    def moonlight_bar(
        lbl: str,
        bass_oct: tuple[int, int],
        arps: list[tuple[int, int, int]],
        melody: list[tuple[float, float, int, int]],
    ) -> None:
        nonlocal t
        chords_timeline.append((round(t, 3), lbl))
        _add_pedal(track, t, b * 3.85)
        for p in bass_oct:
            _add_note(track, t, b * 3.8, p, 62)
        for beat_idx in range(4):
            triad = arps[beat_idx % len(arps)]
            for k, p in enumerate(triad):
                onset = t + beat_idx * b + k * trip
                _add_note(track, onset, trip * 0.95, p, 58 if k == 0 else 53)
        for beat_pos, dur_b, pitch, vel in melody:
            _add_note(track, t + beat_pos * b, dur_b * b * 0.96, pitch, vel)
        t += b * 4.0

    # Bars 1-4: Iconic opening progression (C#m -> C#m/B -> A -> D/F# -> G#7)
    moonlight_bar("C#m", (37, 49), [(56, 61, 64)], [])
    moonlight_bar("C#m/B", (35, 47), [(56, 61, 64)], [])
    moonlight_bar("A", (33, 45), [(57, 61, 64), (57, 61, 64), (57, 62, 66), (57, 62, 66)], [])
    moonlight_bar("G#7", (32, 44), [(56, 60, 66), (56, 61, 64), (56, 61, 63), (54, 60, 63)], [])

    # Bars 5-8: Melody enters on G#4 dotted rhythm
    moonlight_bar("C#m", (37, 49), [(52, 56, 61)], [(3.0, 0.72, 68, 82), (3.75, 0.25, 68, 76)])
    moonlight_bar("C#m", (37, 49), [(56, 61, 64)], [(0.0, 3.0, 68, 84), (3.0, 0.72, 68, 80), (3.75, 0.25, 68, 76)])
    moonlight_bar("G#7", (32, 44), [(56, 62, 66)], [(0.0, 2.0, 68, 84), (2.0, 2.0, 68, 80)])
    moonlight_bar("C#m", (37, 49), [(56, 61, 64)], [(0.0, 2.0, 69, 86), (2.0, 2.0, 68, 82)])
    moonlight_bar("F#m", (42, 54), [(57, 61, 66)], [(0.0, 2.0, 66, 82), (2.0, 2.0, 64, 78)])
    moonlight_bar("C#m", (37, 49), [(56, 61, 64)], [(0.0, 3.8, 61, 80)])
    return score, chords_timeline


# ---------------------------------------------------------------------------
# 5. Ode to Joy — Concert Etude (Biểu diễn · C Major · 108 BPM · 4/4)
# ---------------------------------------------------------------------------
def _build_ode_to_joy_concert() -> tuple[Score, list[tuple[float, str]]]:
    bpm = 108
    b = 60.0 / bpm
    score, track = _make_score(bpm, 4, 4)
    chords_timeline: list[tuple[float, str]] = []
    t = 0.0

    # 8-bar grand concert harmonization with octaves, full inner voices, and driving arpeggios
    bars = [
        ("C", (36, 48, 52, 55), [(64, 76, 1.0), (64, 76, 1.0), (65, 77, 1.0), (67, 79, 1.0)]),
        ("G", (43, 50, 55, 59), [(67, 79, 1.0), (65, 77, 1.0), (64, 76, 1.0), (62, 74, 1.0)]),
        ("C", (36, 48, 52, 55), [(60, 72, 1.0), (60, 72, 1.0), (62, 74, 1.0), (64, 76, 1.0)]),
        ("G7", (43, 50, 53, 59), [(64, 76, 1.5), (62, 74, 0.5), (62, 74, 2.0)]),
        ("C", (36, 48, 52, 55), [(64, 76, 1.0), (64, 76, 1.0), (65, 77, 1.0), (67, 79, 1.0)]),
        ("Am", (45, 52, 57, 60), [(67, 79, 1.0), (65, 77, 1.0), (64, 76, 1.0), (62, 74, 1.0)]),
        ("F", (41, 48, 53, 57), [(60, 72, 1.0), (60, 72, 1.0), (62, 74, 1.0), (64, 76, 1.0)]),
        ("G->C", (43, 50, 55, 59), [(62, 74, 1.5), (60, 72, 0.5), (60, 72, 2.0)]),
        # Bridge
        ("G", (43, 50, 55, 59), [(62, 74, 1.0), (62, 74, 1.0), (64, 76, 1.0), (60, 72, 1.0)]),
        ("G7", (43, 50, 53, 59), [(62, 74, 1.0), (64, 76, 0.5), (65, 77, 0.5), (64, 76, 1.0), (60, 72, 1.0)]),
        ("E7", (40, 47, 52, 56), [(62, 74, 1.0), (64, 76, 0.5), (65, 77, 0.5), (64, 76, 1.0), (62, 74, 1.0)]),
        ("G", (43, 50, 55, 59), [(60, 72, 1.0), (62, 74, 1.0), (55, 67, 2.0)]),
        # Climax Finale
        ("C", (36, 48, 52, 55), [(64, 76, 1.0), (64, 76, 1.0), (65, 77, 1.0), (67, 79, 1.0)]),
        ("F", (41, 48, 53, 57), [(67, 79, 1.0), (65, 77, 1.0), (64, 76, 1.0), (62, 74, 1.0)]),
        ("C/G", (43, 48, 52, 55), [(60, 72, 1.0), (60, 72, 1.0), (62, 74, 1.0), (64, 76, 1.0)]),
        ("C", (36, 48, 52, 55), [(62, 74, 1.5), (60, 72, 0.5), (60, 72, 2.0)]),
    ]

    for bar_idx, (lbl, lh, rh_steps) in enumerate(bars):
        chords_timeline.append((round(t, 3), lbl))
        _add_pedal(track, t, b * 3.85)
        # Driving eighth-note concert LH arpeggio
        for step in range(8):
            lh_pitch = lh[step % len(lh)]
            _add_note(track, t + step * b * 0.5, b * 0.48, lh_pitch, 74 if step in (0, 4) else 64)
        # Grand RH octaves + inner harmony on strong beats
        cur = t
        for low_p, high_p, dur_b in rh_steps:
            vel = 94 if bar_idx >= 12 else 88
            _add_note(track, cur, dur_b * b * 0.94, high_p, vel)
            _add_note(track, cur, dur_b * b * 0.94, low_p, vel - 8)
            if bar_idx >= 12 and dur_b >= 1.0:
                _add_note(track, cur, dur_b * b * 0.9, low_p + 4, vel - 16)
            cur += dur_b * b
        t += b * 4.0

    chords_timeline.append((round(t, 3), "C"))
    _add_pedal(track, t, b * 3.8)
    _add_chord(track, t, b * 3.6, (36, 48, 55, 60, 64, 67, 72), 96, roll=0.03)
    return score, chords_timeline


PUBLIC_DOMAIN_CLASSICS: tuple[PublicDomainSpec, ...] = (
    PublicDomainSpec(
        id="pd-canon-in-d",
        slug="canon-in-d",
        title="Canon in D",
        composer="Johann Pachelbel",
        description="Bản cổ điển kinh điển với vòng hòa âm 8 hợp âm bất hủ, tách tay rõ ràng kèm đánh số ngón 1–5 — lý tưởng để bắt đầu làm quen Đàn Piano 88 phím.",
        genre="classical",
        difficulty_level="beginner",
        key_label="Rê trưởng (D)",
        bpm=76,
        meter_num=4,
        meter_den=4,
        hand_size="medium",
        builder=_build_canon_in_d,
    ),
    PublicDomainSpec(
        id="pd-fur-elise",
        slug="fur-elise",
        title="Für Elise (Bagatelle No. 25)",
        composer="Ludwig van Beethoven",
        description="Giai điệu La thứ quen thuộc bậc nhất của Beethoven gồm trọn phần mở đầu A, chuyển đoạn B và phần kết — rất thích hợp luyện tập Chế độ Chờ bấm đúng.",
        genre="classical",
        difficulty_level="beginner",
        key_label="La thứ (Am)",
        bpm=112,
        meter_num=3,
        meter_den=8,
        hand_size="medium",
        builder=_build_fur_elise,
    ),
    PublicDomainSpec(
        id="pd-gymnopedie-1",
        slug="gymnopedie-1",
        title="Gymnopédie No. 1",
        composer="Erik Satie",
        description="Bản waltz chậm rãi đầy chất thơ với hợp âm Gmaj7 – Dmaj7 mềm mại ở tay trái và giai điệu thanh thoát — luyện kiểm soát lực phím & pedal vang.",
        genre="classical",
        difficulty_level="intermediate",
        key_label="Rê trưởng (D)",
        bpm=76,
        meter_num=3,
        meter_den=4,
        hand_size="medium",
        builder=_build_gymnopedie_1,
    ),
    PublicDomainSpec(
        id="pd-moonlight-sonata",
        slug="moonlight-sonata",
        title="Moonlight Sonata (Chương 1)",
        composer="Ludwig van Beethoven",
        description="Trích đoạn chương Adagio sostenuto với chùm 3 arpeggio liên tục, quãng bát trầm sâu lắng và giai điệu cantabile đặc trưng giọng Đô thăng thứ.",
        genre="classical",
        difficulty_level="intermediate",
        key_label="Đô thăng thứ (C#m)",
        bpm=58,
        meter_num=4,
        meter_den=4,
        hand_size="medium",
        builder=_build_moonlight_sonata,
    ),
    PublicDomainSpec(
        id="pd-ode-to-joy-concert",
        slug="ode-to-joy-concert",
        title="Ode to Joy — Biểu diễn (Concert)",
        composer="Ludwig van Beethoven",
        description="Phiên bản hòa âm dày trình độ Biểu diễn với quãng tám tay phải, rải arpeggio tốc độ cao tay trái và đoạn cao trào cuối bài — thử thách AI Piano Coach.",
        genre="classical",
        difficulty_level="concert",
        key_label="Đô trưởng (C)",
        bpm=108,
        meter_num=4,
        meter_den=4,
        hand_size="medium",
        builder=_build_ode_to_joy_concert,
    ),
)

PUBLIC_DOMAIN_BY_ID: dict[str, PublicDomainSpec] = {spec.id: spec for spec in PUBLIC_DOMAIN_CLASSICS}


def ensure_public_domain_midi(root: Path, item_id: str) -> tuple[PublicDomainSpec, Path, list[tuple[float, str]]]:
    """Ensure the deterministic MIDI file for a curated Public Domain classic exists on disk."""
    spec = PUBLIC_DOMAIN_BY_ID.get(item_id)
    if spec is None:
        raise KeyError(f"Unknown public domain sample: {item_id}")
    samples_dir = Path(root) / "_public_domain_samples"
    samples_dir.mkdir(parents=True, exist_ok=True)
    midi_path = samples_dir / f"{spec.slug}.mid"
    score, chords = spec.builder()
    if not midi_path.is_file():
        tmp_path = samples_dir / f".{spec.slug}.mid.tmp"
        score.dump_midi(str(tmp_path))
        tmp_path.replace(midi_path)
    return spec, midi_path, chords


def compute_classic_metrics(root: Path, spec: PublicDomainSpec) -> dict[str, Any]:
    """Build deterministic MIDI & compute real difficulty + ergonomic metadata for seeding Explore."""
    _, midi_path, _ = ensure_public_domain_midi(root, spec.id)
    from .adaptive_difficulty import evaluate_piano_difficulty
    from .midi_repair import _load_midi_elements

    notes, _pedals, duration = _load_midi_elements(midi_path)
    diff = evaluate_piano_difficulty(notes, duration, hand_size=spec.hand_size)
    fing = diff.get("fingering") or {}
    return {
        "duration_sec": round(float(duration), 2),
        "note_count": len(notes),
        "difficulty_score": round(float(diff.get("difficulty_score") or 0.0), 1),
        "ergonomic_score": round(float(fing.get("ergonomic_score") or 90.0), 1),
    }

