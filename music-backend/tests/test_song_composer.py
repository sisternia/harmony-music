"""Tests for AI Song Composer (Qwen3.5 Lyrics + ACE-Step 1.5 Audio + Piano/Studio/R2 bridges)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from cover_studio.app import create_app
from cover_studio.song_composer import (
    build_composition_piano_midi,
    build_lyricist_messages,
    count_lyric_lines,
    generate_offline_draft_lyrics,
    normalize_key_label,
    normalize_lyrics_payload,
    parse_lyrics_to_sections,
)
from cover_studio.storage import MediaStorage, StorageConfig


def _make_jwt(user_id: int, email: str, role: str, secret: str) -> str:
    def _b64(obj: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj, separators=(",", ":")).encode()).rstrip(b"=").decode()

    head = _b64({"alg": "HS256", "typ": "JWT"})
    body = _b64(
        {
            "token_type": "access",
            "user_id": user_id,
            "email": email,
            "role": role,
            "exp": int(time.time()) + 3600,
        }
    )
    sig = base64.urlsafe_b64encode(
        hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
    ).rstrip(b"=").decode()
    return f"{head}.{body}.{sig}"


class SongComposerTests(unittest.TestCase):
    def _build_client(self, root: Path, secret: str = "song-composer-test-secret-key-32chars"):
        fake_engine = MagicMock()
        fake_engine.tsumugi = None
        fake_engine.describe.return_value = {
            "loaded": None,
            "device": "cpu",
            "models": [],
            "score_models": [],
        }
        app = create_app(root, fake_engine)
        client = TestClient(app)
        return app, client, secret

    def test_lyrics_follow_custom_order_even_with_repeated_or_missing_headers(self):
        tags = ["[Chorus]", "[Verse 2]", "[Chorus]", "[Outro]"]
        prompt = build_lyricist_messages(topic="Mưa", line_count=9, section_tags=tags)[1]["content"]
        example = json.loads(prompt[prompt.index("{\n"):])
        self.assertEqual([s["tag"] for s in example["sections"]], tags)
        self.assertEqual([len(s["lines"]) for s in example["sections"]], [3, 2, 2, 2])

        for payload in (
            {"lyrics_text": "\n".join(f"L{i}" for i in range(1, 10))},
            {"sections": [
                {"tag": "[Verse 2]", "lines": ["L4", "L5"]},
                {"tag": "[Chorus]", "lines": ["L1", "L2", "L3", "extra"]},
                {"tag": "[Outro]", "lines": ["L8", "L9"]},
                {"tag": "[Chorus]", "lines": ["L6", "L7"]},
            ]},
        ):
            result = normalize_lyrics_payload(
                payload, topic="Mưa", language="vi", target_lines=9, genre="ballad",
                mood="emotional", vocal_style="female_warm", instrumental=False, section_tags=tags,
            )
            blocks = parse_lyrics_to_sections(result["lyrics_text"])
            self.assertEqual(blocks, result["sections"])
            self.assertEqual([s["tag"] for s in blocks], tags)
            self.assertEqual([len(s["lines"]) for s in blocks], [3, 2, 2, 2])
            self.assertEqual([line for s in blocks for line in s["lines"]], [f"L{i}" for i in range(1, 10)])

    def test_lyrics_normalization_enforces_exact_line_count_and_key_format(self):
        self.assertEqual(normalize_key_label("a min"), "A minor")
        self.assertEqual(normalize_key_label("F#m"), "F# minor")
        self.assertEqual(normalize_key_label("Bb Major"), "Bb major")

        draft = generate_offline_draft_lyrics(
            topic="Mưa chiều Đà Lạt",
            language="vi",
            line_count=14,
            genre="ballad",
            mood="nostalgic",
            vocal_style="female_warm",
            instrumental=False,
        )
        self.assertEqual(draft["line_count"], 14)
        self.assertEqual(count_lyric_lines(draft["lyrics_text"]), 14)
        self.assertGreaterEqual(len(draft["sections"]), 2)

        # Oversized LLM response gets trimmed cleanly to exact target line count
        trimmed = normalize_lyrics_payload(
            {
                "title": "Test",
                "bpm": 84,
                "key_label": "Dm",
                "chords": ["Dm", "Bb", "F", "C"],
                "sections": [
                    {"tag": "[Verse 1]", "lines": ["L1", "L2", "L3", "L4", "L5"]},
                    {"tag": "[Chorus]", "lines": ["L6", "L7", "L8", "L9", "L10"]},
                ],
            },
            topic="Test",
            language="vi",
            target_lines=6,
            genre="ballad",
            mood="emotional",
            vocal_style="female_warm",
            instrumental=False,
        )
        self.assertEqual(trimmed["line_count"], 6)
        self.assertEqual(count_lyric_lines(trimmed["lyrics_text"]), 6)
        self.assertEqual(trimmed["key_label"], "D minor")

    def test_piano_guide_midi_and_r2_key_mapping(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_mid = root / ".compositions" / "cmp_abc123" / "piano_guide.mid"
            meta = build_composition_piano_midi(
                out_mid,
                bpm=88,
                key_label="G major",
                chords=["G", "D", "Em", "C"],
                duration_sec=32.0,
                genre="ballad",
                seed_text="cmp_abc123",
            )
            self.assertTrue(out_mid.is_file())
            self.assertGreater(meta["note_count"], 40)
            self.assertGreater(len(meta["beats"]), 20)
            self.assertGreater(len(meta["chords"]), 4)

            (out_mid.parent / "item.json").write_text(
                json.dumps({"owner_id": 7, "owner_email": "composer@example.com"}),
                encoding="utf-8",
            )
            storage = MediaStorage(
                root,
                config=StorageConfig(
                    backend="s3",
                    endpoint="https://r2.example.com",
                    bucket="harmony-bucket",
                    region="auto",
                    access_key_id="ak",
                    secret_access_key="sk",
                ),
            )
            self.assertEqual(
                storage.object_key_for(out_mid),
                "7 - composer/compositions/cmp_abc123/piano_guide.mid",
            )
            self.assertEqual(
                storage.prefix_for_dir(out_mid.parent),
                "7 - composer/compositions/cmp_abc123/",
            )

    def test_end_to_end_compose_lyrics_generate_song_piano_play_and_studio_bridge(self):
        secret = "song-composer-test-secret-key-32chars"
        env_patch = {
            "SECRET_KEY": secret,
            "COVER_STUDIO_REQUIRE_AUTH": "true",
            "USE_MODAL_GPU": "false",
            "LYRICS_LLM_PROVIDER": "mock",
            "COMMERCIAL_SAFE_MODE": "true",
            "STORAGE_BACKEND": "local",
        }
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, env_patch, clear=False):
            root = Path(tmp)
            app, client, _ = self._build_client(root, secret=secret)
            tok_alice = _make_jwt(101, "alice@harmony.test", "USER", secret)
            tok_bob = _make_jwt(202, "bob@harmony.test", "USER", secret)
            hdr_alice = {"Authorization": f"Bearer {tok_alice}"}
            hdr_bob = {"Authorization": f"Bearer {tok_bob}"}

            # 1. Presets endpoint available
            r_pre = client.get("/api/compositions/presets")
            self.assertEqual(r_pre.status_code, 200)
            pre = r_pre.json()
            self.assertEqual(pre["models"]["lyrics_model"], "Qwen/Qwen3-8B")
            self.assertIn("compose_song", pre["credit_pricing"]["duration_scaled_kinds"])

            # 2. Generate exact 12-line lyrics (1 credit)
            tags = ["[Verse 1]", "[Pre-Chorus]", "[Chorus]", "[Verse 2]", "[Bridge]", "[Outro]"]
            for invalid in (tags, ["[Verse 1]\n[Outro]"], ["Chorus"]):
                rejected = client.post(
                    "/api/compositions/lyrics", headers=hdr_alice,
                    json={"topic": "Mưa", "line_count": 4, "section_tags": invalid},
                )
                self.assertEqual(rejected.status_code, 400)
            r_lyr = client.post(
                "/api/compositions/lyrics",
                headers=hdr_alice,
                json={
                    "topic": "Chiều mưa Đà Lạt bên phím đàn piano",
                    "section_tags": tags,
                    "language": "vi",
                    "line_count": 12,
                    "genre": "ballad",
                    "mood": "nostalgic",
                    "vocal_style": "female_warm",
                    "instrumental": False,
                    "duration_sec": 60,
                },
            )
            self.assertEqual(r_lyr.status_code, 200, r_lyr.text)
            comp = r_lyr.json()["composition"]
            cid = comp["id"]
            self.assertEqual(comp["line_count"], 12)
            self.assertEqual(count_lyric_lines(comp["lyrics_text"]), 12)
            self.assertEqual([s["tag"] for s in comp["sections"]], tags)
            self.assertEqual([len(s["lines"]) for s in comp["sections"]], [2] * 6)

            # Wallet deducted 1 credit (50 -> 49)
            w1 = client.get("/api/usage/me", headers=hdr_alice).json()["wallet"]
            self.assertEqual(w1["credits_balance"], 49)

            # 3. Ownership isolation: Bob cannot read Alice's composition
            self.assertEqual(client.get(f"/api/compositions/{cid}", headers=hdr_bob).status_code, 403)

            # 4. Generate song audio via mocked Modal ACE-Step 1.5 worker
            fake_mp3 = b"ID3\x03\x00\x00\x00\x00\x00\x00" + b"\xff\xfb\x90\x00" * 64

            def _fake_modal_song(**kwargs):
                self.assertEqual(kwargs["lyrics"], comp["lyrics_text"])
                self.assertEqual(kwargs["vocal_language"], "vi")
                self.assertEqual(kwargs["duration_sec"], 60.0)
                return {
                    "audio_bytes": fake_mp3,
                    "audio_ext": ".mp3",
                    "duration_sec": 60.0,
                    "seed": 4242,
                    "bpm": 76,
                    "keyscale": "C major",
                    "model_id": "ACE-Step/Ace-Step1.5 (acestep-v15-turbo)",
                }

            with (
                patch("cover_studio.modal_client.is_modal_enabled", return_value=True),
                patch("cover_studio.modal_client.modal_generate_song", side_effect=_fake_modal_song),
            ):
                r_gen = client.post(
                    f"/api/compositions/{cid}/generate",
                    headers=hdr_alice,
                    json={"duration_sec": 60, "bpm": 76, "key_label": "C major"},
                )
                self.assertEqual(r_gen.status_code, 200, r_gen.text)
                job_id = r_gen.json()["job"]
                self.assertTrue(job_id)

                # Wait for embedded worker to finish
                deadline = time.monotonic() + 10.0
                final_comp = None
                while time.monotonic() < deadline:
                    cur = client.get(f"/api/compositions/{cid}", headers=hdr_alice).json()
                    if cur["state"] in ("done", "error", "cancelled"):
                        final_comp = cur
                        break
                    time.sleep(0.05)

            self.assertIsNotNone(final_comp)
            self.assertEqual(final_comp["state"], "done", final_comp)
            self.assertTrue(final_comp["has_audio"])
            self.assertTrue(final_comp["has_piano_midi"])
            self.assertEqual(final_comp["seed"], 4242)

            # Wallet deducted 4 credits for 60s compose_song (49 -> 45)
            w2 = client.get("/api/usage/me", headers=hdr_alice).json()["wallet"]
            self.assertEqual(w2["credits_balance"], 45)

            # 5. Audio streaming endpoint works
            r_aud = client.get(f"/api/compositions/{cid}/audio", headers=hdr_alice)
            self.assertEqual(r_aud.status_code, 200)
            self.assertEqual(r_aud.content, fake_mp3)

            # 6. Piano integration (`/play`): returns playable MIDI + Viterbi fingered MusicXML immediately!
            r_play = client.get(f"/api/compositions/{cid}/play?hand_size=small", headers=hdr_alice)
            self.assertEqual(r_play.status_code, 200, r_play.text)
            bundle = r_play.json()
            self.assertEqual(bundle["midi_source"], "piano_guide")
            self.assertGreater(len(bundle["cover"]["notes"]), 40)
            self.assertIn("<fingering", bundle["musicxml"] or "")

            # 7. Studio integration (`/send-to-studio`): works even in Commercial-Safe Mode with legal MIDI!
            r_stu = client.post(
                f"/api/compositions/{cid}/send-to-studio",
                headers=hdr_alice,
                json={"auto_transcribe": True},
            )
            self.assertEqual(r_stu.status_code, 200, r_stu.text)
            stu_data = r_stu.json()
            self.assertFalse(stu_data["reused"])
            pid = stu_data["project"]["id"]
            self.assertTrue(stu_data["project"]["source"] is not None)

            # Re-sending reuses existing linked Studio project idempotently
            r_stu2 = client.post(
                f"/api/compositions/{cid}/send-to-studio",
                headers=hdr_alice,
                json={"auto_transcribe": True},
            )
            self.assertEqual(r_stu2.status_code, 200)
            self.assertTrue(r_stu2.json()["reused"])
            self.assertEqual(r_stu2.json()["project"]["id"], pid)

            # 8. Piano `/play` automatically upgrades to `studio_source` once linked to Studio!
            r_play2 = client.get(f"/api/compositions/{cid}/play", headers=hdr_alice)
            self.assertEqual(r_play2.status_code, 200)
            self.assertEqual(r_play2.json()["midi_source"], "studio_source")

            # 9. Duration credit scaling check: 300s (5 min) costs 2x = 8 credits
            self.assertEqual(
                client.patch(f"/api/compositions/{cid}", headers=hdr_alice, json={"duration_sec": 300}).json()[
                    "song_credit_cost"
                ],
                8,
            )

            # 10. Delete composition cleans up cleanly
            self.assertEqual(client.delete(f"/api/compositions/{cid}", headers=hdr_alice).status_code, 204)
            self.assertEqual(client.get(f"/api/compositions/{cid}", headers=hdr_alice).status_code, 404)

    def test_async_modal_lyrics_job_and_symusic_free_import(self):
        import builtins
        import importlib
        import sys

        # Verify song_composer can be imported inside Modal lyrics_image where symusic is not installed
        real_import = builtins.__import__

        def _block_symusic(name, *args, **kwargs):
            if name == "symusic" or name.startswith("symusic."):
                raise ModuleNotFoundError("No module named 'symusic'")
            return real_import(name, *args, **kwargs)

        saved_mod = sys.modules.pop("cover_studio.song_composer", None)
        try:
            with patch.object(builtins, "__import__", side_effect=_block_symusic):
                mod = importlib.import_module("cover_studio.song_composer")
                msgs = mod.build_lyricist_messages(topic="Sakura", language="ja", line_count=8)
                self.assertEqual(len(msgs), 2)
        finally:
            if saved_mod is not None:
                sys.modules["cover_studio.song_composer"] = saved_mod

        # Verify async Modal compose_lyrics job runs non-blocking & returns exact lyrics
        secret = "song-composer-async-test-secret-32chars"
        env_patch = {
            "SECRET_KEY": secret,
            "COVER_STUDIO_REQUIRE_AUTH": "true",
            "USE_MODAL_GPU": "true",
            "LYRICS_LLM_PROVIDER": "modal",
            "STORAGE_BACKEND": "local",
        }
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, env_patch, clear=False):
            root = Path(tmp)
            app, client, _ = self._build_client(root, secret=secret)
            with client:
                tok = _make_jwt(303, "writer@harmony.test", "USER", secret)
                hdr = {"Authorization": f"Bearer {tok}"}

                tags = ["[Chorus]", "[Verse 1]", "[Bridge]", "[Chorus]"]
                draft = client.post(
                    "/api/compositions", headers=hdr,
                    json={"title": "Hoa anh đào", "lyrics_text": "[Verse 1]\n[Outro]"},
                ).json()

                def _fake_modal_lyrics(**kwargs):
                    self.assertEqual(kwargs["section_tags"], tags)
                    return generate_offline_draft_lyrics(
                        topic=kwargs["topic"],
                        section_tags=kwargs["section_tags"],
                        language=kwargs["language"],
                        line_count=kwargs["line_count"],
                        genre=kwargs["genre"],
                        mood=kwargs["mood"],
                        vocal_style=kwargs["vocal_style"],
                        instrumental=kwargs["instrumental"],
                    )

                with (
                    patch("cover_studio.routers.compositions.is_modal_enabled", return_value=True),
                    patch("cover_studio.modal_client.is_modal_enabled", return_value=True),
                    patch("cover_studio.modal_client.modal_generate_lyrics", side_effect=_fake_modal_lyrics),
                ):
                    r = client.post(
                        "/api/compositions/lyrics",
                        headers=hdr,
                        json={
                            "topic": "",
                            "composition_id": draft["id"],
                            "section_tags": tags,
                            "language": "ja",
                            "line_count": 16,
                            "genre": "anime",
                            "mood": "emotional",
                            "vocal_style": "female_warm",
                            "instrumental": False,
                            "duration_sec": 120,
                        },
                    )
                    self.assertEqual(r.status_code, 200, r.text)
                    body = r.json()
                    self.assertTrue(body["pending"])
                    cid = body["composition"]["id"]

                    deadline = time.monotonic() + 10.0
                    final_comp = None
                    while time.monotonic() < deadline:
                        cur = client.get(f"/api/compositions/{cid}", headers=hdr).json()
                        if cur["state"] != "writing_lyrics":
                            final_comp = cur
                            break
                        time.sleep(0.05)

                self.assertIsNotNone(final_comp)
                self.assertEqual(final_comp["state"], "draft", final_comp)
                self.assertEqual(final_comp["line_count"], 16)
                self.assertEqual(count_lyric_lines(final_comp["lyrics_text"]), 16)
                self.assertEqual([s["tag"] for s in parse_lyrics_to_sections(final_comp["lyrics_text"])], tags)


if __name__ == "__main__":
    unittest.main()
