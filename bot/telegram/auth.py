"""Authorization queries shared by Telegram adapters."""
from __future__ import annotations

from typing import Optional

from ..config import BotConfig
from ..database import Database
from ..roles import env_role_ids, role_ids_from_state


def role_ids(role: str, config: BotConfig, db: Optional[Database] = None) -> set[int]:
    try:
        state = db.snapshot() if db is not None else {}
        return role_ids_from_state(role, config, state)
    except Exception:
        return role_ids_from_state(role, config, {})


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
