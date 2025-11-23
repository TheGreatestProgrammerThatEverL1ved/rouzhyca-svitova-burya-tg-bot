"""Lightweight CloudCube (S3) helper for uploading and downloading objects."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import boto3
from botocore.client import Config
from botocore.exceptions import BotoCoreError, ClientError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CloudCubeConfig:
    bucket: str
    prefix: str

    @classmethod
    def from_url(cls, url: str, *, extra_prefix: Optional[str] = None) -> "CloudCubeConfig":
        parsed = urlparse(url)
        bucket = parsed.netloc
        path = parsed.path.strip("/")
        parts = [p for p in (path, extra_prefix) if p]
        prefix = "/".join(parts)
        return cls(bucket=bucket, prefix=prefix)


class CloudCubeStorage:
    """Thin wrapper around S3 for the CloudCube add-on."""

    def __init__(
        self,
        *,
        url: str,
        access_key_id: str,
        secret_access_key: str,
        extra_prefix: Optional[str] = None,
    ) -> None:
        self.config = CloudCubeConfig.from_url(url, extra_prefix=extra_prefix)
        session = boto3.session.Session()
        self._client = session.client(
            "s3",
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret_access_key,
            config=Config(signature_version="s3v4"),
        )

    @classmethod
    def from_env(cls, *, extra_prefix: Optional[str] = None) -> Optional["CloudCubeStorage"]:
        url = os.getenv("CLOUDCUBE_URL")
        access_key_id = os.getenv("CLOUDCUBE_ACCESS_KEY_ID")
        secret_access_key = os.getenv("CLOUDCUBE_SECRET_ACCESS_KEY")
        if not (url and access_key_id and secret_access_key):
            return None
        try:
            return cls(
                url=url,
                access_key_id=access_key_id,
                secret_access_key=secret_access_key,
                extra_prefix=extra_prefix,
            )
        except Exception:
            logger.exception("Failed to initialise CloudCube client")
            return None

    def _full_key(self, key: str) -> str:
        cleaned = key.lstrip("/")
        if not self.config.prefix:
            return cleaned
        return f"{self.config.prefix}/{cleaned}" if cleaned else self.config.prefix

    def upload_file(self, path: Path, key: str) -> None:
        try:
            self._client.upload_file(str(path), self.config.bucket, self._full_key(key))
            logger.debug("Uploaded %s to s3://%s/%s", path, self.config.bucket, self._full_key(key))
        except (BotoCoreError, ClientError):
            logger.exception("Failed to upload %s to CloudCube", path)
            raise

    def download_to_file(self, key: str, destination: Path) -> bool:
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            tmp_path = destination.with_suffix(destination.suffix + ".tmp")
            self._client.download_file(self.config.bucket, self._full_key(key), str(tmp_path))
            tmp_path.replace(destination)
            logger.debug(
                "Downloaded s3://%s/%s to %s", self.config.bucket, self._full_key(key), destination
            )
            return True
        except ClientError as exc:
            error_code = exc.response.get("Error", {}).get("Code") if hasattr(exc, "response") else None
            if error_code in ("404", "NoSuchKey"):
                logger.info("CloudCube object %s not found; skipping restore", self._full_key(key))
                return False
            logger.exception("Failed to download %s from CloudCube", key)
            raise
        except BotoCoreError:
            logger.exception("Failed to download %s from CloudCube", key)
            raise

    def download_bytes(self, key: str) -> Optional[bytes]:
        try:
            response = self._client.get_object(Bucket=self.config.bucket, Key=self._full_key(key))
            return response["Body"].read()
        except ClientError as exc:
            error_code = exc.response.get("Error", {}).get("Code") if hasattr(exc, "response") else None
            if error_code in ("404", "NoSuchKey"):
                return None
            logger.exception("Failed to read %s from CloudCube", key)
            raise
        except BotoCoreError:
            logger.exception("Failed to read %s from CloudCube", key)
            raise
