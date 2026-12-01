"""Regression tests for Qwen singing recognition and preservation of overlapping ad-libs."""

from __future__ import annotations

import sys
import types
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from cover_studio.lyrics_reference import (
    build_search_queries,
    verify_reference_against_asr,
)
from cover_studio.lyrics_service import infer_segment_script_lang
from cover_studio.music_asr_engine import (
    DEFAULT_MODEL_ID,
    QWEN3_ASR_ID,
    QWEN3_ASR_REPO,
    Qwen3ASREngine,
    SONGSCRIPTION_MODEL_SPECS,
    _build_segment_record,
    _detect_song_language_consensus,
    _enforce_non_overlapping_same_stream,
    _group_words_into_lyric_lines,
    _has_foreign_script_drift,
    _infer_strong_script_lang,
    _infer_title_language_hint,
    _needs_orthography_crosscheck,
    _parse_qwen_raw_output,
    create_music_asr_engine,
    normalize_model_id,
    refine_segments_with_music_asr,
    run_music_asr_pipeline,
)


class QwenSongscriptionTests(unittest.TestCase):
    def make_engine(self, text="La la la doo-ba", language="Vietnamese"):
        engine = Qwen3ASREngine.__new__(Qwen3ASREngine)
        engine.repo_id = QWEN3_ASR_REPO
        engine.model_id = QWEN3_ASR_ID
        engine.model = MagicMock()
        engine.model._infer_asr.return_value = [f"language {language}<asr_text>{text}"]
        engine._aligner = None
        engine._alignment_unavailable = False
        engine._log = MagicMock()
        return engine

    def test_registry_defaults_to_qwen_and_upgrades_removed_models(self):
        self.assertEqual(DEFAULT_MODEL_ID, QWEN3_ASR_ID)
        self.assertEqual(normalize_model_id(QWEN3_ASR_ID), QWEN3_ASR_ID)
        self.assertEqual(normalize_model_id("gemini-songscription"), QWEN3_ASR_ID)
        self.assertEqual(normalize_model_id(None), QWEN3_ASR_ID)
        self.assertEqual(normalize_model_id("whisper-large-v3"), "whisper-large-v3")
        self.assertNotIn("gemini-songscription", {s["id"] for s in SONGSCRIPTION_MODEL_SPECS})
        self.assertIn(QWEN3_ASR_ID, {s["id"] for s in SONGSCRIPTION_MODEL_SPECS})
        with patch("cover_studio.music_asr_engine.Qwen3ASREngine") as qwen, patch(
            "cover_studio.music_asr_engine.WhisperLargeV3Engine"
        ) as whisper:
            self.assertIs(create_music_asr_engine(QWEN3_ASR_ID), qwen.return_value)
            whisper.assert_not_called()

    def test_missing_optional_runtime_reports_error_without_substituting_whisper(self):
        with patch.dict(sys.modules, {"qwen_asr": None}), patch(
            "cover_studio.music_asr_engine.WhisperLargeV3Engine"
        ) as whisper:
            with self.assertRaisesRegex(RuntimeError, "qwen-asr==0.0.6"):
                create_music_asr_engine(QWEN3_ASR_ID)
            whisper.assert_not_called()

    def test_transcribe_keeps_qwen_text_and_marks_whisper_alignment_provenance(self):
        engine = self.make_engine()
        audio = np.zeros(16000, dtype=np.float32)
        words = [{"word": "La", "start": 10.0, "end": 10.3, "timing_source": "forced_aligner"}]
        engine._aligner = MagicMock()
        engine._aligner.force_align_chunk.return_value = words
        result = engine.transcribe_chunk(audio, offset_sec=10.0, total_duration=20.0, language_iso="vi")
        self.assertEqual(result["text"], "La la la doo-ba")
        self.assertEqual(result["timing_source"], "forced_aligner")
        self.assertEqual(result["words"], words)
        self.assertEqual(engine.model._infer_asr.call_args.kwargs["languages"], ["Vietnamese"])
        self.assertEqual(engine.model._infer_asr.call_args.kwargs["contexts"], [""])
        engine.model.transcribe.assert_not_called()
        engine._aligner.transcribe_chunk.assert_not_called()
        self.assertEqual(engine._aligner.force_align_chunk.call_args.args[1], result["text"])
        self.assertEqual(engine._aligner.force_align_chunk.call_args.kwargs["offset_sec"], 10.0)

    def test_alignment_failure_retains_text_without_fabricated_word_timestamps(self):
        engine = self.make_engine()
        with patch("cover_studio.music_asr_engine.WhisperLargeV3Engine", side_effect=RuntimeError("unavailable")) as aligner:
            result = engine.transcribe_chunk(np.zeros(16000), offset_sec=2.0, total_duration=10.0)
            second = engine.transcribe_chunk(np.zeros(16000), offset_sec=4.0, total_duration=10.0)
        self.assertEqual(result["text"], "La la la doo-ba")
        self.assertEqual(result["words"], [])
        self.assertEqual(result["timing_source"], "asr_segment")
        self.assertEqual(second["text"], result["text"])
        self.assertEqual(aligner.call_count, 1)

    def test_auto_language_retains_mixed_language_output_and_skips_aligner_when_unneeded(self):
        engine = self.make_engine(language="Japanese,English")
        result = engine.transcribe_chunk(
            np.zeros(16000), offset_sec=0.0, total_duration=1.0, want_timestamps=False,
        )
        self.assertEqual(engine.model._infer_asr.call_args.kwargs["languages"], [None])
        self.assertEqual(result["language"], "ja")
        self.assertEqual(result["language_raw"], "Japanese,English")
        self.assertIsNone(engine._aligner)

    def test_raw_parser_and_inference_keep_long_repeated_vocables_and_scat(self):
        for phrase in ("la", "doo-ba-da"):
            text = " ".join([phrase] * 24)
            self.assertEqual(_parse_qwen_raw_output(f"language English<asr_text>{text}"), ("English", text))
            self.assertEqual(_parse_qwen_raw_output(text, "English"), ("English", text))
            engine = self.make_engine(text=text, language="English")
            result = engine.transcribe_chunk(
                np.zeros(16000), offset_sec=0.0, total_duration=1.0, want_timestamps=False,
            )
            self.assertEqual(result["text"], text)
            engine.model.transcribe.assert_not_called()

    def test_incompatible_raw_runtime_fails_without_using_destructive_sdk_parser(self):
        engine = self.make_engine()
        engine.model = types.SimpleNamespace(transcribe=MagicMock())
        with self.assertRaisesRegex(RuntimeError, "qwen-asr==0.0.6"):
            engine.transcribe_chunk(np.zeros(16000), offset_sec=0.0, total_duration=1.0)
        engine.model.transcribe.assert_not_called()

    def test_contained_adlib_preserves_both_performances_and_original_word_times(self):
        words = [{"word": "Lead", "start": 1.0, "end": 4.0}]
        lead = {"start": 1.0, "end": 4.0, "text": "Lead", "words": words}
        adlib = {"start": 2.0, "end": 3.0, "text": "Ooh", "event_type": "vocable", "is_adlib": True}
        later = {**adlib, "start": 4.0, "end": 5.0}
        result = _enforce_non_overlapping_same_stream([lead, adlib, later, dict(adlib)])
        self.assertEqual(len(result), 4)
        self.assertEqual(result[0]["words"], words)
        self.assertEqual((result[1]["start"], result[1]["end"]), (2.0, 3.0))
        self.assertEqual((result[2]["start"], result[2]["end"]), (2.0, 3.0))
        self.assertNotEqual(result[1]["stream_id"], result[2]["stream_id"])
        self.assertNotEqual(result[0].get("stream_id", "stream_a"), result[1]["stream_id"])
        self.assertEqual([item["text"] for item in result], ["Lead", "Ooh", "Ooh", "Ooh"])
        self.assertTrue(result[0]["overlap_group_id"])
        self.assertEqual(result[0]["overlap_group_id"], result[1]["overlap_group_id"])
        self.assertEqual(lead["words"], words)

    @patch("cover_studio.vocal_recovery.recover_vocals_with_asr", return_value=([], {"status": "ok"}))
    def test_pipeline_dispatch_and_forced_alignment_provenance(self, _recover):
        engine = self.make_engine(text="Hello there", language="English")
        engine._aligner = MagicMock()
        engine._aligner.force_align_chunk.return_value = [
            {"word": "Hello", "start": 0.0, "end": 0.45, "timing_source": "forced_aligner"},
            {"word": " there", "start": 0.45, "end": 1.0, "timing_source": "forced_aligner"},
        ]
        audio = np.ones(16000, dtype=np.float32) * 0.1
        with patch("cover_studio.music_asr_engine.create_music_asr_engine", return_value=engine) as factory:
            result = run_music_asr_pipeline(
                asr_audio=audio, duration=1.0, vocal_isolated=False,
                rms_env=np.ones(20) * 0.1, vocal_floor=0.005,
                requested_lang="en", model_id=QWEN3_ASR_ID,
                progress=lambda *_: None, should_stop=lambda: False, log=lambda _: None,
            )
        factory.assert_called_once_with(QWEN3_ASR_ID, log=unittest.mock.ANY)
        self.assertEqual(result["diagnostics"]["config"]["asr_repo"], QWEN3_ASR_REPO)
        self.assertEqual(result["diagnostics"]["recognition_engine"], QWEN3_ASR_REPO)
        self.assertEqual(result["diagnostics"]["word_alignment"], "whisper-large-v3-dtw")
        self.assertEqual(result["raw_segments"][0]["timing_source"], "forced_aligner")
        self.assertEqual(result["raw_segments"][0]["text"], "Hello there")

    @patch("cover_studio.vocal_recovery.recover_vocals_with_asr", return_value=([], {"status": "ok"}))
    def test_reference_replacement_keeps_audio_recognized_vocables(self, _recover):
        engine = self.make_engine(text="Ooh", language="English")
        engine._aligner = MagicMock()
        engine._aligner.force_align_chunk.return_value = [
            {"word": "Ooh", "start": 0.2, "end": 0.8, "timing_source": "forced_aligner"},
        ]
        reference = {
            "source": "test", "track_name": "Song", "artist_name": "Artist",
            "match_score": 1.0, "time_offset": 0.0,
            "synced_lines": [{"start": 0.0, "text": "Main lyric"}] * 4,
        }
        with patch("cover_studio.music_asr_engine.create_music_asr_engine", return_value=engine), patch(
            "cover_studio.lyrics_reference.find_verified_reference_lyrics", return_value=reference,
        ), patch(
            "cover_studio.music_asr_engine.align_reference_lines_with_whisper",
            return_value=[{"start": 0.0, "end": 1.0, "text": "Main lyric", "words": []}],
        ):
            result = run_music_asr_pipeline(
                asr_audio=np.ones(16000, dtype=np.float32) * 0.1, duration=1.0,
                vocal_isolated=False, rms_env=np.ones(20) * 0.1, vocal_floor=0.005,
                requested_lang="en", model_id=QWEN3_ASR_ID, track_title="Song",
                progress=lambda *_: None, should_stop=lambda: False, log=lambda _: None,
            )
        self.assertEqual({s["text"] for s in result["raw_segments"]}, {"Ooh", "Main lyric"})
        self.assertEqual(result["raw_segments"][0]["start"], 0.0)
        self.assertNotEqual(
            result["raw_segments"][0].get("stream_id", "stream_a"),
            result["raw_segments"][1]["stream_id"],
        )

    @patch("cover_studio.vocal_recovery.recover_vocals_with_asr", return_value=([], {"status": "ok"}))
    def test_quiet_recognized_line_is_flagged_instead_of_deleted(self, _recover):
        engine = self.make_engine(text="Hello there", language="English")
        engine._aligner = MagicMock()
        engine._aligner.force_align_chunk.return_value = [
            {"word": "Hello", "start": 0.0, "end": 0.4, "timing_source": "forced_aligner"},
            {"word": " there", "start": 0.4, "end": 0.9, "timing_source": "forced_aligner"},
        ]
        with patch("cover_studio.music_asr_engine.create_music_asr_engine", return_value=engine), patch(
            "cover_studio.lyrics_service._extract_vocal_regions", return_value=[(0.0, 1.0)],
        ):
            result = run_music_asr_pipeline(
                asr_audio=np.ones(16000, dtype=np.float32) * 0.001, duration=1.0,
                vocal_isolated=True, rms_env=np.zeros(20), vocal_floor=0.005,
                requested_lang="en", model_id=QWEN3_ASR_ID,
                progress=lambda *_: None, should_stop=lambda: False, log=lambda _: None,
            )
        self.assertEqual(result["raw_segments"][0]["text"], "Hello there")
        self.assertEqual(result["raw_segments"][0]["review_status"], "needs_review")

    def test_recovery_runs_once_on_loaded_engine_and_receives_both_audio_sources(self):
        engine = self.make_engine(text="Main lyric", language="English")
        engine.close = MagicMock(wraps=engine.close)
        engine.force_align_chunk = MagicMock(return_value=[])
        vocal = np.ones(16000, dtype=np.float32) * 0.05
        mix = np.ones(16000, dtype=np.float32) * 0.1
        progress_events = []

        def recover(**kwargs):
            self.assertIs(kwargs["asr"], engine)
            self.assertIsNotNone(engine.model)
            engine.close.assert_not_called()
            self.assertIs(kwargs["full_vocal_16k"], vocal)
            self.assertIs(kwargs["original_audio"], mix)
            return ([{
                "start": 0.2, "end": 0.8, "text": "Ooh", "event_type": "vocable",
                "is_adlib": True, "vocal_role": "backing", "words": [],
            }], {"status": "ok", "recovered_count": 1})

        with patch("cover_studio.music_asr_engine.create_music_asr_engine", return_value=engine) as factory, patch(
            "cover_studio.vocal_recovery.recover_vocals_with_asr", side_effect=recover,
        ) as recovery:
            result = run_music_asr_pipeline(
                asr_audio=mix, pure_vocal_audio=vocal, original_audio=mix,
                duration=1.0, vocal_isolated=True, rms_env=np.ones(20) * 0.05, vocal_floor=0.005,
                requested_lang="en", model_id=QWEN3_ASR_ID,
                progress=lambda p, stage: progress_events.append((p, stage)),
                should_stop=lambda: False, log=lambda _: None,
            )
        factory.assert_called_once()
        recovery.assert_called_once()
        engine.close.assert_called_once()
        self.assertEqual(result["diagnostics"]["adlib_recovery"]["recovered_count"], 1)
        self.assertEqual({s["text"] for s in result["raw_segments"]}, {"Main lyric", "Ooh"})
        self.assertIn((0.78, "reviewing_vocals"), progress_events)
        self.assertEqual([p for p, _ in progress_events], sorted(p for p, _ in progress_events))

    @patch("cover_studio.vocal_recovery.recover_vocals_with_asr", return_value=([], {"status": "ok"}))
    def test_runaway_vocalise_loop_splits_chunk_and_recovers_real_lyrics(self, _recover):
        engine = self.make_engine(text="unused", language="English")
        engine.force_align_chunk = MagicMock(return_value=[])
        # First call on full 20s chunk hits Qwen runaway "ah ah ah..." loop; split sub-chunks recover cleanly
        loop_raw = "language English<asr_text>On wide horizons, " + " ".join(["ah"] * 180)
        engine.model._infer_asr.side_effect = [
            [loop_raw],
            ["language English<asr_text>On wide horizons we fly."],
            ["language English<asr_text>Chasing the dawn ahead."],
            ["language English<asr_text>Waiting for tomorrow."],
        ]
        audio = np.ones(16000 * 20, dtype=np.float32) * 0.1
        rms_env = np.ones(400, dtype=np.float32) * 0.1
        rms_env[130:140] = 0.004  # valley near 6.5s
        rms_env[265:275] = 0.004  # valley near 13.5s
        with patch("cover_studio.music_asr_engine.create_music_asr_engine", return_value=engine), patch(
            "cover_studio.lyrics_service._extract_vocal_regions", return_value=[(0.0, 20.0)],
        ):
            result = run_music_asr_pipeline(
                asr_audio=audio, duration=20.0, vocal_isolated=True,
                rms_env=rms_env, vocal_floor=0.005,
                requested_lang="en", model_id=QWEN3_ASR_ID,
                progress=lambda *_: None, should_stop=lambda: False, log=lambda _: None,
            )
        texts = [s["text"] for s in result["raw_segments"]]
        self.assertEqual(texts, ["On wide horizons we fly.", "Chasing the dawn ahead.", "Waiting for tomorrow."])
        self.assertTrue(all("ah ah ah" not in t for t in texts))

    @patch("cover_studio.vocal_recovery.recover_vocals_with_asr", return_value=([], {"status": "ok"}))
    def test_short_chunk_runaway_tail_trims_cleanly_instead_of_spamming(self, _recover):
        engine = self.make_engine(text="On wide horizons, " + " ".join(["ah"] * 90), language="English")
        engine.force_align_chunk = MagicMock(return_value=[])
        audio = np.ones(16000 * 5, dtype=np.float32) * 0.1
        with patch("cover_studio.music_asr_engine.create_music_asr_engine", return_value=engine), patch(
            "cover_studio.lyrics_service._extract_vocal_regions", return_value=[(0.0, 5.0)],
        ):
            result = run_music_asr_pipeline(
                asr_audio=audio, duration=5.0, vocal_isolated=True,
                rms_env=np.ones(100, dtype=np.float32) * 0.1, vocal_floor=0.005,
                requested_lang="en", model_id=QWEN3_ASR_ID,
                progress=lambda *_: None, should_stop=lambda: False, log=lambda _: None,
            )
        self.assertEqual(len(result["raw_segments"]), 1)
        seg = result["raw_segments"][0]
        self.assertEqual(seg["text"], "On wide horizons")
        self.assertEqual(seg["event_type"], "lyric")
        self.assertEqual(seg["review_status"], "needs_review")
        self.assertIn("asr_repetition_loop_trimmed", seg["review_reasons"])

    @patch("cover_studio.vocal_recovery.recover_vocals_with_asr")
    def test_alignment_mode_does_not_add_recovery_vocals_to_user_lyrics(self, recover):
        engine = self.make_engine(text="Main lyric", language="English")
        engine.force_align_chunk = MagicMock(return_value=[])
        with patch("cover_studio.music_asr_engine.create_music_asr_engine", return_value=engine):
            run_music_asr_pipeline(
                asr_audio=np.ones(16000, dtype=np.float32) * 0.1,
                duration=1.0, vocal_isolated=False, rms_env=np.ones(20) * 0.1, vocal_floor=0.005,
                requested_lang="en", model_id=QWEN3_ASR_ID, mode="align",
                progress=lambda *_: None, should_stop=lambda: False, log=lambda _: None,
            )
        recover.assert_not_called()

    def test_script_lang_overrides_wrong_qwen_english_tag_on_japanese_kana(self):
        engine = self.make_engine(text="世界を冷たい熱が包む", language="English")
        result = engine.transcribe_chunk(
            np.ones(16000, dtype=np.float32) * 0.1,
            offset_sec=0.0, total_duration=4.0, want_timestamps=False,
        )
        self.assertEqual(result["language"], "ja")
        self.assertEqual(_infer_strong_script_lang("世界を冷たい熱", "en"), "ja")
        rec = _build_segment_record(
            start=1.0, end=3.0, text="世界を冷たい熱", text_raw="世界を冷たい熱",
            stream_id="stream_a", primary_lang="en", chunk_lang="en",
            source_variant="vocal_stem", words=[], timing_source="asr_segment",
        )
        self.assertEqual(rec["language"], "ja")
        self.assertEqual(rec["lang"], "ja")

    def test_foreign_script_drift_detector_rules(self):
        self.assertTrue(_has_foreign_script_drift("I love you 爱", "en"))
        self.assertTrue(_has_foreign_script_drift("我们一起唱", "en"))
        self.assertFalse(_has_foreign_script_drift("I love you tonight", "en"))
        self.assertTrue(_has_foreign_script_drift("我们一起唱歌吧", "ja"))
        self.assertFalse(_has_foreign_script_drift("大丈夫", "ja"))
        self.assertFalse(_has_foreign_script_drift("世界を冷たい熱", "ja"))
        self.assertTrue(_has_foreign_script_drift("사랑해요", "ja"))
        self.assertTrue(_has_foreign_script_drift("世界を冷たい", "zh"))

    @patch("cover_studio.vocal_recovery.recover_vocals_with_asr", return_value=([], {"status": "ok"}))
    def test_auto_mode_locks_dominant_japanese_language_across_song(self, _recover):
        engine = self.make_engine(text="世界を冷たい熱が包む", language="Japanese")
        qwen_model = engine.model
        engine._aligner = MagicMock()
        engine._aligner.detect_language_safe.side_effect = ["en", "ja", "ja", "ja", "ja"]
        engine._aligner.force_align_chunk.return_value = []
        audio = np.ones(16000 * 25, dtype=np.float32) * 0.1
        regions = [(0.0, 4.0), (5.0, 9.0), (10.0, 14.0), (15.0, 19.0), (20.0, 24.0)]
        with patch("cover_studio.music_asr_engine.create_music_asr_engine", return_value=engine), patch(
            "cover_studio.lyrics_service._extract_vocal_regions", return_value=regions,
        ):
            result = run_music_asr_pipeline(
                asr_audio=audio, duration=25.0, vocal_isolated=True,
                rms_env=np.ones(500, dtype=np.float32) * 0.1, vocal_floor=0.005,
                requested_lang="auto", model_id=QWEN3_ASR_ID,
                track_title="【sajou no hana】「メモセピア」（Music Video）",
                progress=lambda *_: None, should_stop=lambda: False, log=lambda _: None,
            )
        self.assertEqual(result["language"], "ja")
        self.assertEqual(result["diagnostics"]["config"]["language_consensus"]["locked_decode_lang"], "ja")
        # Every Qwen decoding call must be locked to ["Japanese"], never unconstrained [None]
        for call in qwen_model._infer_asr.call_args_list:
            self.assertEqual(call.kwargs["languages"], ["Japanese"])
        self.assertTrue(all(seg["language"] == "ja" for seg in result["raw_segments"]))

    def test_balanced_multilingual_consensus_keeps_decode_unlocked(self):
        fake_asr = MagicMock()
        fake_asr.detect_language_acoustic.side_effect = ["en", "ja", "en", "ja"]
        chunks = [
            (i, float(i * 4), float(i * 4 + 3.5), np.ones(16000 * 3, dtype=np.float32) * 0.1)
            for i in range(4)
        ]
        dom, share, locked, _probs = _detect_song_language_consensus(
            asr=fake_asr, valid_chunks=chunks, track_title="Bilingual Duet",
        )
        self.assertIn(dom, ("en", "ja"))
        self.assertAlmostEqual(share, 0.5, places=2)
        self.assertIsNone(locked)

    @patch("cover_studio.vocal_recovery.recover_vocals_with_asr", return_value=([], {"status": "ok"}))
    def test_english_song_chinese_drift_heals_via_whisper_fallback(self, _recover):
        engine = self.make_engine(text="我们一起唱 tonight", language="English")
        aligner = MagicMock()
        engine._aligner = aligner
        aligner.detect_language_safe.return_value = "en"
        aligner.force_align_chunk.return_value = []
        aligner.transcribe_chunk.return_value = {
            "text": "We will sing together tonight",
            "language": "en",
            "words": [
                {"word": "We", "start": 0.2, "end": 0.5, "timing_source": "asr_word"},
                {"word": " will", "start": 0.5, "end": 0.8, "timing_source": "asr_word"},
                {"word": " sing", "start": 0.8, "end": 1.2, "timing_source": "asr_word"},
                {"word": " together", "start": 1.2, "end": 1.7, "timing_source": "asr_word"},
                {"word": " tonight", "start": 1.7, "end": 2.3, "timing_source": "asr_word"},
            ],
            "timing_source": "asr_word",
        }
        audio = np.ones(16000 * 3, dtype=np.float32) * 0.1
        with patch("cover_studio.music_asr_engine.create_music_asr_engine", return_value=engine), patch(
            "cover_studio.lyrics_service._extract_vocal_regions", return_value=[(0.0, 3.0)],
        ):
            result = run_music_asr_pipeline(
                asr_audio=audio, duration=3.0, vocal_isolated=True,
                rms_env=np.ones(60, dtype=np.float32) * 0.1, vocal_floor=0.005,
                requested_lang="auto", model_id=QWEN3_ASR_ID,
                progress=lambda *_: None, should_stop=lambda: False, log=lambda _: None,
            )
        self.assertEqual(result["language"], "en")
        self.assertEqual(result["raw_segments"][0]["text"], "We will sing together tonight")
        aligner.transcribe_chunk.assert_called_once()

    @patch("cover_studio.vocal_recovery.recover_vocals_with_asr", return_value=([], {"status": "ok"}))
    def test_japanese_song_english_hallucination_heals_while_real_english_hook_stays(self, _recover):
        engine = self.make_engine(text="unused", language="Japanese")
        engine.model._infer_asr.side_effect = [
            ["language English<asr_text>I'm tired."],
            ["language English<asr_text>Don't say lazy tonight"],
        ]
        aligner = MagicMock()
        engine._aligner = aligner
        # First chunk is acoustically Japanese (hallucination); second chunk is genuinely sung English hook
        aligner.detect_language_safe.side_effect = ["ja", "en"]
        aligner.force_align_chunk.return_value = []
        aligner.transcribe_chunk.return_value = {
            "text": "もう疲れたよ",
            "language": "ja",
            "words": [],
            "timing_source": "asr_segment",
        }
        audio = np.ones(16000 * 8, dtype=np.float32) * 0.1
        with patch("cover_studio.music_asr_engine.create_music_asr_engine", return_value=engine), patch(
            "cover_studio.lyrics_service._extract_vocal_regions", return_value=[(0.0, 3.5), (4.0, 7.5)],
        ):
            result = run_music_asr_pipeline(
                asr_audio=audio, duration=8.0, vocal_isolated=True,
                rms_env=np.ones(160, dtype=np.float32) * 0.1, vocal_floor=0.005,
                requested_lang="ja", model_id=QWEN3_ASR_ID,
                progress=lambda *_: None, should_stop=lambda: False, log=lambda _: None,
            )
        texts = [s["text"] for s in result["raw_segments"]]
        self.assertEqual(texts, ["もう疲れたよ", "Don't say lazy tonight"])
        self.assertEqual(result["raw_segments"][0]["language"], "ja")
        self.assertEqual(result["raw_segments"][1]["language"], "en")
        aligner.transcribe_chunk.assert_called_once()

    def test_refine_segments_uses_song_script_consensus_over_corrupt_en_tag(self):
        engine = self.make_engine(text="その体を振り払って", language="English")
        qwen_model = engine.model
        engine._aligner = MagicMock()
        engine._aligner.force_align_chunk.return_value = []
        segments = [
            {"id": 1, "start": 0.0, "end": 2.0, "text": "世界を冷たい熱", "language": "en", "lang": "en"},
            {"id": 2, "start": 2.0, "end": 4.0, "text": "登るのにはこのままじゃ", "language": "en", "lang": "en"},
            {"id": 3, "start": 4.0, "end": 6.0, "text": "Let go, I'm tired.", "language": "en", "lang": "en", "review_status": "needs_review"},
        ]
        audio = np.ones(16000 * 6, dtype=np.float32) * 0.1
        with patch("cover_studio.music_asr_engine.create_music_asr_engine", return_value=engine):
            updated, _results = refine_segments_with_music_asr(
                segments=segments, target_indices=[2], pure_vocal=audio, crisp_blend=audio,
                duration=6.0, has_vocal_stem=False, decode_lang=None, model_id=QWEN3_ASR_ID,
            )
        self.assertEqual(qwen_model._infer_asr.call_args.kwargs["languages"], ["Japanese"])
        self.assertEqual(updated[2]["text"], "その体を振り払って")
        self.assertEqual(updated[2]["language"], "ja")

    def test_universal_script_detection_handles_kanji_and_all_world_scripts(self):
        # Pure Japanese-exclusive Kanji (no Hiragana/Katakana) must resolve to Japanese, not Chinese
        self.assertEqual(infer_segment_script_lang("千本桜", "en"), "ja")
        self.assertEqual(_infer_strong_script_lang("千本桜", "en"), "ja")
        self.assertEqual(_infer_title_language_hint("千本桜"), "ja")
        # Shared Kanji preserves Japanese song context instead of flipping to Chinese
        self.assertEqual(infer_segment_script_lang("水平線", "ja"), "ja")
        self.assertEqual(infer_segment_script_lang("大丈夫", "ja"), "ja")
        # Simplified-Chinese-only Hanzi mixed with Hiragana ("选择が固まった") is caught as JA drift!
        self.assertTrue(_has_foreign_script_drift("选择が固まった", "ja"))
        self.assertFalse(_has_foreign_script_drift("選択が固まった", "ja"))
        # Other world scripts (Thai, Cyrillic, Arabic, Hindi, Greek, Korean, NFD Vietnamese/Japanese)
        self.assertEqual(infer_segment_script_lang("รักเธอเสมอ", "en"), "th")
        self.assertEqual(infer_segment_script_lang("Привет мир", "en"), "ru")
        self.assertEqual(infer_segment_script_lang("أحبك كثيرا", "en"), "ar")
        self.assertEqual(infer_segment_script_lang("दिल से प्यार", "en"), "hi")
        self.assertEqual(infer_segment_script_lang("Αγάπη μου", "en"), "el")
        self.assertEqual(infer_segment_script_lang("사랑해요", "en"), "ko")
        # NFD-decomposed Vietnamese and Japanese titles/lines normalize cleanly
        self.assertEqual(infer_segment_script_lang("ngu\u031bo\u031b\u0300i o\u031bi", "en"), "vi")
        self.assertEqual(_infer_title_language_hint("【sajou no hana】「メモセヒ\u309aア」（Music Video）"), "ja")

    def test_reference_queries_normalize_nfd_and_verify_kanji_against_hiragana_and_diacritics(self):
        # NFD decomposed Japanese YouTube title -> NFC queries with extracted artist
        nfd_title = "【sajou no hana】「メモセヒ\u309aア」（Music Video）"
        queries = build_search_queries(nfd_title)
        self.assertIn("メモセピア sajou no hana", queries)
        self.assertIn("メモセピア", queries)
        # Vietnamese pipe-separated MV title
        vi_queries = build_search_queries("SƠN TÙNG M-TP | CHÚNG TA CỦA HIỆN TẠI | OFFICIAL MUSIC VIDEO")
        self.assertTrue(any("CHÚNG TA CỦA HIỆN TẠI" in q and "SƠN TÙNG M-TP" in q for q in vi_queries))

        # Pure-Hiragana ASR must verify against Kanji official lyrics via phonetic reading matching
        kanji_ref = "ぱっとこぼした種は さっと紛れた\n染み付いた色を辿り 見守ろう\nこの掌に戻ってきた"
        hira_asr = "ぱっとこぼしたたねは さっとまぎれた しみついたいろをたどり みまもろう このてのひらにもどってきた"
        ok_ja, score_ja = verify_reference_against_asr(kanji_ref, hira_asr)
        self.assertTrue(ok_ja)
        self.assertGreater(score_ja, 0.70)

        # Unrelated Japanese lyrics must still be strictly rejected
        wrong_ja = "残酷な天使のように少年よ神話になれ蒼い風がいま胸のドアを叩いても"
        ok_wrong_ja, _ = verify_reference_against_asr(wrong_ja, hira_asr)
        self.assertFalse(ok_wrong_ja)

        # Toneless Vietnamese ASR must verify against properly accented Vietnamese lyrics
        vi_ref = "Chúng ta của hiện tại điều anh luôn giữ kín trong tim mãi không phai"
        vi_asr = "chung ta cua hien tai dieu anh luon giu kin trong tim mai khong phai"
        ok_vi, score_vi = verify_reference_against_asr(vi_ref, vi_asr)
        self.assertTrue(ok_vi)
        self.assertGreater(score_vi, 0.70)

    @patch("cover_studio.vocal_recovery.recover_vocals_with_asr", return_value=([], {"status": "ok"}))
    def test_pure_hiragana_japanese_and_toneless_vietnamese_upgrade_via_whisper_orthography_crosscheck(self, _recover):
        # 1. Japanese: Qwen produces pure Hiragana -> Whisper cross-check recovers Kanji
        self.assertTrue(_needs_orthography_crosscheck("あっとこぼしたためばさっとまぎれた。", "ja"))
        self.assertFalse(_needs_orthography_crosscheck("ぱっとこぼした種はさっと紛れた。", "ja"))
        engine_ja = self.make_engine(text="あっとこぼしたためばさっとまぎれた。", language="Japanese")
        aligner_ja = MagicMock()
        engine_ja._aligner = aligner_ja
        aligner_ja.detect_language_safe.return_value = "ja"
        aligner_ja.force_align_chunk.return_value = []
        aligner_ja.transcribe_chunk.return_value = {
            "text": "ぱっとこぼした種はさっと紛れた。",
            "language": "ja",
            "words": [],
            "timing_source": "asr_segment",
        }
        audio = np.ones(16000 * 4, dtype=np.float32) * 0.1
        with patch("cover_studio.music_asr_engine.create_music_asr_engine", return_value=engine_ja), patch(
            "cover_studio.lyrics_service._extract_vocal_regions", return_value=[(0.0, 4.0)],
        ):
            res_ja = run_music_asr_pipeline(
                asr_audio=audio, duration=4.0, vocal_isolated=True,
                rms_env=np.ones(80, dtype=np.float32) * 0.1, vocal_floor=0.005,
                requested_lang="ja", model_id=QWEN3_ASR_ID,
                progress=lambda *_: None, should_stop=lambda: False, log=lambda _: None,
            )
        self.assertEqual(res_ja["raw_segments"][0]["text"], "ぱっとこぼした種はさっと紛れた。")
        self.assertTrue(
            any(c["stage"] == "orthography_crosscheck" for c in res_ja["diagnostics"]["dropped_or_modified"])
        )

        # 2. Vietnamese: Qwen drops diacritics -> Whisper cross-check recovers proper accented Vietnamese
        self.assertTrue(_needs_orthography_crosscheck("cho em mot ngay mai binh yen", "vi"))
        self.assertFalse(_needs_orthography_crosscheck("Chờ em một ngày mai bình yên", "vi"))
        engine_vi = self.make_engine(text="cho em mot ngay mai binh yen", language="Vietnamese")
        aligner_vi = MagicMock()
        engine_vi._aligner = aligner_vi
        aligner_vi.detect_language_safe.return_value = "vi"
        aligner_vi.force_align_chunk.return_value = []
        aligner_vi.transcribe_chunk.return_value = {
            "text": "Chờ em một ngày mai bình yên",
            "language": "vi",
            "words": [],
            "timing_source": "asr_segment",
        }
        with patch("cover_studio.music_asr_engine.create_music_asr_engine", return_value=engine_vi), patch(
            "cover_studio.lyrics_service._extract_vocal_regions", return_value=[(0.0, 4.0)],
        ):
            res_vi = run_music_asr_pipeline(
                asr_audio=audio, duration=4.0, vocal_isolated=True,
                rms_env=np.ones(80, dtype=np.float32) * 0.1, vocal_floor=0.005,
                requested_lang="vi", model_id=QWEN3_ASR_ID,
                progress=lambda *_: None, should_stop=lambda: False, log=lambda _: None,
            )
        self.assertEqual(res_vi["raw_segments"][0]["text"], "Chờ em một ngày mai bình yên")
        self.assertEqual(res_vi["raw_segments"][0]["language"], "vi")

    def test_cjk_line_grouping_avoids_kanji_okurigana_mid_word_splits(self):
        # Simulate Whisper per-char tokens for a long Japanese line with a natural comma break
        # "膨れた思い出が先を閉ざしていく、その体を振り払って遠くまで"
        text = "膨れた思い出が先を閉ざしていく、その体を振り払って遠くまで"
        words = [
            {"word": ch, "start": round(i * 0.22, 2), "end": round((i + 1) * 0.22, 2)}
            for i, ch in enumerate(text)
        ]
        lines = _group_words_into_lyric_lines(words, text, 0.0, len(text) * 0.22)
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0][0], "膨れた思い出が先を閉ざしていく")
        self.assertEqual(lines[1][0], "その体を振り払って遠くまで")


if __name__ == "__main__":
    unittest.main()
