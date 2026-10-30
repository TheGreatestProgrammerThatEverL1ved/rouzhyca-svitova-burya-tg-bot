"""Exclusive local ownership of every mode in one bot storage directory.

Never unlink the lock file: a second inode would split the ownership domain.
This is deliberately NOT a multi-host or remote-storage lock.
"""
from __future__ import annotations

import fcntl
import os
from pathlib import Path
import stat
from itertools import combinations
import logging

logger = logging.getLogger(__name__)


class ProcessOwnershipError(RuntimeError):
    pass


class DatabaseSetOwnership:
    def __init__(self, directory: Path) -> None:
        directory = Path(directory).absolute()
        if any(part.is_symlink() for part in (directory, *directory.parents)):
            raise ProcessOwnershipError("Database storage must not use symlinks")
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / ".bot-instance.lock"
        self._fd: int | None = None
        self._pid = os.getpid()
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ProcessOwnershipError("Unsafe database ownership file")
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                logger.error("Private WT delivery incident code=process_ownership_unavailable")
                raise ProcessOwnershipError("Database set already has a local owner") from None
            self._fd = fd
            if not self.held:
                raise ProcessOwnershipError("Database ownership file changed")
        except BaseException:
            os.close(fd)
            self._fd = None
            raise

    @property
    def held(self) -> bool:
        if self._fd is None or self._pid != os.getpid():
            return False
        try:
            info, linked = os.fstat(self._fd), self.path.lstat()
            return (not stat.S_ISLNK(linked.st_mode) and linked.st_nlink == 1
                    and (info.st_dev, info.st_ino) == (linked.st_dev, linked.st_ino))
        except OSError:
            return False

    def close(self) -> None:
        fd, self._fd = getattr(self, "_fd", None), None
        if fd is not None:
            # Closing also releases the lock on abnormal process termination.
            os.close(fd)

    def validate_storage(self, database_path: Path) -> None:
        paths = (database_path, *(database_path.with_name(name) for name in (
            "testing_database.json", "testing_baseline.json", "showcase_database.json",
            "showcase_baseline.json", "testing_backups", "showcase_backups")), self.path)
        if any(path.is_symlink() for path in paths):
            raise ValueError("Restore storage must not use symlinks")
        for left, right in combinations(paths, 2):
            if left.resolve() == right.resolve() or (left.exists() and right.exists() and left.samefile(right)):
                raise ProcessOwnershipError("Database ownership and mode storage must be separate")

    def __del__(self) -> None:
        self.close()
