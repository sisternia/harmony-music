"""Tests for Viterbi Auto-Fingering (1-5), Krumhansl-Schmuckler Key Detection,
Adaptive Difficulty Arranger (4 Levels), and MusicXML Verovio annotation APIs."""

from __future__ import annotations

import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
from symusic import Note, Score, Tempo, TimeSignature, Track

from cover_studio.adaptive_difficulty import (
    ArrangeOptions,
    arrange_for_difficulty,
    detect_musical_key,
    evaluate_piano_difficulty,
    preview_adaptive_arrangement,
)
from cover_studio.app import create_app
from cover_studio.piano_fingering import (
    annotate_musicxml_with_fingering,
    compute_piano_fingering,
    midi_to_fingered_musicxml,
    solve_hand_fingering,
    split_notes_to_hands,
)
from cover_studio.project import Project


def _write_virtuoso_d_major_midi(path: Path) -> None:
    """Create a rich, realistic multi-bar D-Major concert piano MIDI fixture
    (wide LH arpeggios, 14-semitone spreads, 7-note chords, black keys F#/C#)."""
    score = Score(ttype="second")
    score.tempos.append(Tempo(0.0, 120.0, ttype="second"))
    score.time_signatures.append(TimeSignature(0.0, 4, 4, ttype="second"))
    track = Track(name="Piano", program=0, ttype="second")

    # 8 bars in D Major (I - V - vi - IV - I - V - IV - I)
    progression = [
        (38, [50, 54, 57, 62], [66, 69, 74, 78]),  # D Major
        (45, [52, 57, 61, 64], [69, 73, 76, 81]),  # A Major
        (47, [54, 59, 62, 66], [71, 74, 78, 83]),  # B Minor
        (43, [50, 55, 59, 62], [67, 71, 74, 79]),  # G Major
    ] * 2

    t = 0.0
    for bass, lh_arp, rh_chord in progression:
        # Downbeat thick 7-note concert block chord (span > 12 in both hands)
        track.notes.append(Note(t, 0.9, bass, 96, "second"))
        track.notes.append(Note(t, 0.9, bass + 7, 84, "second"))
        track.notes.append(Note(t, 0.9, bass + 14, 80, "second"))  # wide 14-semitone LH spread!
        for p in rh_chord:
            track.notes.append(Note(t, 0.85, p, 94 if p == rh_chord[-1] else 78, "second"))
        # Rapid 16th-note LH arpeggio + RH melody runs across the bar
        for step in range(1, 8):
            st = t + step * 0.25
            track.notes.append(Note(st, 0.20, lh_arp[step % len(lh_arp)], 72, "second"))
            mel_p = rh_chord[step % len(rh_chord)]
            track.notes.append(Note(st, 0.22, mel_p, 90, "second"))
            if step % 2 == 0:
                track.notes.append(Note(st, 0.20, mel_p - 4, 70, "second"))
        t += 2.0

    score.tracks.append(track)
    score.dump_midi(str(path))


