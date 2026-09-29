import json
import threading
from pathlib import Path
from unittest.mock import Mock

import pytest

from bot.application import OwnershipService
from bot.config import BotConfig, CountryConfig, PlayerSeed
from bot.database import (
    Database,
    SeedPlayerOwnershipConflictError,
    initialise_from_config,
)
from bot.domain.ownership import OwnershipMigrationError, is_registered_player, player_countries
from bot.telegram.admin_entities import _build_player_keyboard, _sorted_players
from bot.telegram.common import _all_player_ids
from bot.telegram.sysadmin_roles import _role_assignment_keyboard


def _write(path: Path, payload: dict) -> str:
    serialized = json.dumps(payload, sort_keys=True)
    path.write_text(serialized, encoding="utf-8")
    return serialized


def _country(players=None) -> dict:
    return {"name": "", "players": list(players or [])}


def test_legacy_single_country_migrates_and_reload_is_idempotent(tmp_path):
    path = tmp_path / "database.json"
    _write(
        path,
        {
            "countries": {"A": _country([7])},
            "players": {"7": {"user_id": 7, "country": "A", "name": "Seven"}},
        },
    )

    first = Database(path=path, remote_mirror=None).snapshot()
    second = Database(path=path, remote_mirror=None).snapshot()

    assert first == second
    assert first["players"]["7"] == {
        "user_id": 7,
        "countries": ["A"],
        "registered": True,
        "name": "Seven",
        "language": "en",
    }
    assert first["countries"]["A"]["players"] == [7]


def test_canonical_empty_list_overrides_legacy_and_reverse_evidence(tmp_path, caplog):
    path = tmp_path / "database.json"
    _write(
        path,
        {
            "countries": {"A": _country([7])},
            "players": {
                "7": {"user_id": 7, "countries": [], "country": "A"}
            },
        },
    )

    snapshot = Database(path=path, remote_mirror=None).snapshot()

    assert snapshot["players"]["7"]["countries"] == []
    assert "country" not in snapshot["players"]["7"]
    assert snapshot["countries"]["A"]["players"] == []
    assert "canonical countries override legacy country" in caplog.text
    assert "canonical countries rebuild stale reverse roster" in caplog.text


def test_canonical_multiple_countries_are_unique_and_rebuild_reverse_index(tmp_path):
    path = tmp_path / "database.json"
    _write(
        path,
        {
            "countries": {
                "A": _country([]),
                "B": _country([]),
            },
            "players": {
                "7": {
                    "user_id": 7,
                    "countries": ["B", "A", "B"],
                    "country": "B",
                }
            },
        },
    )

    snapshot = Database(path=path, remote_mirror=None).snapshot()

    assert snapshot["players"]["7"]["countries"] == ["A", "B"]
    assert snapshot["countries"]["A"]["players"] == [7]
    assert snapshot["countries"]["B"]["players"] == [7]
    assert player_countries(snapshot, 7) == ("A", "B")


def test_unresolved_legacy_conflict_preserves_original_json(tmp_path):
    path = tmp_path / "database.json"
    original = _write(
        path,
        {
            "countries": {"A": _country(), "B": _country([7])},
            "players": {"7": {"user_id": 7, "country": "A"}},
        },
    )

    with pytest.raises(OwnershipMigrationError, match="conflicting legacy country"):
        Database(path=path, remote_mirror=None)

    assert path.read_text(encoding="utf-8") == original


def test_explicit_legacy_unassignment_conflicting_with_reverse_roster_aborts(tmp_path):
    path = tmp_path / "database.json"
    original = _write(
        path,
        {
            "countries": {"A": _country([7])},
            "players": {"7": {"user_id": 7, "country": None}},
        },
    )

    with pytest.raises(OwnershipMigrationError, match="explicit legacy no-country"):
        Database(path=path, remote_mirror=None)

    assert path.read_text(encoding="utf-8") == original


@pytest.mark.parametrize(
    "payload, message",
    [
        (
            {
                "countries": {"A": _country()},
                "players": {"7": {"user_id": 7, "country": "Missing"}},
            },
            "missing countries",
        ),
        (
            {
                "countries": {"A": _country(["not-an-id"])},
                "players": {},
            },
            "invalid user id",
        ),
    ],
)
def test_invalid_legacy_ownership_aborts_without_rewrite(tmp_path, payload, message):
    path = tmp_path / "database.json"
    original = _write(path, payload)

    with pytest.raises(OwnershipMigrationError, match=message):
        Database(path=path, remote_mirror=None)

    assert path.read_text(encoding="utf-8") == original


