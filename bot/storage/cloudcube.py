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

    @staticmethod
    def _bucket_from_netloc(netloc: str) -> str:
        # CloudCube buckets follow the pattern ``cloud-cube-<region>`` with
        # the host ``cloud-cube-<region>.s3.amazonaws.com`` (or regional
        # variants). The first label is the bucket name.
        bucket = (netloc or "").split(".", 1)[0]
        return bucket

    @classmethod
    def from_url(cls, url: str, *, extra_prefix: Optional[str] = None) -> "CloudCubeConfig":
        parsed = urlparse(url)
        bucket = cls._bucket_from_netloc(parsed.netloc)
        path = parsed.path.strip("/")
        parts = [p for p in (path, extra_prefix) if p]
        prefix = "/".join(parts)
        return cls(bucket=bucket, prefix=prefix)


class CloudCubeBucketMissingError(RuntimeError):
    """Raised when the configured CloudCube bucket cannot be found."""


class CloudCubeForbiddenError(RuntimeError):
    """Raised when the CloudCube credentials are rejected (HTTP 403)."""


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
        self._ensure_bucket_exists()
        logger.info("Initialised CloudCube storage for bucket %s with prefix %s", self.config.bucket, self.config.prefix or "<root>")

    @classmethod
    def from_env(cls, *, extra_prefix: Optional[str] = None) -> Optional["CloudCubeStorage"]:
        url = os.getenv("CLOUDCUBE_URL")
        access_key_id = os.getenv("CLOUDCUBE_ACCESS_KEY_ID")
        secret_access_key = os.getenv("CLOUDCUBE_SECRET_ACCESS_KEY")
        if not (url and access_key_id and secret_access_key):
            if any((url, access_key_id, secret_access_key)):
                logger.warning(
                    "CloudCube credentials are incomplete; remote sync disabled"
                )
            return None
        try:
            return cls(
                url=url,
                access_key_id=access_key_id,
                secret_access_key=secret_access_key,
                extra_prefix=extra_prefix,
            )
        except CloudCubeBucketMissingError:
            logger.warning(
                "CloudCube bucket %s does not exist; remote sync disabled", urlparse(url).netloc
            )
            return None
        except CloudCubeForbiddenError:
            logger.warning(
                "CloudCube credentials for bucket %s were rejected; remote sync disabled",
                urlparse(url).netloc,
            )
            return None
        except Exception:
            logger.exception("Failed to initialise CloudCube client")
            return None

    def _ensure_bucket_exists(self) -> None:
        try:
            self._client.head_bucket(Bucket=self.config.bucket)
        except ClientError as exc:
            error_code = exc.response.get("Error", {}).get("Code") if hasattr(exc, "response") else None
            if error_code in ("404", "NoSuchBucket"):
                raise CloudCubeBucketMissingError(self.config.bucket) from exc
            if error_code in ("403", "AccessDenied"):
                raise CloudCubeForbiddenError(self.config.bucket) from exc
            raise
        except BotoCoreError as exc:
            raise CloudCubeBucketMissingError(self.config.bucket) from exc

    def _full_key(self, key: str) -> str:
        cleaned = key.lstrip("/")
        if not self.config.prefix:
            return cleaned
        return f"{self.config.prefix}/{cleaned}" if cleaned else self.config.prefix

    @staticmethod
    def _error_code(exc: ClientError) -> Optional[str]:
        return exc.response.get("Error", {}).get("Code") if hasattr(exc, "response") else None

    @classmethod
    def _is_not_found(cls, exc: ClientError) -> bool:
        return cls._error_code(exc) in ("404", "NoSuchKey")

    @classmethod
    def _is_forbidden(cls, exc: ClientError) -> bool:
        return cls._error_code(exc) in ("403", "AccessDenied")

    def upload_file(self, path: Path, key: str) -> bool:
        try:
            self._client.upload_file(str(path), self.config.bucket, self._full_key(key))
            logger.debug(
                "Uploaded %s to s3://%s/%s", path, self.config.bucket, self._full_key(key)
            )
            return True
        except ClientError as exc:
            if self._is_forbidden(exc):
                logger.warning(
                    "CloudCube upload forbidden for bucket %s; continuing locally", self.config.bucket
                )
                return False
            logger.exception("Failed to upload %s to CloudCube", path)
            return False
        except BotoCoreError:
            logger.exception("Failed to upload %s to CloudCube", path)
            return False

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
            if self._is_not_found(exc):
                logger.info("CloudCube object %s not found; skipping restore", self._full_key(key))
                return False
            if self._is_forbidden(exc):
                logger.warning(
                    "CloudCube access denied for bucket %s; continuing with local data", self.config.bucket
                )
                return False
            logger.exception("Failed to download %s from CloudCube", key)
            return False
        except BotoCoreError:
            logger.exception("Failed to download %s from CloudCube", key)
            return False

    def download_file(self, key: str, destination: Path) -> bool:
        """Alias for :meth:`download_to_file` for API parity."""

        return self.download_to_file(key, destination)

    def download_bytes(self, key: str) -> Optional[bytes]:
        try:
            response = self._client.get_object(Bucket=self.config.bucket, Key=self._full_key(key))
            return response["Body"].read()
        except ClientError as exc:
            if self._is_not_found(exc) or self._is_forbidden(exc):
                return None
            logger.exception("Failed to read %s from CloudCube", key)
            return None
        except BotoCoreError:
            logger.exception("Failed to read %s from CloudCube", key)
            return None
