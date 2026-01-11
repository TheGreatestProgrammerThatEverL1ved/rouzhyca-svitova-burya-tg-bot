"""Storage helpers for optional remote syncing."""

from .r2 import R2Config, R2Storage


CloudCubeStorage = R2Storage

__all__ = ["R2Config", "R2Storage"]
