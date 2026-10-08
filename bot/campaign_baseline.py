"""Isolated campaign snapshots; never operate on active storage."""
from pathlib import Path
import tempfile

from .config import BotConfig
from .database import Database, initialise_from_config
from .i18n import I18nManager
from .runtime_config import RuntimeConfig


def build_campaign_baseline(config: BotConfig, *, sanitize: bool = True) -> dict:
    config = config.copy(deep=True)
    if sanitize:
        config.admins = []
        config.sysadmins = []
        config.registration_password = None
        config.seed_players = []
    with tempfile.TemporaryDirectory(prefix="campaign-baseline-") as directory:
        db = Database(path=Path(directory) / "database.json", remote_mirror=None,
                      default_language=config.default_language, enable_i18n=config.enable_i18n)
        RuntimeConfig(config, db, I18nManager(config)).initialise()
        initialise_from_config(config, db)
        return db.snapshot()
