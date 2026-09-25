"""Role membership against a committed game-state snapshot."""
from __future__ import annotations

import logging
import os
from typing import Any, Mapping

from .config import BotConfig, _parse_admin_ids


logger = logging.getLogger(__name__)


def env_role_ids(role: str) -> set[int]:
    env_name = "SYSADMIN_IDS" if role == "sysadmin" else "ADMIN_IDS"
    value = os.environ.get(env_name)
    if not value:
        return set()
    try:
        return set(_parse_admin_ids(value, source=env_name))
    except ValueError:
        logger.warning("Ignoring invalid %s value in environment: %s", env_name, value)
        return set()


def role_ids_from_state(role: str, config: BotConfig | None, state: Mapping[str, Any]) -> set[int]:
    config_admins = set(getattr(config, "admins", []) or [])
    config_sysadmins = set(getattr(config, "sysadmins", []) or [])
    try:
        db_admins = {int(value) for value in state.get("admins", [])}
        db_sysadmins = {int(value) for value in state.get("sysadmins", [])}
    except (TypeError, ValueError):
        db_admins = set()
        db_sysadmins = set()
    use_env = not db_sysadmins
    if role == "admin":
        result = db_admins | db_sysadmins | config_admins | config_sysadmins
        if use_env:
            result |= env_role_ids("admin") | env_role_ids("sysadmin")
        return result
    if role == "sysadmin":
        result = db_sysadmins | config_sysadmins
        if use_env:
            result |= env_role_ids("sysadmin")
        return result
    raise ValueError(f"unknown role: {role}")
