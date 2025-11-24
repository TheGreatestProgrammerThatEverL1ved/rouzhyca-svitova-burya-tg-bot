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
    @staticmethod
    def _parse_cloudcube_url(url: str) -> tuple[str, str]:
        """
        Parse CloudCube URL to extract bucket and prefix.

        Supported formats:

        Virtual-hosted style (requested):
          https://BUCKETNAME.s3.amazonaws.com/CUBENAME[/optional/prefix]

        For CloudCube service endpoints (cloud-cube.s3.amazonaws.com or
        cloud-cube-<region>.s3.amazonaws.com) the first path segment is the
        real bucket name and must be stripped from the returned prefix.
        For normal virtual-hosted endpoints the bucket comes from the hostname.
        """
        parsed = urlparse(url)
        hostname = parsed.hostname
        if not hostname:
            raise ValueError(f"CloudCube URL is malformed: {url}")

        path_segments = [segment for segment in parsed.path.split("/") if segment]
        host_parts = hostname.split(".")

        # CloudCube service endpoint: cloud-cube[(-region)].s3.amazonaws.com
        if host_parts and host_parts[0].startswith("cloud-cube") and len(host_parts) >= 3 and host_parts[1] == "s3" and "amazonaws" in host_parts[2]:
            # The real bucket name is the first path segment; the prefix is the rest.
            if not path_segments:
                raise ValueError(f"CloudCube URL must include bucket name in path: {url}")
            # keep the service host as the "bucket" returned by this parser,
            # but strip the real bucket (first path segment) from the prefix.
            bucket = host_parts[0]
            prefix = "/".join(path_segments[1:]) if len(path_segments) > 1 else ""
            return bucket, prefix

        # Virtual-hosted-style endpoint: <bucket>.s3.amazonaws.com
        if len(host_parts) >= 3 and host_parts[1] == "s3" and host_parts[2] == "amazonaws":
            bucket = host_parts[0]
            # By default keep all path segments as prefix.
            # However, some CloudCube URLs include a leading "cube name" segment
            # that should be stripped from the returned prefix. Use a small
            # heuristic: if the first segment looks like a cube identifier
            # (contains a dash or starts with "cube-"), strip it.
            if path_segments:
                first = path_segments[0]
                is_cube_like = "-" in first or first.startswith("cube-")
                if is_cube_like:
                    prefix = "/".join(path_segments[1:]) if len(path_segments) > 1 else ""
                else:
                    prefix = "/".join(path_segments)
            else:
                prefix = ""
            return bucket, prefix

        # Path-style endpoint: s3.amazonaws.com/<bucket>/prefix
        if not path_segments:
            raise ValueError(f"CloudCube URL must include bucket name in path: {url}")

        bucket = path_segments[0]
        prefix = "/".join(path_segments[1:]) if len(path_segments) > 1 else ""

        return bucket, prefix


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