class ViterbiAutoFingeringTests(unittest.TestCase):
    def test_right_hand_c_major_scale_uses_valid_thumb_under_crossing(self):
        c_major = [60, 62, 64, 65, 67, 69, 71, 72]
        notes = [
            {"idx": i, "onset": i * 0.25, "duration": 0.23, "pitch": p, "velocity": 82}
            for i, p in enumerate(c_major)
        ]
        fingered, metrics = solve_hand_fingering(notes, hand="R", hand_size="medium")
        fingers = [n["finger"] for n in fingered]
        self.assertEqual(len(fingers), 8)
        self.assertTrue(all(1 <= f <= 5 for f in fingers))
        # Must perform a clean thumb-under crossing (1 appears at least twice on ascending 8-note scale)
        self.assertGreaterEqual(fingers.count(1), 2)
        # Never use awkward 5->1 crossing inside a smooth scale
        self.assertEqual(metrics["awkward_crossings"], 0)
        self.assertGreaterEqual(metrics["ergonomic_score"], 75)

    def test_polyphonic_chords_respect_strict_anatomical_finger_order(self):
        # Right hand triad C4-E4-G4 -> strictly ascending fingers (f1 < f2 < f3)
        rh_chord = [
            {"idx": 1, "onset": 0.0, "duration": 0.5, "pitch": 60, "velocity": 85},
            {"idx": 2, "onset": 0.0, "duration": 0.5, "pitch": 64, "velocity": 85},
            {"idx": 3, "onset": 0.0, "duration": 0.5, "pitch": 67, "velocity": 85},
        ]
        rh_out, _ = solve_hand_fingering(rh_chord, hand="R", hand_size="medium")
        rh_f = [n["finger"] for n in sorted(rh_out, key=lambda x: x["pitch"])]
        self.assertLess(rh_f[0], rh_f[1])
        self.assertLess(rh_f[1], rh_f[2])

        # Left hand triad C3-E3-G3 -> strictly descending fingers (f1 > f2 > f3)
        lh_chord = [
            {"idx": 1, "onset": 0.0, "duration": 0.5, "pitch": 48, "velocity": 85},
            {"idx": 2, "onset": 0.0, "duration": 0.5, "pitch": 52, "velocity": 85},
            {"idx": 3, "onset": 0.0, "duration": 0.5, "pitch": 55, "velocity": 85},
        ]
        lh_out, _ = solve_hand_fingering(lh_chord, hand="L", hand_size="medium")
        lh_f = [n["finger"] for n in sorted(lh_out, key=lambda x: x["pitch"])]
        self.assertGreater(lh_f[0], lh_f[1])
        self.assertGreater(lh_f[1], lh_f[2])

    def test_black_key_passage_avoids_thumb_on_black_keys(self):
        # Three consecutive black keys F#4-G#4-A#4 should naturally use fingers 2-3-4, not thumb (1)
        notes = [
            {"idx": 0, "onset": 0.0, "duration": 0.25, "pitch": 66, "velocity": 80},
            {"idx": 1, "onset": 0.25, "duration": 0.25, "pitch": 68, "velocity": 80},
            {"idx": 2, "onset": 0.50, "duration": 0.25, "pitch": 70, "velocity": 80},
        ]
        fingered, metrics = solve_hand_fingering(notes, hand="R", hand_size="medium")
        self.assertEqual(metrics["thumb_on_black"], 0)
        self.assertNotIn(1, [n["finger"] for n in fingered])

    def test_hand_size_small_penalizes_wide_ninth_more_than_large(self):
        # Wide Major 9th chord (C4 - D5 = 14 semitones)
        wide_chord = [
            {"idx": 0, "onset": 0.0, "duration": 0.5, "pitch": 60, "velocity": 85},
            {"idx": 1, "onset": 0.0, "duration": 0.5, "pitch": 74, "velocity": 85},
        ]
        _, small_m = solve_hand_fingering(wide_chord, hand="R", hand_size="small")
        _, large_m = solve_hand_fingering(wide_chord, hand="R", hand_size="large")
        self.assertGreater(small_m["total_cost"], large_m["total_cost"])
        self.assertLessEqual(small_m["ergonomic_score"], large_m["ergonomic_score"])

    def test_smooth_hand_split_keeps_melody_dip_below_middle_c_in_right_hand(self):
        # Melody E4 -> D4 -> C4 -> B3 -> C4 accompanied by low C3 bass
        notes = [
            {"idx": 0, "onset": 0.0, "duration": 1.0, "pitch": 48, "velocity": 80},
            {"idx": 1, "onset": 0.0, "duration": 0.25, "pitch": 64, "velocity": 90},
            {"idx": 2, "onset": 0.25, "duration": 0.25, "pitch": 62, "velocity": 90},
            {"idx": 3, "onset": 0.50, "duration": 0.25, "pitch": 60, "velocity": 90},
            {"idx": 4, "onset": 0.75, "duration": 0.25, "pitch": 59, "velocity": 90},  # B3 dip
            {"idx": 5, "onset": 1.00, "duration": 0.25, "pitch": 60, "velocity": 90},
        ]
        lh, rh = split_notes_to_hands(notes, split_pitch=60)
        rh_idxs = {n["idx"] for n in rh}
        lh_idxs = {n["idx"] for n in lh}
        self.assertIn(0, lh_idxs)
        self.assertIn(4, rh_idxs)  # B3 stays smoothly in RH phrase!

    def test_musicxml_annotation_injects_and_strips_fingering_idempotently(self):
        sample_xml = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="3.1">
  <part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list>
  <part id="P1">
    <measure number="1">
      <attributes>
        <divisions>4</divisions>
        <staves>2</staves>
      </attributes>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><staff>1</staff></note>
      <note><chord/><pitch><step>E</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><staff>1</staff></note>
      <note><pitch><step>E</step><octave>4</octave></pitch><duration>4</duration><tie type="stop"/><voice>1</voice><staff>1</staff></note>
      <backup><duration>8</duration></backup>
      <note><pitch><step>C</step><octave>3</octave></pitch><duration>8</duration><voice>2</voice><staff>2</staff></note>
    </measure>
  </part>