def test_reverse_only_reservation_does_not_register_or_broadcast_player(tmp_path):
    path = tmp_path / "database.json"
    _write(
        path,
        {"countries": {"A": _country([7])}, "players": {}},
    )
    database = Database(path=path, remote_mirror=None)

    reserved = database.snapshot()["players"]["7"]
    assert reserved["countries"] == ["A"]
    assert reserved["registered"] is False
    assert database.is_player_registered(7) is False
    assert _all_player_ids(database) == set()
    assert not is_registered_player(database.snapshot(), 7)

    database.register_player(7, name="Seven")

    assert database.is_player_registered(7) is True
    assert database.get_player_countries(7) == ["A"]
    assert _all_player_ids(database) == {7}
    assert player_countries(database.snapshot(), 7) == ("A",)


def test_zero_one_and_multiple_country_round_trips(tmp_path):
    path = tmp_path / "database.json"
    database = Database(path=path, remote_mirror=None)
    for country in ("A", "B"):
        database.create_country(country, _country())
    database.register_player(1, name="One")

    assert database.get_player_countries(1) == []
    assert database.get_player_country(1) is None
    database.add_player_country(1, "A")
    assert database.get_player_country(1) == "A"
    database.add_player_country(1, "B")
    database.add_player_country(1, "B")
    assert database.get_player_countries(1) == ["A", "B"]
    assert database.get_player_country(1) is None

    before_reload = database.snapshot()
    reloaded = Database(path=path, remote_mirror=None)
    assert reloaded.snapshot() == before_reload
    assert reloaded.snapshot()["countries"]["A"]["players"] == [1]
    assert reloaded.snapshot()["countries"]["B"]["players"] == [1]


def test_remove_and_replace_are_idempotent_and_preserve_unrelated_edges(tmp_path):
    database = Database(path=tmp_path / "database.json", remote_mirror=None)
    for country in ("A", "B", "C"):
        database.create_country(country, _country())
    database.register_player(1, name="One")
    database.replace_player_countries(1, ["A", "B"])

    database.remove_player_country(1, "A")
    database.remove_player_country(1, "A")
    assert database.get_player_countries(1) == ["B"]
    assert database.list_players_for_country("A") == []
    assert database.list_players_for_country("B") == [1]

    database.assign_player(1, "C")
    database.assign_player(1, "C")
    assert database.get_player_countries(1) == ["C"]
    assert database.list_players_for_country("B") == []
    assert database.list_players_for_country("C") == [1]


def test_delete_country_removes_only_that_edge_and_keeps_cleanup(tmp_path):
    database = Database(path=tmp_path / "database.json", remote_mirror=None)
    for country in ("A", "B", "C"):
        database.create_country(country, _country())
    database.register_player(1, name="One")
    database.replace_player_countries(1, ["A", "B"])
    database.upsert_trade("1", {"from_country": "A", "to_country": "C"})
    database.upsert_trade("2", {"from_country": "B", "to_country": "C"})
    database.start_war("A", "C")
    database.start_war("B", "C")

    database.delete_country("A")
    snapshot = database.snapshot()

    assert database.get_player_countries(1) == ["B"]
    assert set(snapshot["trades"]) == {"2"}
    assert all("A" not in war["countries"] for war in snapshot["wars"].values())
    assert any(war["countries"] == ["B", "C"] for war in snapshot["wars"].values())


def test_seed_is_initial_only_and_does_not_resurrect_unassignment(tmp_path):
    database = Database(path=tmp_path / "database.json", remote_mirror=None)
    config = BotConfig(
        bot_token="token",
        countries=[CountryConfig(name="A", flag="", resources={})],
        seed_countries=["A"],
        seed_players=[PlayerSeed(user_id=1, name="One", country="A")],
    )
    initialise_from_config(config, database)
    assert database.get_player_countries(1) == ["A"]

    database.unassign_player(1)
    initialise_from_config(config, database)

    assert database.get_player_countries(1) == []
    assert database.snapshot()["countries"]["A"]["players"] == []


