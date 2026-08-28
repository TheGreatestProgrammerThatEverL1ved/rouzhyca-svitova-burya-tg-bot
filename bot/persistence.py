"""Local JSON storage and optional remote mirroring."""
from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, Optional, Protocol


logger = logging.getLogger(__name__)


class RemoteMirror(Protocol):
    def download_to_file(self, key: str, path: Path) -> bool: ...

    def upload_file(self, path: Path, key: str) -> bool: ...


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
        self._lock = threading.RLock()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def restore(self) -> bool:
        if not self.remote_mirror:
            return False
        try:
            restored = self.remote_mirror.download_to_file(self.remote_key, self.path)
            if restored:
                logger.info("Restored JSON store from remote key %s into %s", self.remote_key, self.path)
            else:
                logger.info("Remote restore unavailable; continuing with local data at %s", self.path)
            return restored
        except Exception:
            logger.exception("Remote restore failed; falling back to local data at %s", self.path)
            return False

    def load(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            if not self.path.exists():
                return None
            with self.path.open("r", encoding="utf-8") as handle:
                payload = json.load(handle)
            if not isinstance(payload, dict):
                raise ValueError("JSON store root must be an object")
            return payload

    def save(self, payload: Dict[str, Any]) -> None:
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
            self._mirror()

    def _mirror(self) -> None:
        if not self.remote_mirror:
            return
        try:
            uploaded = self.remote_mirror.upload_file(self.path, self.remote_key)
            if uploaded:
                logger.info("JSON store mirrored to remote key %s", self.remote_key)
            else:
                logger.warning(
                    "Remote mirror unavailable; local JSON at %s remains committed",
                    self.path,
                )
        except Exception:
            logger.exception(
                "Remote mirror failed; continuing with committed local JSON at %s",
                self.path,
            )
