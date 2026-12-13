"""Tests for P0-04 COMMERCIAL_SAFE_MODE IP & licensing isolation."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from symusic import Note, Score, Tempo, Track

from cover_studio.app import create_app
from cover_studio.engine import ModelEntry


def _sample_midi_bytes() -> bytes:
    score = Score(ttype="second")
    score.tempos.append(Tempo(0.0, qpm=120.0, ttype="second"))
    track = Track(name="Piano", program=0, ttype="second")
    for idx, pitch in enumerate((60, 64, 67, 72)):
        track.notes.append(Note(idx * 0.5, 0.45, pitch, 82, "second"))
    score.tracks.append(track)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "sample.mid"
        score.dump_midi(str(path))
        return path.read_bytes()


class _MixedLicenseEngine:
    """Stub engine with both CC BY-NC upstream weights and a local commercial export."""

    tsumugi = Path("/fake/tsumugi")

    def __init__(self) -> None:
        self._models = [
            ModelEntry(
                id="hub:anime-song/tsumugi-piano-cover-v2",
                label="V2 (anime-song/tsumugi-piano-cover-v2)",
                kind="hub",
                spec="anime-song/tsumugi-piano-cover-v2",
            ),
            ModelEntry(
                id="export:pretrained/harmony-commercial-v1",
                label="Harmony Commercial v1",
                kind="export",
                spec="pretrained/harmony-commercial-v1",
            ),
        ]
        self._score_models = [
            ModelEntry(
                id="score:hub:anime-song/tsumugi-piano-cover-v2",
                label="V2 (anime-song/tsumugi-piano-cover-v2)",
                kind="hub",
                spec="anime-song/tsumugi-piano-cover-v2",
            ),
        ]

    def describe(self) -> dict:
        return {
            "models": [
                {"id": m.id, "label": m.label, "kind": m.kind, "spec": m.spec, "planner": None, "num_channels": None}
                for m in self._models
            ],
            "score_models": [
                {"id": m.id, "label": m.label, "kind": m.kind, "spec": m.spec, "planner": None, "num_channels": None}
                for m in self._score_models
            ],
            "loaded": None,
            "device": "cpu",
        }

    def entry(self, model_id: str | None) -> ModelEntry:
        if not model_id:
            return self._models[0]
        for m in self._models:
            if m.id == model_id:
                return m
        raise ValueError(f"Unknown model: {model_id}")

    def score_entry(self, model_id: str | None) -> ModelEntry:
        if not model_id:
            return self._score_models[0]
        for m in self._score_models:
            if m.id == model_id:
                return m
        raise ValueError(f"Unknown score model: {model_id}")

    def transcribe(self, *_args, **_kwargs) -> None:
        return None

    def generate(self, *_args, **_kwargs) -> None:
        return None

    def score(self, *_args, **_kwargs) -> int:
        return 4

    def train_style(self, *_args, **_kwargs) -> dict:
        return {"vector": [0.0]}

    def unload(self) -> None:
        return None


class CommercialSafeModeTests(unittest.TestCase):
    def test_default_research_prototype_mode_keeps_nc_and_youtube(self):
        env = {
            "COMMERCIAL_SAFE_MODE": "false",
            "USE_MODAL_GPU": "false",
            "COVER_STUDIO_REQUIRE_AUTH": "false",
        }
        with patch.dict(os.environ, env), tempfile.TemporaryDirectory() as tmp:
            with TestClient(create_app(Path(tmp), _MixedLicenseEngine())) as client:
                cfg = client.get("/api/config").json()
                self.assertFalse(cfg["commercial_safe_mode"])
                self.assertTrue(cfg["youtube_import_allowed"])
                self.assertTrue(cfg["tsumugi"])
                self.assertEqual(len(cfg["models"]), 2)
                self.assertEqual(len(cfg["score_models"]), 1)
                self.assertEqual(cfg["compliance"]["mode"], "research_prototype")

    def test_commercial_safe_mode_blocks_nc_weights_and_youtube_while_keeping_legal_workflows(self):
        env = {
            "COMMERCIAL_SAFE_MODE": "true",
            "USE_MODAL_GPU": "false",
            "COVER_STUDIO_REQUIRE_AUTH": "false",
        }
        midi_bytes = _sample_midi_bytes()
        with (
            patch.dict(os.environ, env),
            tempfile.TemporaryDirectory() as tmp,
            patch("cover_studio.jobs.Runner.submit"),
        ):
            with TestClient(create_app(Path(tmp), _MixedLicenseEngine())) as client:
                # 1. Config filters out CC BY-NC hub models and advertises compliance profile
                cfg = client.get("/api/config").json()
                self.assertTrue(cfg["commercial_safe_mode"])
                self.assertFalse(cfg["youtube_import_allowed"])
                self.assertFalse(cfg["tsumugi"])
                self.assertEqual([m["id"] for m in cfg["models"]], ["export:pretrained/harmony-commercial-v1"])
                self.assertEqual(cfg["score_models"], [])
                self.assertEqual(cfg["compliance"]["mode"], "commercial_safe")
                self.assertTrue(cfg["compliance"]["features"]["byo_midi_projects"])
                self.assertTrue(cfg["compliance"]["features"]["byo_audio_songscription"])
                self.assertFalse(cfg["compliance"]["features"]["audio_to_piano_nc"])

                # 2. YouTube import & audio-only NC transcription are blocked with 403
                yt_proj = client.post("/api/projects", data={"youtube": "https://youtu.be/dQw4w9WgXcQ"})
                self.assertEqual(yt_proj.status_code, 403)
                audio_proj = client.post(
                    "/api/projects",
                    files={"audio": ("song.mp3", b"ID3-fake-audio", "audio/mpeg")},
                )
                self.assertEqual(audio_proj.status_code, 403)

                # 3. BYO MIDI project + MIDI editor + Adaptive Difficulty + Instant Sheet Music all work (200)
                midi_proj = client.post(
                    "/api/projects",
                    data={"title": "Chopin Prelude"},
                    files={"midi": ("prelude.mid", midi_bytes, "audio/midi")},
                )
                self.assertEqual(midi_proj.status_code, 200, midi_proj.text)
                pid = midi_proj.json()["id"]

                # Re-running NC transcribe on a project is blocked
                self.assertEqual(client.post(f"/api/projects/{pid}/transcribe").status_code, 403)

                # Inline MIDI edit preview works
                edit_preview = client.post(
                    f"/api/projects/{pid}/midi-repair/preview",
                    json={"target": "source", "options": {}},
                )
                self.assertEqual(edit_preview.status_code, 200, edit_preview.text)

                # 4-level Adaptive Difficulty + Viterbi Auto-Fingering apply creates a Take
                arranged = client.post(
                    f"/api/projects/{pid}/adaptive-difficulty/apply",
                    json={"target": "source", "level": "beginner", "hand_size": "medium"},
                )
                self.assertEqual(arranged.status_code, 200, arranged.text)
                tid = arranged.json()["created_take_id"]

                # Instant CPU MusicXML sheet with fingering works (100% MIT)
                instant = client.post(
                    f"/api/projects/{pid}/takes/{tid}/instant-score",
                    json={"hand_size": "medium", "include_fingering": True},
                )
                self.assertEqual(instant.status_code, 200, instant.text)

                # 4. CC BY-NC cover generation, AI GPU score, and NC style training are blocked (403)
                nc_gen = client.post(
                    f"/api/projects/{pid}/takes",
                    json={"model": "hub:anime-song/tsumugi-piano-cover-v2", "count": 1},
                )
                self.assertEqual(nc_gen.status_code, 403)

                # Pluggable commercial local export model is ALLOWED (200)
                com_gen = client.post(
                    f"/api/projects/{pid}/takes",
                    json={"model": "export:pretrained/harmony-commercial-v1", "count": 1},
                )
                self.assertEqual(com_gen.status_code, 200, com_gen.text)

                nc_score = client.post(
                    f"/api/projects/{pid}/takes/{tid}/score",
                    json={"model": "score:hub:anime-song/tsumugi-piano-cover-v2"},
                )
                self.assertEqual(nc_score.status_code, 403)

                nc_style = client.post(
                    "/api/styles",
                    json={"name": "NC Style", "model": "hub:anime-song/tsumugi-piano-cover-v2"},
                )
                self.assertEqual(nc_style.status_code, 403)

                # 5. Songscription: YouTube blocked (403), BYO audio upload allowed (200, Apache-2.0 Qwen3-ASR)
                yt_ss = client.post("/api/songscriptions", data={"youtube": "https://youtu.be/dQw4w9WgXcQ"})
                self.assertEqual(yt_ss.status_code, 403)

                byo_ss = client.post(
                    "/api/songscriptions",
                    files={"audio": ("my_recording.wav", b"RIFF" + b"\x00" * 128, "audio/wav")},
                )
                self.assertEqual(byo_ss.status_code, 200, byo_ss.text)


if __name__ == "__main__":
    unittest.main()
