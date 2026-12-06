"""Temporary public URLs for long-audio filetrans.

Prefer Alibaba Cloud OSS via its S3-compatible endpoint, or any other
S3-compatible store. Credentials are environment variables. Nothing here is
committed with a real key.

Short clips do not use object storage; they are sent as Base64.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from app.config import Settings
from app.errors import StorageNotConfigured


class ObjectStorage(Protocol):
    def upload_and_get_url(self, path: Path, key: str, content_type: str) -> str: ...

    def delete(self, key: str) -> None: ...


def object_http_url(*, key: str, public_base: str, presigned: str | None) -> str:
    base = public_base.strip()
    if base:
        return f"{base.rstrip('/')}/{key}"
    if not presigned:
        raise StorageNotConfigured("对象存储没有返回可访问的 URL。")
    return presigned


def build_storage(settings: Settings) -> ObjectStorage | None:
    if not settings.storage_configured():
        return None
    return S3CompatibleStorage(settings)


class S3CompatibleStorage:
    def __init__(self, settings: Settings):
        self._settings = settings
        self._client = None

    def upload_and_get_url(self, path: Path, key: str, content_type: str) -> str:
        client = self._s3()
        client.upload_file(
            str(path),
            self._settings.object_storage_bucket,
            key,
            ExtraArgs={"ContentType": content_type},
        )
        presigned = None
        if not self._settings.object_storage_public_base_url.strip():
            presigned = client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self._settings.object_storage_bucket, "Key": key},
                ExpiresIn=self._settings.object_storage_url_ttl_seconds,
            )
        return object_http_url(
            key=key,
            public_base=self._settings.object_storage_public_base_url,
            presigned=presigned,
        )

    def delete(self, key: str) -> None:
        self._s3().delete_object(Bucket=self._settings.object_storage_bucket, Key=key)

    def _s3(self):
        if self._client is None:
            import boto3
            from botocore.config import Config

            style = self._settings.object_storage_addressing_style.strip() or "virtual"
            self._client = boto3.client(
                "s3",
                endpoint_url=self._settings.object_storage_endpoint.strip(),
                region_name=self._settings.object_storage_region.strip() or "cn-beijing",
                aws_access_key_id=self._settings.object_storage_access_key_id.strip(),
                aws_secret_access_key=self._settings.object_storage_access_key_secret.strip(),
                config=Config(signature_version="s3v4", s3={"addressing_style": style}),
            )
        return self._client
