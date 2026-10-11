"""Role edits must not promote sandbox authority into deployment configuration."""
from datetime import datetime, timedelta, timezone
import importlib
import json
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from bot.config import DEFAULT_CONFIG, load_config
from bot.database import Database
from bot.i18n import I18nManager
from bot.runtime_config import RuntimeConfig
from bot.runtime_database import RuntimeDatabaseManager
from bot.telegram import auth, sysadmin_roles

main = importlib.import_module("bot.main")
BOOTSTRAP_ADMIN = 90
BOOTSTRAP_SYSADMIN = 91
NORMAL_ADMIN = 92
NORMAL_SYSADMIN = 93
TARGET = 501


@pytest.fixture
def environment(tmp_path, monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "123:offline")
    monkeypatch.setenv("ADMIN_IDS", str(BOOTSTRAP_ADMIN))
    monkeypatch.setenv("SYSADMIN_IDS", str(BOOTSTRAP_SYSADMIN))
    monkeypatch.setenv("REGISTRATION_PASSWORD", "")
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps({**DEFAULT_CONFIG, "enable_i18n": True}))
    env_path = tmp_path / ".env"
    env_path.write_text("ADMIN_IDS=90\nSYSADMIN_IDS=91\n")
    find = Mock(return_value=str(env_path))
    set_key = Mock()
    persist = Mock(wraps=sysadmin_roles._persist_environment_variable)
    monkeypatch.setattr(sysadmin_roles, "find_dotenv", find)
    monkeypatch.setattr(sysadmin_roles, "set_key", set_key)
    monkeypatch.setattr(sysadmin_roles, "_persist_environment_variable", persist)
    audit = Mock()
    monkeypatch.setattr(sysadmin_roles, "game_logger", audit)
    config = load_config(config_path)
    normal = Database(path=tmp_path / "database.json", remote_mirror=None,
                      enable_i18n=True)
    auth.bootstrap_roles(config, normal)
    normal.add_admin(NORMAL_ADMIN)
    normal.add_sysadmin(NORMAL_SYSADMIN)
    runtime = RuntimeConfig(config, normal, I18nManager(config))
    runtime.initialise()
    manager = RuntimeDatabaseManager(normal, config, runtime)
    application = SimpleNamespace(bot_data={
        "config": config, "db": normal, "i18n": runtime.i18n,
        "runtime_config": runtime, "database_manager": manager,
    }, user_data={})
    return SimpleNamespace(manager=manager, app=application, config=config,
                           config_path=config_path, env_path=env_path,
                           find=find, set_key=set_key, persist=persist, audit=audit)


def _context(env, actor=BOOTSTRAP_SYSADMIN):
    return SimpleNamespace(
        application=env.app,
        user_data=env.app.user_data.setdefault(actor, {}),
        bot=SimpleNamespace(send_message=AsyncMock(), edit_message_text=AsyncMock()),
        job_queue=SimpleNamespace(jobs=Mock(return_value=()), run_once=Mock()),
    )


def _query(actor=BOOTSTRAP_SYSADMIN):
    return SimpleNamespace(
        from_user=SimpleNamespace(id=actor, full_name=str(actor), username=None),
        message=SimpleNamespace(chat_id=actor, message_id=1,
                                date=datetime.now(timezone.utc) + timedelta(seconds=5),
                                edit_date=None),
        answer=AsyncMock(), edit_message_text=AsyncMock(),
    )


async def _route(context, query, data):
    query.data = data
    await main.handle_callback(SimpleNamespace(callback_query=query), context)


def _callbacks(query):
    return [button.callback_data for row in query.edit_message_text.await_args.kwargs[
        "reply_markup"].inline_keyboard for button in row]


async def _toggle(env, role, target=TARGET, *, actor=BOOTSTRAP_SYSADMIN):
    context, query = _context(env, actor), _query(actor)
    await _route(context, query, "menu:sysadmin")
    await _route(context, query, "sysadmin:assign_roles")
    await _route(context, query, f"sysadmin:assign_roles:{role}")
    callback = next(value for value in _callbacks(query)
                    if value == f"sysadmin:assign_roles:{role}:toggle:{target}")
    await _route(context, query, callback)
    return query