def test_matching_seed_promotes_reverse_only_reservation(tmp_path):
    path = tmp_path / "database.json"
    _write(path, {"countries": {"A": _country([7])}, "players": {}})
    database = Database(path=path, remote_mirror=None)
    config = BotConfig(
        bot_token="token",
        countries=[CountryConfig(name="A", flag="", resources={})],
        seed_players=[PlayerSeed(user_id=7, country="A")],
    )

    initialise_from_config(config, database)

    assert database.is_player_registered(7) is True
    assert database.get_player_countries(7) == ["A"]
    assert database.snapshot()["countries"]["A"]["players"] == [7]
    assert _all_player_ids(database) == {7}


def test_seed_without_country_promotes_and_preserves_reserved_ownership(tmp_path):
    path = tmp_path / "database.json"
    _write(path, {"countries": {"A": _country([7])}, "players": {}})
    database = Database(path=path, remote_mirror=None)
    config = BotConfig(
        bot_token="token",
        seed_players=[PlayerSeed(user_id=7)],
    )

    initialise_from_config(config, database)

    assert database.is_player_registered(7) is True
    assert database.get_player_countries(7) == ["A"]
    assert database.snapshot()["countries"]["A"]["players"] == [7]


def test_matching_named_seed_promotes_reservation_and_is_idempotent(tmp_path):
    path = tmp_path / "database.json"
    _write(
        path,
        {"countries": {"A": _country([7])}, "players": {}, "admins": [7]},
    )
    database = Database(path=path, default_language="uk", remote_mirror=None)
    config = BotConfig(
        bot_token="token",
        countries=[CountryConfig(name="A", flag="", resources={})],
        seed_players=[PlayerSeed(user_id=7, name="Seeded Seven", country="A")],
    )
    save = Mock(wraps=database._store.save)
    database._store.save = save

    initialise_from_config(config, database)
    first = database.snapshot()
    initialise_from_config(config, database)

    assert first["players"]["7"]["name"] == "Seeded Seven"
    assert first["players"]["7"]["language"] == "uk"
    assert first["players"]["7"]["registered"] is True
    assert first["players"]["7"]["countries"] == ["A"]
    assert first["admins"] == [7]
    assert database.snapshot() == first
    assert save.call_count == 1


def test_conflicting_seed_and_reservation_aborts_without_granting_access(tmp_path):
    path = tmp_path / "database.json"
    _write(
        path,
        {
            "countries": {"A": _country([7]), "B": _country()},
            "players": {},
        },
    )
    database = Database(path=path, remote_mirror=None)
    before = database.snapshot()
    before_disk = path.read_text(encoding="utf-8")
    config = BotConfig(
        bot_token="token",
        countries=[
            CountryConfig(name="A", flag="", resources={}),
            CountryConfig(name="B", flag="", resources={}),
        ],
        seed_players=[PlayerSeed(user_id=7, name="Seven", country="B")],
    )

    with pytest.raises(
        SeedPlayerOwnershipConflictError, match="conflicts with reserved ownership"
    ):
        initialise_from_config(config, database)

    assert database.snapshot() == before
    assert path.read_text(encoding="utf-8") == before_disk
    assert database.is_player_registered(7) is False
    assert database.get_player_countries(7) == ["A"]
    assert database.list_players_for_country("B") == []


def test_registered_canonical_ownership_wins_over_changed_seed_config(tmp_path):
    database = Database(path=tmp_path / "database.json", remote_mirror=None)
    for country in ("A", "B"):
        database.create_country(country, _country())
    database.register_player(7)
    database.assign_player(7, "A")
    config = BotConfig(
        bot_token="token",
        countries=[
            CountryConfig(name="A", flag="", resources={}),
            CountryConfig(name="B", flag="", resources={}),
        ],
        seed_players=[PlayerSeed(user_id=7, name="Seven", country="B")],
    )

    initialise_from_config(config, database)

    assert database.get_player_countries(7) == ["A"]
    assert database.snapshot()["players"]["7"]["name"] == "Seven"
    assert database.list_players_for_country("B") == []


def test_name_and_language_refresh_preserve_all_ownership(tmp_path):
    database = Database(path=tmp_path / "database.json", remote_mirror=None)
    for country in ("A", "B"):
        database.create_country(country, _country())
    database.register_player(1, name="Old")
    database.replace_player_countries(1, ["A", "B"])
    database.set_player_language(1, "uk")

    database.register_player(1, name="New")

    entry = database.snapshot()["players"]["1"]
    assert entry["name"] == "New"
    assert entry["language"] == "uk"
    assert entry["countries"] == ["A", "B"]


