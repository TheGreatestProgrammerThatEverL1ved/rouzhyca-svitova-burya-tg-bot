"""Lightweight CloudCube (S3) helper for uploading and downloading objects."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse, parse_qsl, unquote
import boto3
from botocore.client import Config
from botocore.exceptions import BotoCoreError, ClientError

logger = logging.getLogger(__name__)


def _extract_region(url: str) -> str:
    """Extract AWS region from CloudCube URL or bucket name."""

    parsed = urlparse(url)
    hostname = parsed.netloc.split(":", 1)[0]  # Strip port if present

    # CloudCube uses cloud-cube.s3.amazonaws.com (us-east-1)
    # or cloud-cube-{region}.s3.amazonaws.com for other regions
    parts = hostname.split(".")

    # Pattern: cloud-cube-{region}.s3.amazonaws.com
    if parts[0].startswith("cloud-cube-") and len(parts[0]) > len("cloud-cube-"):
        region_suffix = parts[0][len("cloud-cube-"):]
        if region_suffix:
            # Map common CloudCube region codes to AWS regions
            region_map = {
                "eu": "eu-west-1",
                "us": "us-east-1",
                "ap": "ap-southeast-1",
            }
            return region_map.get(region_suffix, region_suffix)

    # Pattern: cloud-cube.s3.amazonaws.com means us-east-1 (default)
    if parts[0] == "cloud-cube" and "s3.amazonaws.com" in hostname:
        return "us-east-1"

    # Pattern: s3-{region}.amazonaws.com or s3.{region}.amazonaws.com
    if len(parts) >= 3:
        if parts[0].startswith("s3-"):
            return parts[0][3:]  # Extract region after "s3-"
        elif parts[0] == "s3" and parts[1] not in ("amazonaws", ""):
            return parts[1]  # Region between s3 and amazonaws

    return "us-east-1"  # Default fallback


@dataclass(frozen=True)
class CloudCubeConfig:
    bucket: str
    prefix: str
    region: str = "us-east-1"
    access_key: Optional[str] = None
    secret_key: Optional[str] = None

    @classmethod
    def from_url(
        cls,
        url: str,
        *,
        extra_prefix: str | None = None,
    ) -> "CloudCubeConfig":
        if not url:
            raise ValueError("CloudCube URL is required")
        parsed = urlparse(url)
        if not parsed.scheme or not parsed.hostname:
            raise ValueError("CloudCube URL is malformed")
        access_key = unquote(parsed.username) if parsed.username else None
        secret_key = unquote(parsed.password) if parsed.password else None
        bucket, prefix = cls._parse_cloudcube_url(url)
        if extra_prefix:
            extra = extra_prefix.strip("/")
            prefix = "/".join(part for part in (prefix, extra) if part)
        query = dict(parse_qsl(parsed.query))
        region = query.get("region") or _extract_region(url)
        return cls(
            access_key=access_key,
            secret_key=secret_key,
            bucket=bucket,
            region=region,
            prefix=prefix,
        )

    @staticmethod
    def _parse_cloudcube_url(url: str) -> tuple[str, str]:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            raise ValueError("CloudCube URL must include http or https scheme")
        if not parsed.hostname:
            raise ValueError("CloudCube URL must include a hostname")
        hostname = parsed.hostname
        bucket: str
        if ".s3." in hostname:
            bucket = hostname.split(".s3.", 1)[0]
        elif hostname.endswith("cloud-cube.net"):
            bucket = hostname.split(".", 1)[0]
        else:
            raise ValueError("CloudCube URL must point to an S3 endpoint")
        if not bucket:
            raise ValueError("CloudCube URL must specify a bucket")
        base_prefix = parsed.path.strip("/")
        if not base_prefix:
            raise ValueError("CloudCube URL must include the cube folder path")
        return bucket, base_prefix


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

        # Extract region from bucket name or URL for proper endpoint configuration
        # CloudCube buckets typically follow: cloud-cube-{region} (e.g., cloud-cube-eu)
        region = self.config.region or _extract_region(url)
        
        client_config = Config(signature_version="s3v4")
        client_kwargs = {
            "aws_access_key_id": access_key_id,
            "aws_secret_access_key": secret_access_key,
            "config": client_config,
        }
        
        if region:
            client_kwargs["region_name"] = region
            
        self._client = session.client("s3", **client_kwargs)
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
            storage = cls(
                url=url,
                access_key_id=access_key_id,
                secret_access_key=secret_access_key,
                extra_prefix=extra_prefix,
            )
            logger.info(
                "Initialised CloudCube client from environment for bucket %s", storage.config.bucket
            )
            return storage
        except CloudCubeBucketMissingError as exc:
            logger.warning(
                "CloudCube bucket %s does not exist; remote sync disabled", str(exc)
            )
            return None
        except CloudCubeForbiddenError as exc:
            logger.warning(
                "CloudCube credentials for bucket %s were rejected; remote sync disabled",
                str(exc),
            )
            return None
        except Exception:
            logger.exception("Failed to initialise CloudCube client")
            return None

    def _ensure_bucket_exists(self) -> None:
        bucket = self.config.bucket
        self._log_request("HEAD Bucket")
        logger.debug("Checking CloudCube bucket availability", extra={"bucket": bucket})
        try:
            self._client.head_bucket(Bucket=bucket)
        except ClientError as exc:
            self._log_response_error("HEAD Bucket", exc)
            error_code = self._error_code(exc)
            if error_code in ("404", "NoSuchBucket"):
                raise CloudCubeBucketMissingError(bucket) from exc
            if error_code in ("403", "AccessDenied"):
                logger.info(
                    "CloudCube bucket %s denied HEAD access; continuing with object-level operations",
                    bucket,
                )
                return
            raise
        except BotoCoreError as exc:
            self._log_response_error("HEAD Bucket", exc)
            raise CloudCubeBucketMissingError(bucket) from exc

    def _full_key(self, key: str) -> str:
        cleaned = key.lstrip("/")
        if not self.config.prefix:
            return cleaned
        return f"{self.config.prefix}/{cleaned}" if cleaned else self.config.prefix

    def _log_request(self, operation: str, *, key: Optional[str] = None) -> None:
        target = f"s3://{self.config.bucket}/{key}" if key else f"s3://{self.config.bucket}"
        logger.info("CloudCube request: %s %s", operation, target)

    def _log_response_error(self, operation: str, exc: Exception, *, key: Optional[str] = None) -> None:
        target = f"s3://{self.config.bucket}/{key}" if key else f"s3://{self.config.bucket}"
        if isinstance(exc, ClientError) and hasattr(exc, "response"):
            err = exc.response.get("Error", {})
            code = err.get("Code") or exc.__class__.__name__
            message = err.get("Message") or str(exc)
        else:
            code = exc.__class__.__name__
            message = str(exc)
        logger.warning("CloudCube response: %s %s -> %s (%s)", operation, target, code, message)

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
        full_key = self._full_key(key)
        self._log_request("PUT Object", key=full_key)
        logger.debug(
            "Uploading file to CloudCube",
            extra={"bucket": bucket, "key": full_key, "path": str(path)},
        )
        try:
            self._client.upload_file(str(path), bucket, full_key)
            logger.debug(
                "Uploaded %s to s3://%s/%s", path, bucket, full_key
            )
            return True
        except ClientError as exc:
            self._log_response_error("PUT Object", exc, key=full_key)
            if self._is_forbidden(exc):
                logger.warning(
                    "CloudCube upload forbidden for bucket %s; continuing locally", bucket
                )
                return False
            logger.exception("Failed to upload %s to CloudCube", path)
            return False
        except BotoCoreError as exc:
            self._log_response_error("PUT Object", exc, key=full_key)
            logger.exception("Failed to upload %s to CloudCube", path)
            return False

    def download_to_file(self, key: str, destination: Path) -> bool:
        destination.parent.mkdir(parents=True, exist_ok=True)
        bucket = self.config.bucket
        full_key = self._full_key(key)
        self._log_request("GET Object", key=full_key)
        logger.debug(
            "Downloading file from CloudCube",
            extra={"bucket": bucket, "key": full_key, "destination": str(destination)},
        )
        try:
            tmp_path = destination.with_suffix(destination.suffix + ".tmp")
            self._client.download_file(bucket, full_key, str(tmp_path))
            tmp_path.replace(destination)
            logger.debug(
                "Downloaded s3://%s/%s to %s", bucket, full_key, destination
            )
            return True
        except ClientError as exc:
            self._log_response_error("GET Object", exc, key=full_key)
            if self._is_not_found(exc):
                logger.info("CloudCube object %s not found; skipping restore", full_key)
                return False
            if self._is_forbidden(exc):
                logger.warning(
                    "CloudCube access denied for bucket %s; continuing with local data", bucket
                )
                return False
            logger.exception("Failed to download %s from CloudCube", key)
            return False
        except BotoCoreError as exc:
            self._log_response_error("GET Object", exc, key=full_key)
            logger.exception("Failed to download %s from CloudCube", key)
            return False

    def download_file(self, key: str, destination: Path) -> bool:
        """Alias for :meth:`download_to_file` for API parity."""

        return self.download_to_file(key, destination)

    def download_bytes(self, key: str) -> Optional[bytes]:
        full_key = self._full_key(key)
        self._log_request("GET Object (bytes)", key=full_key)
        try:
            response = self._client.get_object(Bucket=self.config.bucket, Key=full_key)
            return response["Body"].read()
        except ClientError as exc:
            self._log_response_error("GET Object (bytes)", exc, key=full_key)
            if self._is_not_found(exc) or self._is_forbidden(exc):
                return None
            logger.exception("Failed to read %s from CloudCube", key)
            return None
        except BotoCoreError as exc:
            self._log_response_error("GET Object (bytes)", exc, key=full_key)
            logger.exception("Failed to read %s from CloudCube", key)
            return None