def _deployment(env):
    return (env.manager.normal.snapshot(), env.manager.normal.path.read_bytes(),
            {key: os.environ.get(key) for key in ("ADMIN_IDS", "SYSADMIN_IDS")},
            env.env_path.read_bytes(), env.config_path.read_bytes(),
            list(env.config.admins), list(env.config.sysadmins),
            env.manager.bootstrap_config.copy(deep=True))


def _assert_sandbox_only(env, before):
    assert _deployment(env) == before
    env.persist.assert_not_called()
    env.find.assert_not_called()
    env.set_key.assert_not_called()
    assert not auth.is_admin(TARGET, env.config, env.manager.normal)
    assert not auth.is_sysadmin(TARGET, env.config, env.manager.normal)


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["testing", "showcase"])
@pytest.mark.parametrize("role", ["admin", "sysadmin"])
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_routed_sandbox_assign_remove_reload_and_three_mode_isolation(
        environment, mode, role, language):
    env = environment
    manager = env.manager
    before = _deployment(env)
    manager.switch(env.app, mode=mode, actor_user_id=BOOTSTRAP_SYSADMIN)
    db = manager.active
    db.register_player(TARGET)
    db.register_player(BOOTSTRAP_SYSADMIN)
    db.set_player_language(BOOTSTRAP_SYSADMIN, language)
    assigned = await _toggle(env, role)
    translate = manager.runtime.i18n.get_translator(language)
    assert assigned.answer.await_args.args[0] == translate(
        "sysadmin_roles", "role_assigned",
        role=translate("sysadmin_roles", f"{role}_label"), user=TARGET)
    assert db.list_admins() == ([TARGET] if role == "admin" else [])
    assert set(db.list_sysadmins()) == ({BOOTSTRAP_SYSADMIN, TARGET}
                                        if role == "sysadmin" else {BOOTSTRAP_SYSADMIN})
    assert auth.is_admin(TARGET, env.config, db)
    assert auth.is_sysadmin(TARGET, env.config, db) is (role == "sysadmin")
    assert TARGET not in auth.locked_role_ids(role, env.config, db)
    event = env.audit.info.call_args.kwargs["extra"]["event"]
    assert event["action"] == f"sysadmin_{role}_add"
    assert event["metadata"]["database_mode"] == mode
    assert Database(path=db.path, remote_mirror=None).snapshot() == db.snapshot()
    _assert_sandbox_only(env, before)

    other_mode = "showcase" if mode == "testing" else "testing"
    for target_mode in ("normal", other_mode, mode):
        manager.switch(env.app, mode=target_mode, actor_user_id=BOOTSTRAP_SYSADMIN)
        assert auth.is_admin(TARGET, env.config, manager.active) is (target_mode == mode)
        assert auth.is_sysadmin(TARGET, env.config, manager.active) is (
            target_mode == mode and role == "sysadmin")
    _assert_sandbox_only(env, before)

    # Reload real configuration and persisted databases, as a process restart does.
    reloaded_config = load_config(env.config_path)
    assert reloaded_config.admins == [BOOTSTRAP_ADMIN]
    assert reloaded_config.sysadmins == [BOOTSTRAP_SYSADMIN]
    normal = Database(path=manager.normal.path, remote_mirror=None)
    auth.bootstrap_roles(reloaded_config, normal)
    assert normal.path.read_bytes() == before[1]
    assert not auth.is_admin(TARGET, reloaded_config, normal)
    assert not auth.is_sysadmin(TARGET, reloaded_config, normal)
    runtime = RuntimeConfig(reloaded_config, normal, I18nManager(reloaded_config))
    runtime.initialise()
    restarted = RuntimeDatabaseManager(normal, reloaded_config, runtime)
    env.app.bot_data.update(config=reloaded_config, db=normal, i18n=runtime.i18n,
                           runtime_config=runtime, database_manager=restarted)
    assert restarted.mode == "normal"
    restarted.switch(env.app, mode=other_mode, actor_user_id=BOOTSTRAP_SYSADMIN)
    assert not auth.is_admin(TARGET, reloaded_config, restarted.active)
    restarted.switch(env.app, mode=mode, actor_user_id=BOOTSTRAP_SYSADMIN)
    assert restarted.active.snapshot() == db.snapshot()
    assert auth.is_admin(TARGET, reloaded_config, restarted.active)
    removed = await _toggle(env, role)
    assert removed.answer.await_args.args[0] == translate(
        "sysadmin_roles", "role_removed",
        role=translate("sysadmin_roles", f"{role}_label"), user=TARGET)
    assert restarted.active.list_admins() == []
    assert restarted.active.list_sysadmins() == [BOOTSTRAP_SYSADMIN]
    assert not auth.is_admin(TARGET, reloaded_config, restarted.active)
    assert not auth.is_sysadmin(TARGET, reloaded_config, restarted.active)
    assert Database(path=db.path, remote_mirror=None).snapshot() == restarted.active.snapshot()
    event = env.audit.info.call_args.kwargs["extra"]["event"]
    assert event["action"] == f"sysadmin_{role}_remove"
    assert event["metadata"]["database_mode"] == mode
    _assert_sandbox_only(env, before)


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["testing", "showcase"])
async def test_manual_role_entry_and_live_revocation_do_not_touch_deployment(environment, mode):
    env = environment
    env.manager.switch(env.app, mode=mode, actor_user_id=BOOTSTRAP_SYSADMIN)
    before = _deployment(env)
    context, query = _context(env), _query()
    for role in ("admin", "sysadmin"):
        for enable in (True, False):
            await _route(context, query, f"sysadmin:assign_roles:{role}:manual")
            message = SimpleNamespace(from_user=query.from_user, text=str(TARGET),
                                      entities=[], caption_entities=[], date=query.message.date, edit_date=None,
                                      reply_text=AsyncMock())
            await main.handle_text_message(SimpleNamespace(
                effective_user=query.from_user, message=message), context)
            ids = (env.manager.active.list_admins() if role == "admin"
                   else env.manager.active.list_sysadmins())
            assert (TARGET in ids) is enable
            assert auth.is_admin(TARGET, env.config, env.manager.active) is enable
            assert auth.is_sysadmin(TARGET, env.config, env.manager.active) is (
                enable and role == "sysadmin")
            _assert_sandbox_only(env, before)

    # A SysAdmin can open a draft, but losing authority prevents committing it.
    env.manager.active.add_sysadmin(TARGET)
    context, query = _context(env, TARGET), _query(TARGET)
    await _route(context, query, "sysadmin:assign_roles:admin:manual")
    env.manager.active.remove_sysadmin(TARGET)
    snapshot, disk = env.manager.active.snapshot(), env.manager.active.path.read_bytes()
    message = SimpleNamespace(from_user=query.from_user, text="777", entities=[], caption_entities=[],
                              date=query.message.date, edit_date=None, reply_text=AsyncMock())
    await main.handle_text_message(SimpleNamespace(
        effective_user=query.from_user, message=message), context)
    assert env.manager.active.snapshot() == snapshot
    assert env.manager.active.path.read_bytes() == disk
    assert "awaiting_input" not in context.user_data
    _assert_sandbox_only(env, before)


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["testing", "showcase"])
@pytest.mark.parametrize("role", ["admin", "sysadmin"])
async def test_sandbox_rejected_and_failed_role_edits_are_atomic(environment, mode, role, monkeypatch):
    env = environment
    env.manager.switch(env.app, mode=mode, actor_user_id=BOOTSTRAP_SYSADMIN)
    db = env.manager.active
    db.register_player(TARGET)
    before = _deployment(env)
    snapshot, disk = db.snapshot(), db.path.read_bytes()
    for actor, target in ((TARGET, 777), (BOOTSTRAP_ADMIN, 777),
                          (BOOTSTRAP_SYSADMIN, BOOTSTRAP_SYSADMIN),
                          (BOOTSTRAP_SYSADMIN, "invalid")):
        await _route(_context(env, actor), _query(actor),
                     f"sysadmin:assign_roles:{role}:toggle:{target}")
        assert db.snapshot() == snapshot and db.path.read_bytes() == disk
    env.audit.info.assert_not_called()
    _assert_sandbox_only(env, before)

    for enable in (True, False):
        if not enable:
            getattr(db, f"add_{role}")(TARGET)
        snapshot, disk = db.snapshot(), db.path.read_bytes()
        with monkeypatch.context() as failing:
            failing.setattr(db._store, "save", Mock(side_effect=OSError("injected role save")))
            with pytest.raises(OSError, match="injected role save"):
                await _toggle(env, role)
        assert db.snapshot() == snapshot and db.path.read_bytes() == disk
        assert Database(path=db.path, remote_mirror=None).snapshot() == snapshot
        env.audit.info.assert_not_called()
        _assert_sandbox_only(env, before)


