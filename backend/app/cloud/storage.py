"""Artifact storage abstraction. Large satellite artifacts (NDVI images, clipped GeoTIFFs) are written here instead
of PostgreSQL bytea columns when STORAGE_BACKEND is "local" or "s3". PostgreSQL keeps only the object key.

Keys are generated from stable identifiers (farm id, observation id), never from names, and every key is validated
before use. The S3 bucket is private; access is always through the API (streamed) or a short-lived presigned URL
issued after the API has checked that the user owns the farm."""
from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Optional, Protocol
from uuid import UUID

from ..config import settings

log = logging.getLogger("agriagent.storage")

_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*(/[a-z0-9][a-z0-9._-]*)*$")
ALLOWED_TYPES = {"image/jpeg": {".jpg", ".jpeg"}, "image/png": {".png"}, "image/tiff": {".tif", ".tiff"}, "application/json": {".json"},
                 "application/pdf": {".pdf"}, "image/webp": {".webp"}, "text/csv": {".csv"}, "text/plain": {".txt"}}


class StorageError(Exception):
    pass


def observation_key(farm_id: str, obs_id: str, kind: str) -> str:
    """e.g. farms/<farm>/satellite/<obs>/ndvi/ndvi.png. Ids must be UUIDs, so no path traversal is possible."""
    UUID(str(farm_id)), UUID(str(obs_id))
    names = {"ndvi_png": "ndvi/ndvi.png", "geotiff": "bands/clipped.tif", "metadata": "metadata/meta.json"}
    if kind not in names:
        raise StorageError(f"unknown artifact kind {kind!r}")
    return f"farms/{farm_id}/satellite/{obs_id}/{names[kind]}"


def soil_image_key(sample_id: str) -> str:
    UUID(str(sample_id))
    return f"soil-samples/{sample_id}/image.jpg"


def validate_key(key: str) -> str:
    if len(key) > 512 or ".." in key or not _KEY_RE.match(key):
        raise StorageError("invalid storage key")
    return key


def _check(key: str, data: bytes, content_type: str) -> None:
    validate_key(key)
    exts = ALLOWED_TYPES.get(content_type)
    if exts is None or Path(key).suffix not in exts:
        raise StorageError("file type not allowed")
    if len(data) > settings.max_artifact_mb * 1024 * 1024:
        raise StorageError(f"artifact larger than {settings.max_artifact_mb} MB")
    if not data:
        raise StorageError("empty artifact")


class Storage(Protocol):
    name: str
    def put(self, key: str, data: bytes, content_type: str) -> None: ...
    def get(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...
    def exists(self, key: str) -> bool: ...
    def presign(self, key: str, filename: str, content_type: str, seconds: int) -> Optional[str]: ...
    def ping(self) -> None: ...


class LocalStorage:
    name = "local"

    def __init__(self, root: str):
        self.root = Path(root).resolve()

    def _path(self, key: str) -> Path:
        p = (self.root / validate_key(key)).resolve()
        if self.root not in p.parents:
            raise StorageError("invalid storage key")
        return p

    def put(self, key, data, content_type):
        _check(key, data, content_type)
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".part")
        tmp.write_bytes(data)
        tmp.replace(p)                      # atomic: readers never see a half-written file

    def get(self, key):
        try:
            return self._path(key).read_bytes()
        except FileNotFoundError:
            raise StorageError("object not found")

    def delete(self, key):
        self._path(key).unlink(missing_ok=True)

    def exists(self, key):
        return self._path(key).is_file()

    def presign(self, key, filename, content_type, seconds):
        return None                          # local files are always streamed through the API

    def ping(self):
        self.root.mkdir(parents=True, exist_ok=True)
        if not self.root.is_dir():
            raise StorageError("local storage directory unavailable")


class S3Storage:
    name = "s3"

    def __init__(self, bucket: str, region: str = "", endpoint_url: str = ""):
        try:
            import boto3
            from botocore.config import Config
        except ImportError as e:                                     # pragma: no cover
            raise StorageError("boto3 is not installed; run pip install -r requirements.txt") from e
        self.bucket = bucket
        kw = {"config": Config(retries={"max_attempts": 5, "mode": "standard"}, signature_version="s3v4",
                               connect_timeout=5, read_timeout=30)}
        if region:
            kw["region_name"] = region
        if endpoint_url:
            kw["endpoint_url"] = endpoint_url
        self.client = boto3.client("s3", **kw)                       # credentials: IAM role / env, never code

    def put(self, key, data, content_type):
        _check(key, data, content_type)
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type,
                               ServerSideEncryption="AES256")

    def get(self, key):
        try:
            return self.client.get_object(Bucket=self.bucket, Key=validate_key(key))["Body"].read()
        except self.client.exceptions.NoSuchKey:
            raise StorageError("object not found")

    def delete(self, key):
        self.client.delete_object(Bucket=self.bucket, Key=validate_key(key))

    def exists(self, key):
        try:
            self.client.head_object(Bucket=self.bucket, Key=validate_key(key))
            return True
        except Exception:
            return False

    def presign(self, key, filename, content_type, seconds):
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", filename).replace("..", "_").lstrip("._")[:100] or "download"
        return self.client.generate_presigned_url(
            "get_object", ExpiresIn=min(seconds, 900),
            Params={"Bucket": self.bucket, "Key": validate_key(key), "ResponseContentType": content_type,
                    "ResponseContentDisposition": f'attachment; filename="{safe}"'})

    def ping(self):
        self.client.head_bucket(Bucket=self.bucket)


_instance: Optional[Storage] = None


def get_storage() -> Optional[Storage]:
    """None means "database" mode (images stay in PostgreSQL bytea columns)."""
    global _instance
    if settings.storage_backend == "database":
        return None
    if _instance is None:
        _instance = (S3Storage(settings.s3_bucket_name, settings.aws_region, settings.s3_endpoint_url)
                     if settings.storage_backend == "s3" else LocalStorage(settings.local_storage_dir))
    return _instance


def reset() -> None:
    global _instance
    _instance = None
