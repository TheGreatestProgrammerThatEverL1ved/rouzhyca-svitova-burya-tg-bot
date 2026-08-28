"""Authorization queries shared by Telegram adapters."""
from __future__ import annotations

import logging
import os
from typing import Optional

from ..config import BotConfig, _parse_admin_ids
from ..database import Database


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


def role_ids(role: str, config: BotConfig, db: Optional[Database] = None) -> set[int]:
    config_admins = set(getattr(config, "admins", []) or [])
    config_sysadmins = set(getattr(config, "sysadmins", []) or [])
    db_admins: set[int] = set()
    db_sysadmins: set[int] = set()
    if db is not None:
        try:
            db_admins = {int(value) for value in db.list_admins()}
            db_sysadmins = {int(value) for value in db.list_sysadmins()}
        except Exception:
            pass
    use_env = db is None or not db_sysadmins
    if role == "admin":
        result = db_admins | db_sysadmins | config_admins | config_sysadmins
        if use_env:
            result |= env_role_ids("admin") | env_role_ids("sysadmin")
        return result
    result = db_sysadmins | config_sysadmins
    if use_env:
        result |= env_role_ids("sysadmin")
    return result


def is_admin(user_id: int, config: BotConfig, db: Optional[Database] = None) -> bool:
    return user_id in role_ids("admin", config, db)


def is_sysadmin(user_id: int, config: BotConfig, db: Optional[Database] = None) -> bool:
    return user_id in role_ids("sysadmin", config, db)


def bootstrap_roles(config: BotConfig, db: Database) -> None:
    """Seed persisted roles only while their corresponding database list is empty."""
    try:
        db_sysadmins = {int(user_id) for user_id in db.list_sysadmins()}
        db_admins = {int(user_id) for user_id in db.list_admins()}
    except Exception:
        return

    fallback_sysadmins = set(getattr(config, "sysadmins", []) or [])
    fallback_sysadmins.update(env_role_ids("sysadmin"))
    fallback_admins = set(getattr(config, "admins", []) or [])
    fallback_admins.update(env_role_ids("admin"))

    if not db_sysadmins:
        for user_id in sorted(fallback_sysadmins):
            db.add_sysadmin(user_id)
    if not db_admins:
        for user_id in sorted(fallback_admins):
            db.add_admin(user_id)


def active_role_ids(role: str, config: BotConfig, db: Database) -> set[int]:
    return role_ids(role, config, db)


def locked_role_ids(role: str, config: BotConfig, db: Database) -> set[int]:
    locked = set(env_role_ids("sysadmin"))
    locked.update(getattr(config, "sysadmins", []) or [])
    if role == "admin":
        locked.update(getattr(config, "admins", []) or [])
        try:
            locked.update(int(user_id) for user_id in db.list_sysadmins())
        except Exception:
            pass
    return locked
