"""Local JSON storage and optional remote mirroring."""
from __future__ import annotations

import json
import logging
import os
import shutil
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Protocol


logger = logging.getLogger(__name__)


REMOTE_RETRY_DELAYS_SECONDS = (1.0, 5.0, 30.0, 60.0, 300.0)
DEFAULT_REMOTE_DRAIN_TIMEOUT_SECONDS = 10.0
_FAILURE_LOG_INTERVAL_SECONDS = 300.0


class RemoteMirror(Protocol):
    def download_to_file(self, key: str, path: Path) -> bool: ...

    def upload_file(self, path: Path, key: str) -> bool: ...


class RemoteRestoreError(RuntimeError):
    """An invalid remote snapshot has no verified local recovery source."""


@dataclass
class _PendingUpload:
    generation: int
    path: Path
    retry_at: float = 0.0


class RemoteUploadWorker:
    """Serialise latest-only uploads for one remote object on a daemon thread."""

    def __init__(
        self,
        storage: RemoteMirror,
        remote_key: str,
        *,
        retry_delays: tuple[float, ...] = REMOTE_RETRY_DELAYS_SECONDS,
    ) -> None:
        self.storage = storage
        self.remote_key = remote_key
        self.retry_delays = tuple(
            max(float(delay), 0.0) for delay in retry_delays
        ) or (0.0,)
        self._condition = threading.Condition()
        self._accepting = True
        self._closing = False
        self._snapshot_reservations = 0
        self._snapshot_directory: Optional[Path] = None
        self._thread: Optional[threading.Thread] = None
        self._pending: Optional[_PendingUpload] = None
        self._active_generation: Optional[int] = None
        self._requested_generation = 0
        self._synced_generation = 0
        self._abandoned_generation = 0
        self._consecutive_failures = 0
        self._retry_not_before = 0.0
        self._last_failure_log_at = 0.0

    def submit(self, source: Path) -> bool:
        """Queue an immutable snapshot without performing remote I/O in the caller."""

        with self._condition:
            if not self._accepting:
                return False
            self._snapshot_reservations += 1

        snapshot: Optional[Path] = None
        try:
            snapshot = self._copy_snapshot(Path(source))
        except BaseException:
            logger.exception(
                "Could not prepare local snapshot for remote key %s",
                self.remote_key,
            )

        old_pending: Optional[_PendingUpload] = None
        with self._condition:
            self._snapshot_reservations -= 1
            if snapshot is not None:
                self._requested_generation += 1
                old_pending = self._pending
                self._pending = _PendingUpload(
                    generation=self._requested_generation,
                    path=snapshot,
                    retry_at=self._retry_not_before,
                )
                self._ensure_thread_locked()
            self._condition.notify_all()

        if old_pending is not None:
            self._remove_snapshot(old_pending.path)
        return snapshot is not None

    def flush(self, timeout: float) -> bool:
        """Wait up to *timeout* for the latest requested generation to sync."""

        deadline = time.monotonic() + max(float(timeout), 0.0)
        with self._condition:
            target = self._requested_generation
            if self._pending is not None and self._pending.generation <= target:
                self._pending.retry_at = 0.0
            self._condition.notify_all()
            while self._synced_generation < target:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or self._abandoned_generation >= target:
                    return False
                self._condition.wait(remaining)
            return True

    def shutdown(self, timeout: float) -> bool:
        """Stop accepting work and make a bounded attempt to drain the latest state."""

        deadline = time.monotonic() + max(float(timeout), 0.0)
        with self._condition:
            self._accepting = False
            self._closing = True
            if self._pending is not None:
                self._pending.retry_at = 0.0
            self._condition.notify_all()
            while self._snapshot_reservations:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._condition.wait(remaining)
            target = self._requested_generation
            thread = self._thread

        if thread is not None:
            thread.join(max(0.0, deadline - time.monotonic()))
        else:
            self._cleanup_snapshot_directory()

        with self._condition:
            return (
                self._synced_generation >= target
                and self._snapshot_reservations == 0
                and (self._thread is None or not self._thread.is_alive())
            )

    @property
    def generation(self) -> int:
        with self._condition:
            return self._requested_generation

    @property
    def synced_generation(self) -> int:
        with self._condition:
            return self._synced_generation

    @property
    def pending_snapshot_count(self) -> int:
        with self._condition:
            return (
                self._snapshot_reservations
                + int(self._pending is not None)
                + int(self._active_generation is not None)
            )

    @property
    def thread(self) -> Optional[threading.Thread]:
        with self._condition:
            return self._thread

    def _copy_snapshot(self, source: Path) -> Path:
        with self._condition:
            if self._snapshot_directory is None:
                self._snapshot_directory = Path(
                    tempfile.mkdtemp(prefix="bot-remote-mirror-")
                )
            directory = self._snapshot_directory
        descriptor, snapshot_name = tempfile.mkstemp(
            dir=directory,
            prefix=f"{source.name}.",
            suffix=".snapshot",
        )
        os.close(descriptor)
        snapshot = Path(snapshot_name)
        try:
            shutil.copyfile(source, snapshot)
        except BaseException:
            self._remove_snapshot(snapshot)
            raise
        return snapshot

    def _ensure_thread_locked(self) -> None:
        if self._thread is not None:
            return
        safe_key = "".join(
            character if character.isalnum() else "-"
            for character in self.remote_key
        )
        self._thread = threading.Thread(
            target=self._run,
            name=f"remote-mirror-{safe_key}",
            daemon=True,
        )
        self._thread.start()

    def _next_upload(self) -> Optional[_PendingUpload]:
        with self._condition:
            while True:
                if self._pending is not None:
                    delay = 0.0
                    if not self._closing:
                        delay = self._pending.retry_at - time.monotonic()
                    if delay <= 0:
                        item = self._pending
                        self._pending = None
                        self._active_generation = item.generation
                        return item
                    self._condition.wait(delay)
                    continue
                if self._closing and self._snapshot_reservations == 0:
                    return None
                self._condition.wait()

    def _run(self) -> None:
        try:
            while True:
                item = self._next_upload()
                if item is None:
                    return
                self._upload(item)
        except BaseException:
            logger.exception(
                "Unexpected background mirror failure for remote key %s",
                self.remote_key,
            )
            with self._condition:
                self._abandoned_generation = self._requested_generation
                self._condition.notify_all()
        finally:
            self._cleanup_after_worker()

    def _upload(self, item: _PendingUpload) -> None:
        error = None
        error_info = None
        try:
            uploaded = bool(self.storage.upload_file(item.path, self.remote_key))
        except BaseException as exc:
            uploaded = False
            error = exc
            error_info = sys.exc_info()

        discarded_path: Optional[Path] = None
        recovered = False
        retry_delay = 0.0
        with self._condition:
            self._active_generation = None
            if uploaded:
                self._synced_generation = max(
                    self._synced_generation,
                    item.generation,
                )
                recovered = self._consecutive_failures > 0
                self._consecutive_failures = 0
                self._retry_not_before = 0.0
                discarded_path = item.path
            else:
                self._consecutive_failures += 1
                delay_index = min(
                    self._consecutive_failures - 1,
                    len(self.retry_delays) - 1,
                )
                retry_delay = self.retry_delays[delay_index]
                self._retry_not_before = time.monotonic() + retry_delay
                if self._pending is not None:
                    self._pending.retry_at = max(
                        self._pending.retry_at,
                        self._retry_not_before,
                    )
                    discarded_path = item.path
                elif self._closing:
                    self._abandoned_generation = max(
                        self._abandoned_generation,
                        item.generation,
                    )
                    discarded_path = item.path
                else:
                    item.retry_at = self._retry_not_before
                    self._pending = item
            self._condition.notify_all()

        if discarded_path is not None:
            self._remove_snapshot(discarded_path)
        if uploaded:
            logger.info(
                "Background mirror synced generation %s to remote key %s",
                item.generation,
                self.remote_key,
            )
            if recovered:
                logger.info(
                    "Background mirror for remote key %s recovered",
                    self.remote_key,
                )
            return
        self._log_upload_failure(error, error_info, retry_delay)

    def _log_upload_failure(self, error, error_info, retry_delay: float) -> None:
        now = time.monotonic()
        if (
            self._consecutive_failures > 1
            and now - self._last_failure_log_at < _FAILURE_LOG_INTERVAL_SECONDS
        ):
            return
        self._last_failure_log_at = now
        if self._closing:
            suffix = "the latest state could not be drained"
        else:
            suffix = f"will retry in {retry_delay:g} seconds"
        if error is None:
            logger.warning(
                "Background upload returned false for remote key %s; %s",
                self.remote_key,
                suffix,
            )
        else:
            logger.warning(
                "Background upload failed for remote key %s; %s: %s",
                self.remote_key,
                suffix,
                error,
                exc_info=error_info,
            )

    def _cleanup_after_worker(self) -> None:
        with self._condition:
            pending = self._pending
            self._pending = None
            self._active_generation = None
            if pending is not None:
                self._abandoned_generation = max(
                    self._abandoned_generation,
                    pending.generation,
                )
            if self._thread is threading.current_thread():
                self._thread = None
            self._condition.notify_all()
        if pending is not None:
            self._remove_snapshot(pending.path)
        self._cleanup_snapshot_directory()

    @staticmethod
    def _remove_snapshot(path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.exception("Could not remove temporary remote snapshot %s", path)

    def _cleanup_snapshot_directory(self) -> None:
        with self._condition:
            directory = self._snapshot_directory
            self._snapshot_directory = None
        if directory is not None:
            shutil.rmtree(directory, ignore_errors=True)


class JsonStore:
    """Load and atomically save one JSON document, with best-effort mirroring."""

    def __init__(
        self,
        path: Path,
        *,
        remote_mirror: Optional[RemoteMirror] = None,
        remote_key: str,
    ) -> None:
        self.path = path
        self.remote_mirror = remote_mirror
        self.remote_key = remote_key
        self.recovered_from_local = False
        self._lock = threading.RLock()
        self._remote_worker = (
            RemoteUploadWorker(remote_mirror, remote_key) if remote_mirror else None
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def restore(self, *, validate: Optional[Callable[[Dict[str, Any]], Any]] = None) -> bool:
        if not self.remote_mirror:
            return False
        self.recovered_from_local = False
        self._check_restore_target()
        # Private sibling storage avoids fixed .tmp aliases and keeps replacement
        # on the same filesystem. Mirrors never receive the live database path.
        with tempfile.TemporaryDirectory(dir=self.path.parent, prefix=".restore-") as directory:
            candidate = Path(directory) / "candidate.json"
            try:
                restored = self.remote_mirror.download_to_file(self.remote_key, candidate)
            except Exception as exc:
                logger.warning("Remote restore unavailable (%s); continuing locally",
                               type(exc).__name__)
                return False
            if not restored:
                logger.info("Remote restore unavailable; continuing with local data at %s", self.path)
                return False
            try:
                self._check_restore_file(candidate)
                payload = self._read(candidate)
                if validate is not None:
                    validate(payload)
            except Exception as exc:
                # Validation errors may contain private state; log only their type.
                logger.warning("Rejected invalid remote snapshot (%s) for key %s",
                               type(exc).__name__, self.remote_key)
                return self._recover_local(validate, reason="Invalid remote snapshot")
            try:
                self._check_restore_target()
                with candidate.open("rb") as handle:
                    os.fsync(handle.fileno())
                candidate.replace(self.path)
            except OSError as exc:
                logger.warning("Remote snapshot installation failed (%s)",
                               type(exc).__name__)
                return self._recover_local(validate, reason="Remote snapshot installation failed")
            logger.info("Restored validated JSON store from remote key %s into %s",
                        self.remote_key, self.path)
            return True

    def _recover_local(self, validate: Optional[Callable[[Dict[str, Any]], Any]], *, reason: str) -> bool:
        try:
            self._check_restore_target()
            local = self._read(self.path)
            if validate is not None:
                validate(local)
        except Exception as exc:
            message = f"{reason} and no valid local database; refusing startup"
            logger.error("%s (%s)", message, type(exc).__name__)
            raise RemoteRestoreError(message) from None
        self.recovered_from_local = True
        logger.warning("%s; preserving verified local database at %s", reason, self.path)
        return False

    @staticmethod
    def _check_restore_file(path: Path) -> None:
        if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError("Restore storage must be an unlinked regular file")

    def _check_restore_target(self) -> None:
        if any(path.is_symlink() for path in (self.path, *self.path.parents)):
            raise ValueError("Restore storage must not use symlinks")
        if self.path.exists():
            self._check_restore_file(self.path)

    @staticmethod
    def _read(path: Path) -> Dict[str, Any]:
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
        if not isinstance(payload, dict):
            raise ValueError("JSON store root must be an object")
        return payload

    def load(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            if not self.path.exists():
                return None
            return self._read(self.path)

    def save(self, payload: Dict[str, Any], *, mirror: bool = True) -> None:
        with self._lock:
            descriptor, temporary_name = tempfile.mkstemp(
                dir=self.path.parent,
                prefix=f".{self.path.name}.",
                suffix=".tmp",
            )
            temporary_path = Path(temporary_name)
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                    json.dump(payload, handle, indent=2, ensure_ascii=False)
                    handle.flush()
                    os.fsync(handle.fileno())
                temporary_path.replace(self.path)
            except BaseException:
                temporary_path.unlink(missing_ok=True)
                raise
            if mirror:
                self._queue_mirror()

    def wait_for_remote(self, timeout: float) -> bool:
        if self._remote_worker is None:
            return True
        return self._remote_worker.flush(timeout)

    def shutdown_remote(
        self,
        timeout: float = DEFAULT_REMOTE_DRAIN_TIMEOUT_SECONDS,
    ) -> bool:
        if self._remote_worker is None:
            return True
        drained = self._remote_worker.shutdown(timeout)
        if not drained:
            logger.error(
                "Remote key %s was not fully drained during bounded shutdown",
                self.remote_key,
            )
        return drained

    def _queue_mirror(self) -> None:
        if self._remote_worker is None:
            return
        try:
            accepted = self._remote_worker.submit(self.path)
        except BaseException:
            logger.exception(
                "Remote mirror queue failed; local JSON at %s remains committed",
                self.path,
            )
            return
        if not accepted:
            logger.warning(
                "Remote mirror did not accept committed local JSON at %s",
                self.path,
            )
