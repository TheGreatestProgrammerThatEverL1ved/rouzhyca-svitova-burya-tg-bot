"""Lightweight R2 (S3) helper for uploading and downloading objects."""
from __future__ import annotations

import logging
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import boto3
from botocore.client import Config
from botocore.exceptions import BotoCoreError, ClientError

logger = logging.getLogger(__name__)

R2_CONNECT_TIMEOUT_SECONDS = 3
R2_READ_TIMEOUT_SECONDS = 10
R2_RETRY_MODE = "standard"
R2_TOTAL_ATTEMPTS = 3

@dataclass(frozen=True)
class R2Config:
    account_id: str
    bucket: str
    access_key_id: str
    secret_access_key: str
    endpoint_url: Optional[str] = None
    region: str = "auto"
    prefix: str = ""

    @property
    def resolved_endpoint_url(self) -> str:
        if self.endpoint_url:
            return self.endpoint_url
        return f"https://{self.account_id}.r2.cloudflarestorage.com"


class R2BucketMissingError(RuntimeError):
    """Raised when the configured R2 bucket cannot be found."""


class R2ForbiddenError(RuntimeError):
    """Raised when the R2 credentials are rejected (HTTP 403)."""


class R2Storage:
    """Thin wrapper around R2 for storing bot data."""

    def __init__(
        self,
        *,
        account_id: str,
        bucket: str,
        access_key_id: str,
        secret_access_key: str,
        endpoint_url: Optional[str] = None,
        region: str = "auto",
        prefix: Optional[str] = None,
    ) -> None:
        self.config = R2Config(
            account_id=account_id,
            bucket=bucket,
            access_key_id=access_key_id,
            secret_access_key=secret_access_key,
            endpoint_url=endpoint_url,
            region=region or "auto",
            prefix=prefix or "",
        )
        self.base_prefix = self.config.prefix
        session = boto3.session.Session()
        client_config = Config(
            signature_version="s3v4",
            connect_timeout=R2_CONNECT_TIMEOUT_SECONDS,
            read_timeout=R2_READ_TIMEOUT_SECONDS,
            retries={
                "mode": R2_RETRY_MODE,
                "total_max_attempts": R2_TOTAL_ATTEMPTS,
            },
        )
        self._client = session.client(
            "s3",
            aws_access_key_id=self.config.access_key_id,
            aws_secret_access_key=self.config.secret_access_key,
            region_name=self.config.region or "auto",
            endpoint_url=self.config.resolved_endpoint_url,
            config=client_config,
        )
        self._ensure_bucket_exists()
        prefix_display = self.base_prefix.strip("/") if self.base_prefix else "<root>"
        logger.info(
            "Initialised R2 storage for bucket %s with prefix %s",
            self.config.bucket,
            prefix_display,
        )

    @classmethod
    def from_env(cls) -> Optional["R2Storage"]:
        account_id = os.getenv("R2_ACCOUNT_ID")
        access_key_id = os.getenv("R2_ACCESS_KEY_ID")
        secret_access_key = os.getenv("R2_SECRET_ACCESS_KEY")
        bucket = os.getenv("R2_BUCKET")
        endpoint_url = os.getenv("R2_ENDPOINT_URL")
        region = os.getenv("R2_REGION") or "auto"
        prefix = os.getenv("R2_PREFIX")
        required = (account_id, access_key_id, secret_access_key, bucket)
        if not all(required):
            if any(required):
                logger.warning("R2 credentials are incomplete; remote sync disabled")
            return None
        try:
            storage = cls(
                account_id=account_id,
                access_key_id=access_key_id,
                secret_access_key=secret_access_key,
                bucket=bucket,
                endpoint_url=endpoint_url,
                region=region,
                prefix=prefix,
            )
            logger.info(
                "Initialised R2 client from environment for bucket %s", storage.config.bucket
            )
            return storage
        except R2BucketMissingError as exc:
            logger.warning("R2 bucket %s does not exist; remote sync disabled", str(exc))
            return None
        except R2ForbiddenError as exc:
            logger.warning(
                "R2 credentials for bucket %s were rejected; remote sync disabled",
                str(exc),
            )
            return None
        except Exception:
            logger.exception("Failed to initialise R2 client")
            return None

    def _ensure_bucket_exists(self) -> None:
        bucket = self.config.bucket
        self._log_request("HEAD Bucket")
        logger.debug("Checking R2 bucket availability", extra={"bucket": bucket})
        try:
            self._client.head_bucket(Bucket=bucket)
        except ClientError as exc:
            self._log_response_error("HEAD Bucket", exc)
            error_code = self._error_code(exc)
            if error_code in ("404", "NoSuchBucket"):
                raise R2BucketMissingError(bucket) from exc
            if error_code in ("403", "AccessDenied"):
                logger.info(
                    "R2 bucket %s denied HEAD access; continuing with object-level operations",
                    bucket,
                )
                return
            raise
        except BotoCoreError as exc:
            self._log_response_error("HEAD Bucket", exc)
            raise R2BucketMissingError(bucket) from exc

    def _normalise_key(self, key: str) -> str:
        cleaned = key.lstrip("/")
        prefix = self.base_prefix.strip("/") if self.base_prefix else ""
        if not prefix:
            return cleaned
        full_prefix = f"{prefix}/"
        if not cleaned:
            return prefix
        if cleaned == prefix:
            return prefix
        if cleaned.startswith(f"{prefix}/"):
            return cleaned
        return f"{full_prefix}{cleaned}"

    def object_key(self, filename: str) -> str:
        """Build an object key combining the base prefix with the filename."""
        return self._normalise_key(filename)

    def _log_request(self, operation: str, *, key: Optional[str] = None) -> None:
        target = f"s3://{self.config.bucket}/{key}" if key else f"s3://{self.config.bucket}"
        logger.info("R2 request: %s %s", operation, target)

    def _log_response_error(
        self, operation: str, exc: Exception, *, key: Optional[str] = None
    ) -> None:
        target = f"s3://{self.config.bucket}/{key}" if key else f"s3://{self.config.bucket}"
        if isinstance(exc, ClientError) and hasattr(exc, "response"):
            err = exc.response.get("Error", {})
            code = err.get("Code") or exc.__class__.__name__
            message = err.get("Message") or str(exc)
        else:
            code = exc.__class__.__name__
            message = str(exc)
        logger.warning("R2 response: %s %s -> %s (%s)", operation, target, code, message)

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
        bucket = self.config.bucket
        full_key = self._normalise_key(key)
        self._log_request("PUT Object", key=full_key)
        logger.debug(
            "Uploading file to R2",
            extra={"bucket": bucket, "key": full_key, "path": str(path)},
        )
        try:
            self._client.upload_file(str(path), bucket, full_key)
            logger.debug("Uploaded %s to s3://%s/%s", path, bucket, full_key)
            return True
        except ClientError as exc:
            self._log_response_error("PUT Object", exc, key=full_key)
            if self._is_forbidden(exc):
                logger.warning(
                    "R2 upload forbidden for bucket %s; continuing locally", bucket
                )
                return False
            logger.exception("Failed to upload %s to R2", path)
            return False
        except BotoCoreError as exc:
            self._log_response_error("PUT Object", exc, key=full_key)
            logger.exception("Failed to upload %s to R2", path)
            return False

    def download_to_file(self, key: str, destination: Path) -> bool:
        destination.parent.mkdir(parents=True, exist_ok=True)
        bucket = self.config.bucket
        full_key = self._normalise_key(key)
        candidate_keys = (full_key, f"/{full_key}")
        for candidate_key in candidate_keys:
            self._log_request("GET Object", key=candidate_key)
            logger.debug(
                "Downloading file from R2",
                extra={
                    "bucket": bucket,
                    "key": candidate_key,
                    "destination": str(destination),
                },
            )
            try:
                with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".r2-download-") as directory:
                    tmp_path = Path(directory) / "download"
                    self._client.download_file(bucket, candidate_key, str(tmp_path))
                    if tmp_path.is_symlink() or not tmp_path.is_file() or tmp_path.stat().st_nlink != 1:
                        raise ValueError("R2 download must be an unlinked regular file")
                    tmp_path.replace(destination)
                logger.debug(
                    "Downloaded s3://%s/%s to %s", bucket, candidate_key, destination
                )
                return True
            except ClientError as exc:
                self._log_response_error("GET Object", exc, key=candidate_key)
                if self._is_not_found(exc):
                    continue
                if self._is_forbidden(exc):
                    logger.warning(
                        "R2 access denied for bucket %s; continuing with local data",
                        bucket,
                    )
                    return False
                logger.exception("Failed to download %s from R2", key)
                return False
            except BotoCoreError as exc:
                self._log_response_error("GET Object", exc, key=candidate_key)
                logger.exception("Failed to download %s from R2", key)
                return False
        logger.info("R2 object %s not found; skipping restore", full_key)
        return False

    def download_file(self, key: str, destination: Path) -> bool:
        """Alias for :meth:`download_to_file` for API parity."""

        return self.download_to_file(key, destination)

    def download_bytes(self, key: str) -> Optional[bytes]:
        full_key = self._normalise_key(key)
        self._log_request("GET Object (bytes)", key=full_key)
        try:
            response = self._client.get_object(Bucket=self.config.bucket, Key=full_key)
            return response["Body"].read()
        except ClientError as exc:
            self._log_response_error("GET Object (bytes)", exc, key=full_key)
            if self._is_not_found(exc) or self._is_forbidden(exc):
                return None
            logger.exception("Failed to read %s from R2", key)
            return None
        except BotoCoreError as exc:
            self._log_response_error("GET Object (bytes)", exc, key=full_key)
            logger.exception("Failed to read %s from R2", key)
            return None
