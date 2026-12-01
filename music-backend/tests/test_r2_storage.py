"""Unit tests for Cloudflare R2 / S3 MediaStorage and FastAPI Presigned URL integration."""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps"))

from fastapi.testclient import TestClient

from cover_studio.app import create_app
from cover_studio.auth_guard import encode_hs256_jwt
from cover_studio.engine import Engine
from cover_studio.storage import MediaStorage, StorageConfig, format_owner_folder


class _DummyEngine(Engine):
    def __init__(self) -> None:
        super().__init__(models=[], device="cpu", tsumugi=None)


class _FakeS3Client:
    """In-memory S3/R2 double matching boto3 client signatures used by MediaStorage."""

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}
        self.content_types: dict[tuple[str, str], str] = {}

    def head_bucket(self, *, Bucket: str) -> dict:
        return {"Bucket": Bucket}

    def upload_file(self, filename: str, bucket: str, key: str, ExtraArgs: dict | None = None) -> None:
        self.objects[(bucket, key)] = Path(filename).read_bytes()
        if ExtraArgs and "ContentType" in ExtraArgs:
            self.content_types[(bucket, key)] = ExtraArgs["ContentType"]

    def download_file(self, bucket: str, key: str, filename: str) -> None:
        if (bucket, key) not in self.objects:
            raise FileNotFoundError(key)
        Path(filename).write_bytes(self.objects[(bucket, key)])

    def head_object(self, *, Bucket: str, Key: str) -> dict:
        if (Bucket, Key) not in self.objects:
            raise KeyError(Key)
        return {"ContentLength": len(self.objects[(Bucket, Key)])}

    def generate_presigned_url(self, ClientMethod: str, *, Params: dict, ExpiresIn: int) -> str:
        assert ClientMethod == "get_object"
        return f"https://fake.r2.cloudflarestorage.com/{Params['Bucket']}/{Params['Key']}?expires={ExpiresIn}"

    def delete_object(self, *, Bucket: str, Key: str) -> dict:
        self.objects.pop((Bucket, Key), None)
        return {}

    def list_objects_v2(self, *, Bucket: str, Prefix: str = "", MaxKeys: int = 1000, ContinuationToken: str | None = None) -> dict:
        items = [
            {"Key": k, "Size": len(v)}
            for (b, k), v in sorted(self.objects.items())
            if b == Bucket and k.startswith(Prefix)
        ]
        return {"Contents": items, "IsTruncated": False}

    def delete_objects(self, *, Bucket: str, Delete: dict) -> dict:
        for obj in Delete.get("Objects", []):
            self.objects.pop((Bucket, obj["Key"]), None)
        return {}


def _sample_midi_bytes() -> bytes:
    header = b"MThd\x00\x00\x00\x06\x00\x00\x00\x01\x01\xe0"
    track_data = b"\x00\xff\x51\x03\x07\xa1\x20\x00\x90\x3c\x64\x83\x60\x80\x3c\x00\x00\xff\x2f\x00"
    return header + b"MTrk" + len(track_data).to_bytes(4, "big") + track_data


def _make_token(user_id: int, email: str, role: str = "USER") -> str:
    return encode_hs256_jwt(
        {
            "token_type": "access",
            "exp": int(time.time()) + 3600,
            "user_id": user_id,
            "email": email,
            "role": role,
        }
    )