def test_ownership_write_rolls_back_memory_and_disk(tmp_path, monkeypatch):
    path = tmp_path / "database.json"
    database = Database(path=path, remote_mirror=None)
    database.create_country("A", _country())
    database.register_player(1, name="One")
    before = database.snapshot()
    before_disk = path.read_text(encoding="utf-8")

    def fail(_data):
        raise OSError("disk unavailable")

    monkeypatch.setattr(database._store, "save", fail)
    with pytest.raises(OSError, match="disk unavailable"):
        database.add_player_country(1, "A")

    assert database.snapshot() == before
    assert path.read_text(encoding="utf-8") == before_disk


def test_concurrent_additions_share_the_database_lock(tmp_path):
    database = Database(path=tmp_path / "database.json", remote_mirror=None)
    for country in ("A", "B"):
        database.create_country(country, _country())
    database.register_player(1, name="One")
    barrier = threading.Barrier(3)

    def assign(country):
        barrier.wait()
        database.add_player_country(1, country)

    threads = [threading.Thread(target=assign, args=(country,)) for country in ("A", "B")]
    for thread in threads:
        thread.start()
    barrier.wait()
    for thread in threads:
        thread.join(timeout=2)

    assert all(not thread.is_alive() for thread in threads)
    assert database.get_player_countries(1) == ["A", "B"]


def test_ownership_service_rejects_unauthorized_mutations(tmp_path):
    database = Database(path=tmp_path / "database.json", remote_mirror=None)
    database.create_country("A", _country())
    database.register_player(1, name="One")
    before = database.snapshot()
    service = OwnershipService(database, can_manage=lambda actor_id: actor_id == 99)

    result = service.replace_all(actor_id=2, user_id=1, countries=["A"])

    assert result.status == "forbidden"
    assert database.snapshot() == before


def test_authorized_ownership_service_exposes_all_foundation_operations(tmp_path):
    database = Database(path=tmp_path / "database.json", remote_mirror=None)
    for country in ("A", "B"):
        database.create_country(country, _country())
    database.register_player(1, name="One")
    service = OwnershipService(database, can_manage=lambda actor_id: actor_id == 99)

    assert service.assign_one(actor_id=99, user_id=1, country="A").countries == ("A",)
    assert service.assign_one(actor_id=99, user_id=1, country="B").countries == (
        "A",
        "B",
    )
    assert service.remove_one(actor_id=99, user_id=1, country="A").countries == ("B",)
    assert service.replace_all(
        actor_id=99, user_id=1, countries=["A"]
    ).countries == ("A",)
    assert service.remove_all(actor_id=99, user_id=1).countries == ()
    assert service.delete_country(actor_id=99, country="A").status == "deleted"


def test_player_seed_canonical_list_takes_precedence_over_legacy_alias():
    seed = PlayerSeed(user_id=1, country="A", countries=[])

    assert seed.countries == []
    assert "country" not in seed.dict()


def test_ownership_read_helpers_do_not_mutate_state(tmp_path):
    database = Database(path=tmp_path / "database.json", remote_mirror=None)
    database.create_country("A", _country())
    database.register_player(1, name="One")
    before = database.snapshot()

    assert database.get_player_countries(1) == []
    assert database.get_player_country(1) is None
    assert database.list_players_for_country("A") == []

    assert database.snapshot() == before


def test_admin_and_role_labels_show_all_countries_and_hide_reservations():
    snapshot = {
        "players": {
            "1": {
                "user_id": 1,
                "name": "One",
                "countries": ["A", "B"],
                "registered": True,
            },
            "2": {
                "user_id": 2,
                "countries": ["A"],
                "registered": False,
            },
        }
    }
    players = _sorted_players(snapshot)

    admin_keyboard = _build_player_keyboard(
        players,
        page=0,
        prefix="admin:test",
        back_callback="admin:back",
        include_manual=False,
    )
    role_keyboard = _role_assignment_keyboard(
        None,
        lambda _namespace, _key, default="", **_kwargs: default,
        players,
        "admin",
        page=0,
        active_ids=set(),
        locked_ids=set(),
    )

    assert [player["user_id"] for player in players] == [1]
    assert "A, B" in admin_keyboard.inline_keyboard[0][0].text
    assert "A, B" in role_keyboard.inline_keyboard[0][0].text