@pytest.mark.anyio
async def test_independent_roles_and_authorized_sandbox_reset_preserve_bootstrap_access(environment):
    env = environment
    before = _deployment(env)
    for mode, admin, sysadmin in (("testing", 501, 502), ("showcase", 601, 602)):
        env.manager.switch(env.app, mode=mode, actor_user_id=BOOTSTRAP_SYSADMIN)
        for role, target in (("admin", admin), ("sysadmin", sysadmin)):
            env.manager.active.register_player(target)
            await _toggle(env, role, target)
    for mode in ("normal", "testing", "showcase", "testing", "normal"):
        env.manager.switch(env.app, mode=mode, actor_user_id=BOOTSTRAP_SYSADMIN)
        for target in (501, 502, 601, 602):
            own_mode = "testing" if target < 600 else "showcase"
            assert auth.is_admin(target, env.config, env.manager.active) is (mode == own_mode)
            assert auth.is_sysadmin(target, env.config, env.manager.active) is (
                mode == own_mode and target in {502, 602})
        assert auth.is_sysadmin(BOOTSTRAP_SYSADMIN, env.config, env.manager.active)
        assert BOOTSTRAP_SYSADMIN in auth.locked_role_ids("sysadmin", env.config, env.manager.active)
    for actor in (502, 602):
        with pytest.raises(ValueError, match="SysAdmin authority required"):
            env.manager.switch(env.app, mode="testing", actor_user_id=actor)
    for mode, sysadmin in (("testing", 502), ("showcase", 602)):
        env.manager.switch(env.app, mode=mode, actor_user_id=BOOTSTRAP_SYSADMIN)
        other = env.manager.showcase if mode == "testing" else env.manager.testing
        other_snapshot, other_disk = other.snapshot(), other.path.read_bytes()
        context, query = _context(env, sysadmin), _query(sysadmin)
        route = "test_mode" if mode == "testing" else "showcase_mode"
        await _route(context, query, f"sysadmin:{route}:reset")
        confirmation = next(value for value in _callbacks(query) if ":confirm:" in value)
        await _route(context, query, confirmation)
        assert env.manager.active.list_admins() == []
        assert set(env.manager.active.list_sysadmins()) == {BOOTSTRAP_SYSADMIN, sysadmin}
        assert auth.is_sysadmin(sysadmin, env.config, env.manager.active)
        assert other.snapshot() == other_snapshot and other.path.read_bytes() == other_disk
        backups = env.manager.testing_backups if mode == "testing" else env.manager.showcase_backups
        assert len(list(backups.glob("*.json"))) == 1
        assert Database(path=env.manager.active.path, remote_mirror=None).snapshot() == env.manager.active.snapshot()
    _assert_sandbox_only(env, before)


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["testing", "showcase"])
async def test_persisted_normal_sysadmin_can_switch_operate_reset_and_return(environment, mode):
    env = environment
    before = _deployment(env)
    context, query = _context(env, NORMAL_SYSADMIN), _query(NORMAL_SYSADMIN)
    route = "test_mode" if mode == "testing" else "showcase_mode"
    for action in (mode, "reset", "normal"):
        await _route(context, query, f"sysadmin:{route}:{action}")
        confirmation = next(value for value in _callbacks(query) if ":confirm:" in value)
        await _route(context, query, confirmation)
        assert env.manager.mode == ("normal" if action == "normal" else mode)
        assert auth.is_sysadmin(NORMAL_SYSADMIN, env.config, env.manager.active)
        assert auth.is_sysadmin(BOOTSTRAP_SYSADMIN, env.config, env.manager.active)
        if action == mode:
            assert env.manager.active.list_sysadmins() == [NORMAL_SYSADMIN]
            env.manager.active.register_player(TARGET)
            await _toggle(env, "admin", actor=NORMAL_SYSADMIN)
            assert env.manager.active.list_admins() == [TARGET]
        elif action == "reset":
            assert env.manager.active.list_admins() == []
            assert env.manager.active.list_sysadmins() == [NORMAL_SYSADMIN]
        _assert_sandbox_only(env, before)


