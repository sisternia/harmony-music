"""原曲のメタデータを写すときの丸めを確かめる。

原曲の tpq が 384 のような値だと、書き出してから写す (秒 -> tick が 2 回) やり方では
呼ぶたびに少しずつ音がずれていた。書き出す前にメタデータを入れて 1 回だけ書けば、
ずれは「1 回の丸め」で止まる。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import numpy as np
from symusic import KeySignature, Note, Score, Tempo, TextMeta, TimeSignature, Track

from piano_ar.tokenizer import KIND_NOTE, KIND_PEDAL_ON, PianoTokenizer
from piano_cover.metadata import apply_sheetsage_beats, copy_metadata, lyrics_of, score_for_cover
from piano_cover.source import ROW_A, ROW_ONSET, ROW_TYPE, TYPE_BEAT, load_source

FRAME_RATE = 100  # 10 ms


def write_source(path, tpq: int = 384):
    """テンポ・拍子・調・マーカー・歌詞つきの原曲を 1 つ作る"""
    score = Score(ttype="tick")
    score.tpq = tpq  # 0.5 系と 0.6 系で引数の名前が違うので、作ってから入れる
    track = Track(name="piano", program=0)
    for beat in range(8):
        track.notes.append(Note(beat * tpq, tpq // 2, 60 + beat, 90))
    score.tracks.append(track)
    score.tempos.append(Tempo(0, 120.0))
    score.tempos.append(Tempo(4 * tpq, 90.0))
    score.time_signatures.append(TimeSignature(0, 3, 4))
    score.key_signatures.append(KeySignature(0, 9, 1))  # A minor
    score.markers.append(TextMeta(0, "Intro"))
    score.markers.append(TextMeta(4 * tpq, "Chorus"))
    track.lyrics.append(TextMeta(0, "la"))
    track.lyrics.append(TextMeta(tpq, "li"))
    score.dump_midi(str(path))
    return score


def cover_events():
    """カバーのイベント (onset フレーム, 種類, pitch, 長さフレーム, velocity)"""
    rows = [
        [0, KIND_NOTE, 60, 50, 90],
        [25, KIND_NOTE, 64, 50, 88],  # 0.25 秒 (丸めが出やすい位置)
        [50, KIND_PEDAL_ON, 0, 0, 0],
        [123, KIND_NOTE, 67, 40, 85],
        [250, KIND_NOTE, 72, 40, 80],
    ]
    return np.asarray(rows, dtype=np.int64)


def jittery_annotation(seed: int = 0):
    """186 bpm・4/4、拍ごとに ±10 ms の推定の誤差、1 拍の弱起、最初の拍は 0.3 秒"""
    rng = np.random.default_rng(seed)
    beat = 60 / 186
    beats = 0.3 + np.arange(41) * beat + rng.uniform(-0.01, 0.01, 41)
    starts = beats[1::4]
    bars = [{"start": float(t), "beats": 4, "unit": 4, "meter": "4/4"} for t in starts]
    return {"beats": beats.tolist(), "downbeats": starts.tolist(), "bars": bars}


class MetadataPreservationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_score_for_cover_keeps_metadata_and_notes(self) -> None:
        source_path = self.tmp_path / "source.mid"
        write_source(source_path, tpq=384)
        tokenizer = PianoTokenizer()
        events = cover_events()

        source = Score(str(source_path)).to("second")
        out_path = self.tmp_path / "cover.mid"
        score_for_cover(tokenizer, events, source).dump_midi(str(out_path))

        out = Score(str(out_path)).to("second")
        self.assertEqual(len(out.tempos), 2)
        self.assertEqual([round(t.qpm) for t in out.tempos], [120, 90])
        self.assertEqual([(s.numerator, s.denominator) for s in out.time_signatures], [(3, 4)])
        self.assertEqual([(k.key, k.tonality) for k in out.key_signatures], [(9, 1)])
        self.assertEqual([m.text for m in out.markers], ["Intro", "Chorus"])
        self.assertEqual([text for _, text in lyrics_of(out)], ["la", "li"])

        notes = sorted((note.time, note.pitch) for track in out.tracks for note in track.notes)
        wanted = sorted(
            (onset / FRAME_RATE, pitch) for onset, kind, pitch, _, _ in events.tolist() if kind == KIND_NOTE
        )
        self.assertEqual([pitch for _, pitch in notes], [pitch for _, pitch in wanted])
        for (got, _), (expect, _) in zip(notes, wanted):
            self.assertLess(abs(got - expect), 0.002)

    def test_copy_metadata_writes_once_and_atomically(self) -> None:
        source_path = self.tmp_path / "source.mid"
        write_source(source_path, tpq=384)
        tokenizer = PianoTokenizer()
        plain = self.tmp_path / "cover.mid"
        tokenizer.events_to_midi(cover_events(), plain)
        before = sorted((n.time, n.pitch) for t in Score(str(plain)).to("second").tracks for n in t.notes)

        self.assertTrue(copy_metadata(source_path, plain))

        after_score = Score(str(plain)).to("second")
        self.assertEqual(len(after_score.tempos), 2)
        self.assertEqual([m.text for m in after_score.markers], ["Intro", "Chorus"])
        after = sorted((n.time, n.pitch) for t in after_score.tracks for n in t.notes)
        self.assertEqual([pitch for _, pitch in after], [pitch for _, pitch in before])
        for (got, _), (expect, _) in zip(after, before):
            self.assertLess(abs(got - expect), 0.002)
        self.assertEqual(list(self.tmp_path.glob("*.tmp")), [])

    def test_single_copy_drift_is_bounded(self) -> None:
        """1 回の書き直しで動く量は、tpq によらず 2 ms 未満に収まる"""
        for tpq in (96, 384, 480, 960):
            with self.subTest(tpq=tpq):
                sub = self.tmp_path / f"tpq_{tpq}"
                sub.mkdir(exist_ok=True)
                source_path = sub / "source.mid"
                write_source(source_path, tpq=tpq)
                tokenizer = PianoTokenizer()
                plain = sub / "cover.mid"
                tokenizer.events_to_midi(cover_events(), plain)
                before = sorted((n.time, n.pitch) for t in Score(str(plain)).to("second").tracks for n in t.notes)

                copy_metadata(source_path, plain)

                after = sorted((n.time, n.pitch) for t in Score(str(plain)).to("second").tracks for n in t.notes)
                drift = max(abs(a - b) for (a, _), (b, _) in zip(after, before))
                self.assertLess(drift, 0.002)

    def test_sheetsage_beats_one_tempo_per_bar(self) -> None:
        """テンポは小節ごとに 1 つで、小節の頭は SheetSage の小節の頭に、小節の中の拍は SheetSage の拍の近くに乗る"""
        annotation = jittery_annotation()
        source_path = self.tmp_path / "source.mid"
        write_source(source_path, tpq=480)
        before = sorted((n.time, n.pitch) for t in Score(str(source_path)).to("second").tracks for n in t.notes)

        self.assertTrue(apply_sheetsage_beats(source_path, annotation))

        score = Score(str(source_path)).to("second")
        qpm = [t.qpm for t in score.tempos]
        self.assertEqual(len(qpm), 1 + len(annotation["bars"]))
        self.assertLess(max(abs(q - 186) for q in qpm[1:]), 3.5)
        rows, _ = load_source(source_path, 1000)
        rows = rows[rows[:, ROW_TYPE] == TYPE_BEAT]
        midi_beats = rows[:, ROW_ONSET] / 1000
        midi_downbeats = rows[rows[:, ROW_A] == 1, ROW_ONSET] / 1000
        covered = midi_beats.max() + 1e-3
        self.assertGreater(covered, 3.0)
        for start in [t for t in annotation["downbeats"] if t < covered]:
            self.assertLess(np.abs(midi_downbeats - start).min(), 0.002)
        for t in [t for t in annotation["beats"] if t < covered]:
            self.assertLess(np.abs(midi_beats - t).min(), 0.02)
        self.assertLess(midi_beats.min(), 0.002)
        after = sorted((n.time, n.pitch) for t in score.tracks for n in t.notes)
        self.assertLess(max(abs(a - b) for (a, _), (b, _) in zip(after, before)), 0.002)


if __name__ == "__main__":
    unittest.main()