</score-partwise>"""

        xml_on, report = annotate_musicxml_with_fingering(sample_xml, hand_size="medium", include_fingering=True)
        root_on = ET.fromstring(xml_on)
        fings = root_on.findall(".//fingering")
        # 3 attack notes (C4, E4, C3); tied stop note must NOT receive a fingering
        self.assertEqual(len(fings), 3)
        self.assertTrue(all(f.text in {"1", "2", "3", "4", "5"} for f in fings))
        self.assertEqual(report["note_count"], 3)

        # Calling again with include_fingering=False removes all <fingering> cleanly
        xml_off, _ = annotate_musicxml_with_fingering(xml_on, hand_size="medium", include_fingering=False)
        root_off = ET.fromstring(xml_off)
        self.assertEqual(len(root_off.findall(".//fingering")), 0)

    def test_musicxml_dtd_places_notations_before_lyric_and_tracks_pickup_meter(self):
        # Measure 1 is a 2/4 pickup bar with a <lyric> child; Measure 2 switches to 4/4.
        xml_with_lyric_and_pickup = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="3.1">
  <part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list>
  <part id="P1">
    <measure number="1">
      <attributes>
        <divisions>4</divisions>
        <time><beats>2</beats><beat-type>4</beat-type></time>
        <staves>2</staves>
      </attributes>
      <note>
        <pitch><step>C</step><octave>4</octave></pitch>
        <duration>8</duration><voice>1</voice><staff>1</staff>
        <lyric number="1"><text>La</text></lyric>
      </note>
    </measure>
    <measure number="2">
      <attributes><time><beats>4</beats><beat-type>4</beat-type></time></attributes>
      <note>
        <pitch><step>D</step><octave>4</octave></pitch>
        <duration>4</duration><voice>1</voice><staff>1</staff>
        <play><mute>straight</mute></play>
      </note>
    </measure>
  </part>
</score-partwise>"""

        xml_out, report = annotate_musicxml_with_fingering(xml_with_lyric_and_pickup, hand_size="medium")
        root = ET.fromstring(xml_out)
        self.assertEqual(report["note_count"], 2)
        notes = root.findall(".//note")
        for note_el in notes:
            tags = [ch.tag.split("}")[-1] for ch in note_el]
            self.assertIn("notations", tags)
            if "lyric" in tags:
                self.assertLess(tags.index("notations"), tags.index("lyric"))
            if "play" in tags:
                self.assertLess(tags.index("notations"), tags.index("play"))

    def test_midi_to_fingered_musicxml_emits_explicit_accidentals_against_key_signature(self):
        with tempfile.TemporaryDirectory() as tmp:
            midi_path = Path(tmp) / "d_major_with_f_natural.mid"
            score = Score(ttype="second")
            score.tempos.append(Tempo(0.0, 120.0, ttype="second"))
            score.time_signatures.append(TimeSignature(0.0, 4, 4, ttype="second"))
            track = Track(name="Piano", program=0, ttype="second")
            # In D Major (fifths=2, F# in key sig): F#4 (66) -> F natural 4 (65) -> F#4 (66) in same bar
            track.notes.append(Note(0.0, 0.45, 66, 85, "second"))  # F#4 (in key -> no accidental)
            track.notes.append(Note(0.5, 0.45, 65, 85, "second"))  # F4 natural (needs <accidental>natural</accidental>)
            track.notes.append(Note(1.0, 0.45, 66, 85, "second"))  # F#4 restored (needs <accidental>sharp</accidental>)
            score.tracks.append(track)
            score.dump_midi(str(midi_path))

            xml_str, _ = midi_to_fingered_musicxml(midi_path, title="Accidental Test", fifths=2)
            root = ET.fromstring(xml_str)
            rh_notes = [n for n in root.findall(".//note") if n.find("pitch") is not None and n.findtext("staff") == "1"]
            self.assertEqual(len(rh_notes), 3)
            self.assertIsNone(rh_notes[0].find("accidental"))
            self.assertEqual(rh_notes[1].findtext("accidental"), "natural")
            self.assertEqual(rh_notes[2].findtext("accidental"), "sharp")

    def test_ergonomic_score_resists_single_outlier_rolled_chord_saturation(self):
        # 20 smooth C-major stepwise notes + 1 extreme 24-semitone raw AI rolled-chord burst
        notes = [
            {"idx": i, "onset": i * 0.25, "duration": 0.22, "pitch": 60 + (i % 5) * 2, "velocity": 80}
            for i in range(20)
        ]
        notes.append({"idx": 20, "onset": 5.0, "duration": 0.4, "pitch": 48, "velocity": 80})
        notes.append({"idx": 21, "onset": 5.0, "duration": 0.4, "pitch": 72, "velocity": 80})
        _, m_small = solve_hand_fingering(notes, hand="R", hand_size="small")
        _, m_med = solve_hand_fingering(notes, hand="R", hand_size="medium")
        _, m_large = solve_hand_fingering(notes, hand="R", hand_size="large")
        # Must NOT collapse to the floor (15) from a single outlier slice
        self.assertGreater(m_med["ergonomic_score"], 50)
        self.assertLessEqual(m_small["ergonomic_score"], m_med["ergonomic_score"])
        self.assertLessEqual(m_med["ergonomic_score"], m_large["ergonomic_score"])