class R2StorageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory(prefix="auralis-r2-test-")
        self.root = Path(self.tmpdir.name)
        self.fake_s3 = _FakeS3Client()
        self.cfg = StorageConfig(
            backend="s3",
            endpoint="https://fake.r2.cloudflarestorage.com",
            bucket="harmony-auralis-media",
            region="auto",
            access_key_id="ak-test",
            secret_access_key="sk-test",
            presign_ttl=900,
        )
        self.storage = MediaStorage(self.root, config=self.cfg, client=self.fake_s3)

    def tearDown(self) -> None:
        self.storage.close()
        self.tmpdir.cleanup()

    def test_format_owner_folder_variants(self) -> None:
        self.assertEqual(format_owner_folder(1, "vu784512000@gmail.com"), "1 - vu784512000")
        self.assertEqual(format_owner_folder(42, "nguyen.van.a@harmony.vn"), "42 - nguyen.van.a")
        self.assertEqual(format_owner_folder(7, ""), "7 - user")
        self.assertEqual(format_owner_folder(None, None), "guest")

    def test_key_mapping_per_user_folder_and_skips_internal_files(self) -> None:
        proj_dir = self.root / "song-1"
        proj_dir.mkdir(parents=True)
        (proj_dir / "project.json").write_text(
            json.dumps({"owner_id": 1, "owner_email": "vu784512000@gmail.com"}),
            encoding="utf-8",
        )
        self.assertEqual(
            self.storage.object_key_for(proj_dir / "audio" / "source.mp3"),
            "1 - vu784512000/projects/song-1/audio/source.mp3",
        )

        ss_dir = self.root / ".songscriptions" / "abc123"
        ss_dir.mkdir(parents=True)
        (ss_dir / "item.json").write_text(
            json.dumps({"owner_id": 5, "owner_email": "alice@harmony.vn"}),
            encoding="utf-8",
        )
        self.assertEqual(
            self.storage.object_key_for(ss_dir / "source.mp3"),
            "5 - alice/songscriptions/abc123/source.mp3",
        )

        # Unowned project maps under guest/
        self.assertEqual(
            self.storage.object_key_for(self.root / "anon-song" / "source.mid"),
            "guest/projects/anon-song/source.mid",
        )
        self.assertEqual(
            self.storage.object_key_for(self.root / ".lyrics_cache" / "vocals" / "hash.wav"),
            "cache/vocals/hash.wav",
        )
        self.assertIsNone(self.storage.object_key_for(self.root / ".usage.db"))
        self.assertIsNone(self.storage.object_key_for(self.root / ".lyrics_cache" / "_tmp_mix.wav"))
        self.assertIsNone(self.storage.object_key_for(self.root / ".lyrics_cache" / "anchors" / "a.json"))

    def test_temp_dir_defaults_to_local_even_if_env_is_s3(self) -> None:
        old = os.environ.get("STORAGE_BACKEND")
        os.environ["STORAGE_BACKEND"] = "s3"
        try:
            cfg = StorageConfig.from_env(root=self.root)
            self.assertEqual(cfg.backend, "local")
        finally:
            if old is None:
                os.environ.pop("STORAGE_BACKEND", None)
            else:
                os.environ["STORAGE_BACKEND"] = old

    def test_upload_presign_restore_and_sync_tree(self) -> None:
        proj_dir = self.root / "demo"
        src = proj_dir / "audio" / "source.mp3"
        src.parent.mkdir(parents=True)
        (proj_dir / "project.json").write_text(
            json.dumps({"owner_id": 1, "owner_email": "vu784512000@gmail.com"}),
            encoding="utf-8",
        )
        src.write_bytes(b"ID3-audio-payload")

        url = self.storage.presigned_url(src)
        self.assertIsNotNone(url)
        assert url is not None
        self.assertIn("harmony-auralis-media/1 - vu784512000/projects/demo/audio/source.mp3", url)
        self.assertEqual(
            self.fake_s3.content_types[("harmony-auralis-media", "1 - vu784512000/projects/demo/audio/source.mp3")],
            "audio/mpeg",
        )

        # Delete local copy and restore transparently via ensure_local
        src.unlink()
        restored = self.storage.ensure_local(src)
        self.assertEqual(restored, src)
        self.assertEqual(src.read_bytes(), b"ID3-audio-payload")

        # sync_tree skips unchanged source.mp3 and uploads project.json + cache file
        extra = self.root / ".lyrics_cache" / "instrumentals" / "abc_bsr.mp3"
        extra.parent.mkdir(parents=True)
        extra.write_bytes(b"inst-bytes")
        report = self.storage.sync_tree(include_cache=True)
        self.assertEqual(report["uploaded"], 2)
        self.assertEqual(report["skipped"], 1)
        self.assertEqual(report["failed"], 0)

    def test_fastapi_serves_307_presigned_under_owner_folder_and_cleans_up_on_delete(self) -> None:
        app = create_app(self.root, _DummyEngine(), storage=self.storage)
        client = TestClient(app)
        token = _make_token(1, "vu784512000@gmail.com", "USER")
        headers = {"Authorization": f"Bearer {token}"}
        try:
            cfg = client.get("/api/config").json()
            self.assertEqual(cfg["storage_backend"], "s3")
            self.assertEqual(cfg["storage_bucket"], "harmony-auralis-media")

            files = {"midi": ("demo.mid", io.BytesIO(_sample_midi_bytes()), "audio/midi")}
            created = client.post("/api/projects", data={"title": "R2 Ballad"}, files=files, headers=headers)
            self.assertEqual(created.status_code, 200)
            pid = created.json()["id"]

            res = client.get(f"/api/projects/{pid}/source.mid", headers=headers, follow_redirects=False)
            self.assertEqual(res.status_code, 307)
            self.assertIn(
                f"fake.r2.cloudflarestorage.com/harmony-auralis-media/1 - vu784512000/projects/{pid}/source.mid",
                unquote(res.headers["location"]),
            )
            self.assertEqual(res.headers.get("cache-control"), "no-store")

            # CORS-safe ?resolve=1 returns JSON presigned URL (prevents Fetch Origin: null taint on 307)
            resolved = client.get(f"/api/projects/{pid}/source.mid?resolve=1", headers=headers)
            self.assertEqual(resolved.status_code, 200)
            resolved_body = resolved.json()
            self.assertEqual(resolved_body["backend"], "s3")
            self.assertIn(
                f"fake.r2.cloudflarestorage.com/harmony-auralis-media/1 - vu784512000/projects/{pid}/source.mid",
                unquote(resolved_body["url"]),
            )

            # Storage metrics reflect user's R2 folder
            st = client.get("/api/storage/me", headers=headers)
            self.assertEqual(st.status_code, 200)
            st_body = st.json()
            self.assertEqual(st_body["backend"], "s3")
            self.assertEqual(st_body["folder"], "1 - vu784512000")
            self.assertGreaterEqual(st_body["total_files"], 1)

            # Personal shares endpoint returns empty list initially
            sh = client.get("/api/shares/me", headers=headers)
            self.assertEqual(sh.status_code, 200)
            self.assertEqual(sh.json()["shares"], [])

            deleted = client.delete(f"/api/projects/{pid}", headers=headers)
            self.assertEqual(deleted.status_code, 204)
            remaining = [k for (_, k) in self.fake_s3.objects if k.startswith(f"1 - vu784512000/projects/{pid}/")]
            self.assertEqual(remaining, [])
        finally:
            app.state.runner.close()


if __name__ == "__main__":
    unittest.main()