@pytest.mark.anyio
@pytest.mark.parametrize("role", ["admin", "sysadmin"])
async def test_normal_rejected_and_failed_role_edits_do_not_sync(environment, role, monkeypatch):
    env = environment
    db = env.manager.normal
    db.register_player(TARGET)
    for enable in (True, False):
        if not enable:
            getattr(db, f"add_{role}")(TARGET)
        before = _deployment(env)
        await _route(_context(env, BOOTSTRAP_ADMIN), _query(BOOTSTRAP_ADMIN),
                     f"sysadmin:assign_roles:{role}:toggle:777")
        assert _deployment(env) == before
        with monkeypatch.context() as failing:
            failing.setattr(db._store, "save", Mock(side_effect=OSError("injected role save")))
            with pytest.raises(OSError, match="injected role save"):
                await _toggle(env, role)
        assert _deployment(env) == before
        assert Database(path=db.path, remote_mirror=None).snapshot() == before[0]
        env.persist.assert_not_called()
        env.find.assert_not_called()
        env.set_key.assert_not_called()
        env.audit.info.assert_not_called()


@pytest.mark.anyio
async def test_normal_role_edits_keep_environment_sync_and_configured_locks(environment):
    env = environment
    db = env.manager.normal
    db.register_player(TARGET)
    await _toggle(env, "admin")
    assert db.list_admins() == [BOOTSTRAP_ADMIN, NORMAL_ADMIN, TARGET]
    assert os.environ["ADMIN_IDS"] == "90,92,501"
    env.persist.assert_called_once_with("ADMIN_IDS", "90,92,501")
    env.find.assert_called_once_with(usecwd=True)
    env.set_key.assert_called_once_with(str(env.env_path), "ADMIN_IDS", "90,92,501")
    await _toggle(env, "admin")
    assert os.environ["ADMIN_IDS"] == "90,92"
    assert not auth.is_admin(TARGET, env.config, db)

    # Existing persisted SysAdmins are removable before deployment synchronization.
    await _toggle(env, "sysadmin", NORMAL_SYSADMIN)
    assert db.list_sysadmins() == [BOOTSTRAP_SYSADMIN]
    assert os.environ["SYSADMIN_IDS"] == "91"
    assert not auth.is_sysadmin(NORMAL_SYSADMIN, env.config, db)
    await _toggle(env, "sysadmin")
    assert os.environ["SYSADMIN_IDS"] == "91,501"
    assert auth.is_sysadmin(TARGET, env.config, db)
    assert TARGET in auth.locked_role_ids("sysadmin", env.config, db)
    env.set_key.assert_called_with(str(env.env_path), "SYSADMIN_IDS", "91,501")
    snapshot, disk, calls = db.snapshot(), db.path.read_bytes(), env.persist.call_count
    for role, target in (("admin", BOOTSTRAP_ADMIN), ("admin", BOOTSTRAP_SYSADMIN),
                          ("sysadmin", BOOTSTRAP_SYSADMIN), ("sysadmin", TARGET)):
        await _toggle(env, role, target)
        assert db.snapshot() == snapshot and db.path.read_bytes() == disk
        assert env.persist.call_count == calls
    reloaded = load_config(env.config_path)
    assert reloaded.admins == [BOOTSTRAP_ADMIN, NORMAL_ADMIN]
    assert reloaded.sysadmins == [BOOTSTRAP_SYSADMIN, TARGET]


@pytest.mark.parametrize("mode", ["testing", "showcase"])
@pytest.mark.parametrize("role", ["admin", "sysadmin"])
def test_environment_sync_boundary_uses_runtime_database_mode(environment, mode, role):
    env = environment
    env.manager.switch(env.app, mode=mode, actor_user_id=BOOTSTRAP_SYSADMIN)
    before = _deployment(env)
    # A direct synchronization call is also guarded, without callback/context input.
    sysadmin_roles._sync_role_environment(role, env.config, env.manager.active)
    _assert_sandbox_only(env, before)