class AdaptiveDifficultyAndApiTests(unittest.TestCase):
    def test_krumhansl_schmuckler_key_detection_and_four_levels_progression(self):
        with tempfile.TemporaryDirectory() as tmp:
            midi_path = Path(tmp) / "virtuoso_d_major.mid"
            _write_virtuoso_d_major_midi(midi_path)

            # Preview all 4 levels on the exact same D-Major concert MIDI
            p_beg = preview_adaptive_arrangement(
                midi_path, ArrangeOptions(level="beginner", hand_size="small", auto_transpose_easy_key=True)
            )
            p_int = preview_adaptive_arrangement(
                midi_path, ArrangeOptions(level="intermediate", hand_size="medium", auto_transpose_easy_key=False)
            )
            p_con = preview_adaptive_arrangement(
                midi_path, ArrangeOptions(level="concert", hand_size="large", auto_transpose_easy_key=False)
            )
            p_voc = preview_adaptive_arrangement(
                midi_path, ArrangeOptions(level="vocal_accompaniment", hand_size="medium")
            )

            # 1. Key detection accurately identifies D Major (fifths = +2) and beginner transposes -2 to C Major!
            self.assertEqual(p_beg["detected_key"]["label"], "D Major")
            self.assertEqual(p_beg["detected_key"]["fifths"], 2)
            self.assertEqual(p_beg["transpose_semitones"], -2)
            self.assertEqual(p_beg["target_key"]["label"], "C Major")
            self.assertEqual(p_beg["target_key"]["fifths"], 0)

            # 2. Beginner dramatically lowers black-key ratio, hand span (<= 8), polyphony (<= 3), and difficulty vs original!
            self.assertLess(
                p_beg["after"]["difficulty"]["black_key_ratio"],
                p_beg["before"]["difficulty"]["black_key_ratio"],
            )
            self.assertLessEqual(p_beg["after"]["difficulty"]["max_rh_span"], 7)
            self.assertLessEqual(p_beg["after"]["difficulty"]["max_lh_span"], 8)
            self.assertLessEqual(p_beg["after"]["difficulty"]["max_polyphony"], 3)
            self.assertLess(
                p_beg["after"]["difficulty"]["difficulty_score"],
                p_beg["before"]["difficulty"]["difficulty_score"],
            )

            # 3. Monotonic difficulty ordering: Beginner < Intermediate <= Concert
            self.assertLess(
                p_beg["after"]["difficulty"]["difficulty_score"],
                p_int["after"]["difficulty"]["difficulty_score"],
            )
            self.assertLessEqual(
                p_int["after"]["difficulty"]["difficulty_score"],
                p_con["after"]["difficulty"]["difficulty_score"] + 0.2,
            )
            self.assertLessEqual(p_int["after"]["difficulty"]["max_polyphony"], 5)

            # 4. Vocal accompaniment trims dense lead melody notes while retaining harmonic bass/comping
            self.assertGreater(p_voc["after"]["note_count"], 16)
            self.assertLess(p_voc["after"]["note_count"], p_voc["before"]["note_count"])

            # 5. Instant Grand-Staff MusicXML export generates valid Verovio-ready XML with fingerings
            xml_str, xml_sum = midi_to_fingered_musicxml(midi_path, title="D Major Test", hand_size="medium", fifths=2)
            root = ET.fromstring(xml_str)
            self.assertEqual(root.findtext(".//key/fifths"), "2")
            self.assertEqual(root.findtext(".//attributes/staves"), "2")
            self.assertGreater(len(root.findall(".//fingering")), 20)
            self.assertGreaterEqual(xml_sum["measures"], 4)

    def test_studio_api_adaptive_difficulty_apply_instant_score_and_dynamic_fingering(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = Project.create(root, "Virtuoso Demo")
            take = proj.new_takes(
                1,
                {
                    "params": {"channel": 0},
                    "model": {"id": "test-model", "label": "Test Model"},
                    "seed": 42,
                    "count": 1,
                    "continue_from": None,
                },
            )[0]
            _write_virtuoso_d_major_midi(proj.take_midi(take["id"]))
            proj.update_take(take["id"], state="done", duration=16.0, notes=160)

            fake_engine = MagicMock()
            fake_engine.status.return_value = {"loaded": None, "device": "cpu", "tsumugi": False, "models": [], "score_models": []}
            app = create_app(root, fake_engine)
            client = TestClient(app)

            # 1. Specs endpoint
            r_specs = client.get("/api/adaptive-difficulty/specs")
            self.assertEqual(r_specs.status_code, 200)
            self.assertEqual(len(r_specs.json()["levels"]), 4)

            # 2. Preview endpoint
            r_prev = client.post(
                f"/api/projects/{proj.id}/adaptive-difficulty/preview",
                json={"target": "take", "take_id": take["id"], "level": "beginner", "hand_size": "small"},
            )
            self.assertEqual(r_prev.status_code, 200)
            prev_body = r_prev.json()
            self.assertEqual(prev_body["target_key"]["label"], "C Major")
            self.assertGreater(len(prev_body["after"]["fingered_notes"]), 10)

            # 3. Apply endpoint creates a new Take with cover.mid + fingered score.musicxml immediately!
            r_apply = client.post(
                f"/api/projects/{proj.id}/adaptive-difficulty/apply",
                json={
                    "target": "take",
                    "take_id": take["id"],
                    "level": "beginner",
                    "hand_size": "small",
                    "name": "Bản Nhập môn C Major",
                },
            )
            self.assertEqual(r_apply.status_code, 200)
            new_tid = r_apply.json()["created_take_id"]
            self.assertTrue(proj.take_midi(new_tid).is_file())
            self.assertTrue((proj.take_dir(new_tid) / "score.musicxml").is_file())

            # 4. Dynamic score.musicxml toggle (?fingering=true&hand_size=large vs ?fingering=false)
            r_xml_on = client.get(f"/api/projects/{proj.id}/takes/{new_tid}/score.musicxml?fingering=true&hand_size=large")
            self.assertEqual(r_xml_on.status_code, 200)
            self.assertEqual(r_xml_on.headers.get("X-Fingering-Hand-Size"), "large")
            self.assertEqual(r_xml_on.headers.get("X-Fingering-Enabled"), "1")
            self.assertGreater(len(ET.fromstring(r_xml_on.text).findall(".//fingering")), 10)

            r_xml_off = client.get(f"/api/projects/{proj.id}/takes/{new_tid}/score.musicxml?fingering=false")
            self.assertEqual(r_xml_off.status_code, 200)
            self.assertEqual(r_xml_off.headers.get("X-Fingering-Enabled"), "0")
            self.assertEqual(len(ET.fromstring(r_xml_off.text).findall(".//fingering")), 0)

            # 5. Instant score endpoint works directly on the original take without GPU
            r_inst = client.post(
                f"/api/projects/{proj.id}/takes/{take['id']}/instant-score",
                json={"hand_size": "medium", "include_fingering": True},
            )
            self.assertEqual(r_inst.status_code, 200)
            self.assertEqual(r_inst.json()["detected_key"]["label"], "D Major")
            self.assertTrue((proj.take_dir(take["id"]) / "score.musicxml").is_file())

            # 6. Fingering telemetry endpoint
            r_fing = client.get(f"/api/projects/{proj.id}/takes/{take['id']}/fingering?hand_size=medium")
            self.assertEqual(r_fing.status_code, 200)
            self.assertEqual(r_fing.json()["fingering"]["algorithm"], "viterbi-biomechanical-hmm-v1")


if __name__ == "__main__":
    unittest.main()
