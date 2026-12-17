"""S3-compatible Object Storage (Cloudflare R2) layer for Harmony Auralis Cover Studio.

Design:
- Transparent write-through mirror over local project root (`STORAGE_BACKEND=s3`) with instant
  fallback to local disk when `STORAGE_BACKEND=local` (or in isolated temporary test directories).
- Serves audio, MIDI, MusicXML, and Songscription vocal/instrumental streams directly from
  Cloudflare R2 via time-limited SigV4 Presigned URLs (307 Redirect after JWT/RBAC verification)
  so media streaming costs $0 egress and bypasses backend bandwidth bottlenecks.
- Clean per-user folder layout inside the R2 bucket (`<user_id> - <account_name>/...`):
    <id> - <account>/projects/<project_id>/...          (project metadata, source audio/MIDI, takes, MusicXML)
    <id> - <account>/songscriptions/<sid>/...           (standalone Songscription audio & transcripts)
    <id> - <account>/styles/<style_id>.json             (trained style vectors)
    guest/...                                           (unauthenticated / unowned items)
    cache/vocals/<file>                                 (shared SHA-1 separated vocal stems)
    cache/instrumentals/<file>                          (shared SHA-1 separated instrumental stems)

CLI:
    python -m cover_studio.storage check   # Verify R2 credentials and bucket access
    python -m cover_studio.storage sync    # Sync existing local projects/ to R2
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import json
import logging
import mimetypes
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
from typing import Any
from urllib.parse import quote

from .auth_guard import _load_backend_dotenv_value

log = logging.getLogger(__name__)

_SKIP_FILENAMES = frozenset({".usage.db", ".usage.db-journal", ".usage.db-wal", ".usage.db-shm"})
_SKIP_DIRS = frozenset({".uploads", ".debug_audio", "__pycache__"})

_EXT_CONTENT_TYPES: dict[str, str] = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".flac": "audio/flac",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
    ".opus": "audio/opus",
    ".aac": "audio/aac",
    ".mid": "audio/midi",
    ".midi": "audio/midi",
    ".musicxml": "application/vnd.recordare.musicxml+xml",
    ".xml": "application/xml",
    ".json": "application/json",
    ".txt": "text/plain; charset=utf-8",
    ".npz": "application/octet-stream",
}


def _env(key: str, default: str = "") -> str:
    val = os.environ.get(key, "").strip()
    if val:
        return val
    loaded = _load_backend_dotenv_value(key)
    if loaded:
        return loaded.strip()
    return default


def _is_temp_dir(path: Path) -> bool:
    try:
        resolved = path.resolve()
        tmp = Path(tempfile.gettempdir()).resolve()
        return resolved == tmp or resolved.is_relative_to(tmp)
    except Exception:
        return False


def guess_content_type(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in _EXT_CONTENT_TYPES:
        return _EXT_CONTENT_TYPES[ext]
    guessed, _ = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"


def format_owner_folder(owner_id: int | str | None, owner_email: str | None) -> str:
    """Format the per-user R2 root folder as `<id> - <account_name>` (or `guest`)."""
    raw_name = str(owner_email or "").strip()
    if "@" in raw_name:
        raw_name = raw_name.split("@", 1)[0]
    clean_name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", raw_name).strip(" .")
    clean_name = re.sub(r"\s+", " ", clean_name)[:60].strip(" .")

    has_id = owner_id is not None and str(owner_id).strip() != ""
    if has_id:
        uid = re.sub(r"[^0-9A-Za-z_-]", "", str(owner_id).strip())
        if uid:
            return f"{uid} - {clean_name or 'user'}"
    if clean_name:
        return f"0 - {clean_name}"
    return "guest"


@dataclass(frozen=True)
class StorageConfig:
    backend: str = "local"  # "local" | "s3"
    endpoint: str = ""
    bucket: str = ""
    region: str = "auto"
    access_key_id: str = ""
    secret_access_key: str = ""
    presign_ttl: int = 3600

    @property
    def is_s3_ready(self) -> bool:
        return (
            self.backend == "s3"
            and bool(self.endpoint)
            and bool(self.bucket)
            and bool(self.access_key_id)
            and bool(self.secret_access_key)
        )

    @classmethod
    def from_env(cls, *, root: Path | None = None) -> StorageConfig:
        # Respect explicit os.environ override (e.g. tests forcing STORAGE_BACKEND=local)
        explicit_backend = os.environ.get("STORAGE_BACKEND")
        if explicit_backend is not None:
            backend = explicit_backend.strip().lower() or "local"
        else:
            backend = _env("STORAGE_BACKEND", "local").lower()

        # Never leak unit-test TemporaryDirectory fixtures into the production R2 bucket
        allow_temp = _env("COVER_STUDIO_ALLOW_TEMP_S3", "").lower() in ("1", "true", "yes", "on")
        if backend == "s3" and root is not None and _is_temp_dir(root) and not allow_temp:
            backend = "local"

        try:
            ttl = max(60, min(86400, int(_env("S3_PRESIGN_TTL", "3600"))))
        except ValueError:
            ttl = 3600

        return cls(
            backend=backend,
            endpoint=_env("S3_ENDPOINT").rstrip("/"),
            bucket=_env("S3_BUCKET"),
            region=_env("S3_REGION", "auto") or "auto",
            access_key_id=_env("S3_ACCESS_KEY_ID"),
            secret_access_key=_env("S3_SECRET_ACCESS_KEY"),
            presign_ttl=ttl,
        )


class MediaStorage:
    """Write-through Cloudflare R2 / S3 storage manager anchored to `root`."""

    def __init__(
        self,
        root: str | Path,
        config: StorageConfig | None = None,
        *,
        client: Any | None = None,
    ) -> None:
        self.root = Path(root).resolve()
        self.config = config if config is not None else StorageConfig.from_env(root=self.root)
        self._client: Any | None = client
        self._client_lock = threading.RLock()
        self._uploaded_meta: dict[str, tuple[int, int]] = {}  # key -> (size, mtime_ns)
        self._owner_cache: dict[Path, tuple[int, str]] = {}  # meta_path -> (mtime_ns, folder)
        self._pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="r2-sync")

    @property
    def is_remote(self) -> bool:
        return self._client is not None or self.config.is_s3_ready

    @property
    def backend_name(self) -> str:
        return "s3" if self.is_remote else "local"

    @property
    def bucket_name(self) -> str | None:
        return self.config.bucket if self.is_remote and self.config.bucket else None

    def close(self) -> None:
        self._pool.shutdown(wait=False)

    def _get_client(self) -> Any | None:
        if not self.is_remote:
            return None
        with self._client_lock:
            if self._client is not None:
                return self._client
            try:
                import boto3
                from botocore.config import Config as BotoConfig
            except ImportError as exc:
                log.warning("STORAGE_BACKEND=s3 nhưng chưa cài boto3 (%s). Chuyển sang chế độ local.", exc)
                return None

            self._client = boto3.client(
                "s3",
                endpoint_url=self.config.endpoint,
                aws_access_key_id=self.config.access_key_id,
                aws_secret_access_key=self.config.secret_access_key,
                region_name=self.config.region,
                config=BotoConfig(
                    signature_version="s3v4",
                    retries={"max_attempts": 3, "mode": "standard"},
                    s3={"addressing_style": "path"},
                ),
            )
            return self._client

    def _resolve_owner_folder(self, meta_path: Path) -> str:
        """Read `(owner_id, owner_email)` from a project/songscription/style JSON with mtime cache."""
        if meta_path.is_file():
            try:
                mtime_ns = meta_path.stat().st_mtime_ns
                cached = self._owner_cache.get(meta_path)
                if cached is not None and cached[0] == mtime_ns:
                    return cached[1]
                data = json.loads(meta_path.read_text(encoding="utf-8-sig"))
                folder = format_owner_folder(data.get("owner_id"), data.get("owner_email"))
                self._owner_cache[meta_path] = (mtime_ns, folder)
                return folder
            except Exception:
                pass
        cached = self._owner_cache.get(meta_path)
        if cached is not None:
            return cached[1]
        return "guest"

    def object_key_for(self, local_path: Path) -> str | None:
        """Map a local file path under `self.root` to a per-user R2 object key."""
        try:
            rel = local_path.resolve().relative_to(self.root)
        except ValueError:
            return None

        parts = rel.parts
        if not parts:
            return None
        name = parts[-1]
        if name in _SKIP_FILENAMES or name.startswith("_tmp_") or name.endswith(".tmp"):
            return None
        if any(p in _SKIP_DIRS for p in parts):
            return None

        head = parts[0]
        if head == ".songscriptions":
            if len(parts) < 3:
                return None
            sid = parts[1]
            owner = self._resolve_owner_folder(self.root / ".songscriptions" / sid / "item.json")
            return f"{owner}/songscriptions/{'/'.join(parts[1:])}"
        if head == ".compositions":
            if len(parts) < 3:
                return None
            cid = parts[1]
            owner = self._resolve_owner_folder(self.root / ".compositions" / cid / "item.json")
            return f"{owner}/compositions/{'/'.join(parts[1:])}"
        if head == ".lyrics_cache":
            # Shared SHA-1 stem caches live under cache/ (eligible for lifecycle TTL)
            if len(parts) >= 3 and parts[1] in ("vocals", "instrumentals"):
                return f"cache/{'/'.join(parts[1:])}"
            return None
        if head == ".styles":
            if len(parts) < 2:
                return None
            owner = self._resolve_owner_folder(self.root / ".styles" / parts[1])
            return f"{owner}/styles/{'/'.join(parts[1:])}"
        if head.startswith("."):
            return None
        owner = self._resolve_owner_folder(self.root / head / "project.json")
        return f"{owner}/projects/{'/'.join(parts)}"

    def prefix_for_dir(self, local_dir: Path) -> str | None:
        """Return the per-user R2 key prefix for a project/take/songscription directory."""
        try:
            rel = local_dir.resolve().relative_to(self.root)
        except ValueError:
            return None
        parts = rel.parts
        if not parts:
            return None
        head = parts[0]
        if head == ".songscriptions":
            if len(parts) < 2:
                return None
            sid = parts[1]
            owner = self._resolve_owner_folder(self.root / ".songscriptions" / sid / "item.json")
            return f"{owner}/songscriptions/{'/'.join(parts[1:])}/"
        if head == ".compositions":
            if len(parts) < 2:
                return None
            cid = parts[1]
            owner = self._resolve_owner_folder(self.root / ".compositions" / cid / "item.json")
            return f"{owner}/compositions/{'/'.join(parts[1:])}/"
        if head == ".styles":
            if len(parts) < 2:
                return None
            owner = self._resolve_owner_folder(self.root / ".styles" / parts[1])
            return f"{owner}/styles/{'/'.join(parts[1:])}/"
        if head.startswith("."):
            return None
        owner = self._resolve_owner_folder(self.root / head / "project.json")
        return f"{owner}/projects/{'/'.join(parts)}/"

    def check_connection(self) -> dict[str, Any]:
        """Verify bucket reachability with `head_bucket` (never exposes secrets)."""
        if not self.is_remote:
            return {"ok": False, "backend": "local", "reason": "STORAGE_BACKEND is not configured for s3."}
        client = self._get_client()
        if client is None:
            return {"ok": False, "backend": "s3", "reason": "boto3 unavailable"}
        client.head_bucket(Bucket=self.config.bucket)
        return {
            "ok": True,
            "backend": "s3",
            "bucket": self.config.bucket,
            "endpoint": self.config.endpoint,
            "region": self.config.region,
        }

    def put_file(self, local_path: Path, *, content_type: str | None = None, force: bool = False) -> str | None:
        """Upload `local_path` to R2. Returns the object key on success, or None if skipped/failed."""
        if not self.is_remote or not local_path.is_file():
            return None
        key = self.object_key_for(local_path)
        if not key:
            return None

        st = local_path.stat()
        sig = (st.st_size, st.st_mtime_ns)
        if not force and self._uploaded_meta.get(key) == sig:
            return key

        client = self._get_client()
        if client is None:
            return None

        ctype = content_type or guess_content_type(local_path)
        try:
            client.upload_file(
                str(local_path),
                self.config.bucket,
                key,
                ExtraArgs={"ContentType": ctype},
            )
            self._uploaded_meta[key] = sig
            return key
        except Exception as exc:
            log.warning("R2 upload failed for %s: %s", key, exc)
            return None

    def put_file_async(self, local_path: Path, *, content_type: str | None = None) -> None:
        if not self.is_remote or not local_path.is_file():
            return
        self._pool.submit(self.put_file, local_path, content_type=content_type)

    def sync_dir_async(self, local_dir: Path) -> None:
        if not self.is_remote or not local_dir.is_dir():
            return

        def _run() -> None:
            for p in local_dir.rglob("*"):
                if p.is_file():
                    self.put_file(p)

        self._pool.submit(_run)

    def ensure_local(self, local_path: Path) -> Path | None:
        """Ensure `local_path` exists on local disk, downloading from R2 if needed."""
        if local_path.is_file():
            return local_path
        if not self.is_remote:
            return None
        key = self.object_key_for(local_path)
        if not key:
            return None
        client = self._get_client()
        if client is None:
            return None
        try:
            local_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = local_path.with_suffix(local_path.suffix + ".r2tmp")
            client.download_file(self.config.bucket, key, str(tmp))
            tmp.replace(local_path)
            st = local_path.stat()
            self._uploaded_meta[key] = (st.st_size, st.st_mtime_ns)
            return local_path
        except Exception:
            return None

    def exists_remote(self, key: str, *, expected_size: int | None = None) -> bool:
        client = self._get_client()
        if client is None:
            return False
        try:
            head = client.head_object(Bucket=self.config.bucket, Key=key)
            if expected_size is not None and int(head.get("ContentLength", -1)) != expected_size:
                return False
            return True
        except Exception:
            return False

    def presigned_url(
        self,
        local_path: Path,
        *,
        expires_in: int | None = None,
        download_name: str | None = None,
        content_type: str | None = None,
        ensure_uploaded: bool = True,
    ) -> str | None:
        """Return a SigV4 presigned GET URL for `local_path`, uploading lazily if needed."""
        if not self.is_remote:
            return None
        key = self.object_key_for(local_path)
        if not key:
            return None
        client = self._get_client()
        if client is None:
            return None

        if ensure_uploaded and local_path.is_file():
            st = local_path.stat()
            sig = (st.st_size, st.st_mtime_ns)
            if self._uploaded_meta.get(key) != sig:
                if self.exists_remote(key, expected_size=st.st_size):
                    self._uploaded_meta[key] = sig
                else:
                    uploaded = self.put_file(local_path, content_type=content_type)
                    if not uploaded:
                        return None
        elif not self.exists_remote(key):
            return None

        params: dict[str, Any] = {"Bucket": self.config.bucket, "Key": key}
        if content_type:
            params["ResponseContentType"] = content_type
        if download_name:
            params["ResponseContentDisposition"] = f"attachment; filename*=UTF-8''{quote(download_name)}"

        ttl = expires_in if expires_in is not None else self.config.presign_ttl
        try:
            return str(client.generate_presigned_url("get_object", Params=params, ExpiresIn=int(ttl)))
        except Exception as exc:
            log.warning("R2 presigned URL generation failed for %s: %s", key, exc)
            return None

    def delete_object(self, local_path: Path) -> bool:
        if not self.is_remote:
            return False
        key = self.object_key_for(local_path)
        if not key:
            return False
        client = self._get_client()
        if client is None:
            return False
        try:
            client.delete_object(Bucket=self.config.bucket, Key=key)
            self._uploaded_meta.pop(key, None)
            return True
        except Exception as exc:
            log.warning("R2 delete failed for %s: %s", key, exc)
            return False

    def delete_prefix(self, local_dir: Path, *, prefix_override: str | None = None) -> int:
        """Delete all objects in R2 matching `local_dir`'s prefix (used on project/take/songscription delete)."""
        if not self.is_remote:
            return 0
        prefix = prefix_override if prefix_override is not None else self.prefix_for_dir(local_dir)
        if not prefix:
            return 0
        client = self._get_client()
        if client is None:
            return 0

        deleted = 0
        try:
            token: str | None = None
            while True:
                kwargs: dict[str, Any] = {"Bucket": self.config.bucket, "Prefix": prefix, "MaxKeys": 1000}
                if token:
                    kwargs["ContinuationToken"] = token
                resp = client.list_objects_v2(**kwargs)
                contents = resp.get("Contents") or []
                if contents:
                    keys = [{"Key": obj["Key"]} for obj in contents]
                    client.delete_objects(Bucket=self.config.bucket, Delete={"Objects": keys, "Quiet": True})
                    for obj in contents:
                        self._uploaded_meta.pop(obj["Key"], None)
                    deleted += len(contents)
                if not resp.get("IsTruncated"):
                    break
                token = resp.get("NextContinuationToken")
        except Exception as exc:
            log.warning("R2 delete_prefix failed for %s: %s", prefix, exc)
        return deleted

    def get_owner_usage(
        self,
        owner_id: int | str | None,
        owner_email: str | None,
        *,
        plan: str = "free",
    ) -> dict[str, Any]:
        """Compute real storage footprint (bytes & category breakdown) for one user's R2/local folder."""
        folder = format_owner_folder(owner_id, owner_email)
        quota_mb = {"free": 500, "pro": 2048, "academy": 10240}.get((plan or "free").lower(), 500)
        audio_exts = {".mp3", ".wav", ".flac", ".m4a", ".ogg", ".opus", ".aac"}
        midi_exts = {".mid", ".midi"}
        score_exts = {".musicxml", ".xml"}

        audio_b = 0
        midi_b = 0
        score_b = 0
        other_b = 0
        total_files = 0

        def _classify(name_or_key: str, size: int) -> None:
            nonlocal audio_b, midi_b, score_b, other_b, total_files
            total_files += 1
            ext = Path(name_or_key).suffix.lower()
            if ext in audio_exts:
                audio_b += size
            elif ext in midi_exts:
                midi_b += size
            elif ext in score_exts:
                score_b += size
            else:
                other_b += size

        used_remote = False
        if self.is_remote:
            client = self._get_client()
            if client is not None:
                try:
                    prefix = f"{folder}/"
                    token: str | None = None
                    while True:
                        kwargs: dict[str, Any] = {"Bucket": self.config.bucket, "Prefix": prefix, "MaxKeys": 1000}
                        if token:
                            kwargs["ContinuationToken"] = token
                        resp = client.list_objects_v2(**kwargs)
                        for obj in resp.get("Contents") or []:
                            _classify(str(obj["Key"]), int(obj.get("Size", 0)))
                        if not resp.get("IsTruncated"):
                            break
                        token = resp.get("NextContinuationToken")
                    used_remote = True
                except Exception as exc:
                    log.warning("R2 get_owner_usage failed for %s: %s", folder, exc)

        if not used_remote and self.root.is_dir():
            prefix = f"{folder}/"
            for path in self.root.rglob("*"):
                if not path.is_file():
                    continue
                key = self.object_key_for(path)
                if key and key.startswith(prefix):
                    _classify(key, path.stat().st_size)

        total_b = audio_b + midi_b + score_b + other_b
        to_mb = lambda b: round(b / (1024 * 1024), 2)
        return {
            "backend": "s3" if used_remote else "local",
            "bucket": self.config.bucket if used_remote else None,
            "folder": folder,
            "total_files": total_files,
            "total_bytes": total_b,
            "total_mb": to_mb(total_b),
            "quota_mb": quota_mb,
            "breakdown": {
                "audio_mb": to_mb(audio_b),
                "midi_mb": to_mb(midi_b),
                "score_mb": to_mb(score_b),
                "other_mb": to_mb(other_b),
            },
        }

    def sync_tree(self, *, include_cache: bool = True, dry_run: bool = False) -> dict[str, Any]:
        """Mirror all eligible files under `self.root` into R2, skipping objects with matching size."""
        if not self.is_remote:
            raise RuntimeError("STORAGE_BACKEND is not configured for s3/R2.")
        client = self._get_client()
        if client is None:
            raise RuntimeError("Could not initialize S3/R2 client.")

        # Fetch existing remote objects in one paginated list so we skip unchanged files without N HEAD calls
        remote_sizes: dict[str, int] = {}
        token: str | None = None
        while True:
            kwargs: dict[str, Any] = {"Bucket": self.config.bucket, "MaxKeys": 1000}
            if token:
                kwargs["ContinuationToken"] = token
            resp = client.list_objects_v2(**kwargs)
            for obj in resp.get("Contents") or []:
                remote_sizes[str(obj["Key"])] = int(obj.get("Size", -1))
            if not resp.get("IsTruncated"):
                break
            token = resp.get("NextContinuationToken")

        uploaded = 0
        skipped = 0
        failed = 0
        uploaded_bytes = 0
        keys_uploaded: list[str] = []

        if self.root.is_dir():
            for path in sorted(self.root.rglob("*")):
                if not path.is_file():
                    continue
                key = self.object_key_for(path)
                if not key:
                    continue
                if not include_cache and key.startswith("cache/"):
                    continue
                size = path.stat().st_size
                if remote_sizes.get(key) == size:
                    skipped += 1
                    self._uploaded_meta[key] = (size, path.stat().st_mtime_ns)
                    continue
                if dry_run:
                    uploaded += 1
                    uploaded_bytes += size
                    keys_uploaded.append(key)
                    continue
                res = self.put_file(path, force=True)
                if res:
                    uploaded += 1
                    uploaded_bytes += size
                    keys_uploaded.append(key)
                else:
                    failed += 1

        return {
            "bucket": self.config.bucket,
            "uploaded": uploaded,
            "skipped": skipped,
            "failed": failed,
            "uploaded_mb": round(uploaded_bytes / (1024 * 1024), 2),
            "keys": keys_uploaded,
        }


def main(argv: list[str] | None = None) -> int:
    default_root = Path(__file__).resolve().parents[2] / "projects"
    parser = argparse.ArgumentParser(prog="python -m cover_studio.storage", description="Cloudflare R2 storage utility")
    parser.add_argument("action", choices=("check", "sync"), help="check R2 connection or sync local projects/ to R2")
    parser.add_argument("--root", type=Path, default=default_root, help="Cover Studio projects root directory")
    parser.add_argument("--no-cache", action="store_true", help="Exclude .lyrics_cache vocal/instrumental stems")
    parser.add_argument("--dry-run", action="store_true", help="Preview files to upload without uploading")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    storage = MediaStorage(args.root)
    if args.action == "check":
        info = storage.check_connection()
        print(info)
        return 0 if info.get("ok") else 1

    report = storage.sync_tree(include_cache=not args.no_cache, dry_run=args.dry_run)
    print(
        f"R2 sync ({report['bucket']}): uploaded={report['uploaded']} ({report['uploaded_mb']} MB), "
        f"skipped={report['skipped']}, failed={report['failed']}"
    )
    return 0 if report["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

