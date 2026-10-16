"""Reproduce/check the separate tracked 1910 player snapshot, entirely offline.

Only --write changes the fixed documentation artifact. All Database operations
use temporary files with remote mirroring explicitly disabled.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bot.database import Database
from bot.domain.ownership import player_controls_country

SOURCE = ROOT / "docs/Games/Third-Svitova-Burya-1910/database.json"
DESTINATION = SOURCE.with_name("database_with_players.json")
INITIAL_OPERATORS = [934702427, 5641868146, 1889552167]
REGULAR_ADMINS = [1048394283, 1031319976, 5119736401, 6636306898,
                 1601650025, 5313223609, 1420533698]
ASSIGNMENTS = {
    "Австро-Угорщина": (1039134643, 1061195714),
    "Бельгія": (1420378001, 2024226468),
    "Болгарія": (1014197824, 6069288263),
    "Великобританія": (1060922892, 831917607),
    "Греція": (373676428, 1402104244),
    "Угорщина": (1163466916, 5885440171),
    "Німецька імперія": (1414319129, 5186482885),
    "Італія": (1625389671, 1531833493),
    "Османська імперія": (974158631, 6704330450),
    "Польща": (1497350293, 1514493327),
    "Румунія": (796518065, 718500339),
    "Португалія": (5641868146,),
    "Повстанці": (5641868146,),
    "Російська імперія": (966771941, 1406737309, 5251426817),
    "Сербія": (5449727134, 5810841831),
    "США": (1934623360, 731443896),
    "УНР": (694107519, 1357683619),
    "Франція": (1089840285, 5256624575),
}

# Preserve registration of the former controller without country access.
UNASSIGNED_PLAYERS = (5600347564,)


def build_populated_database() -> dict:
    source_bytes = SOURCE.read_bytes()
    baseline = json.loads(source_bytes)
    ids = [user_id for roster in ASSIGNMENTS.values() for user_id in roster]
    if any(type(uid) is not int or uid <= 0 for uid in ids + list(UNASSIGNED_PLAYERS)) or any(
        len(roster) != len(set(roster)) for roster in ASSIGNMENTS.values()
    ):
        raise ValueError("Expected positive Telegram IDs and no duplicate country controllers")
    if baseline["players"] or any(record["players"] for record in baseline["countries"].values()):
        raise ValueError("Source must remain player-free")
    if not ASSIGNMENTS.keys() <= baseline["countries"].keys():
        raise ValueError("Assignments must use exact existing country keys")

    language = baseline["settings"]["default_language"]
    expected = deepcopy(baseline)
    expected["admins"] = [*INITIAL_OPERATORS, *REGULAR_ADMINS]
    expected["sysadmins"] = INITIAL_OPERATORS.copy()
    expected["settings"]["registration_password_required"] = False
    expected["settings"]["registration_password"] = ""
    for user_id in dict.fromkeys([*UNASSIGNED_PLAYERS, *ids]):
        expected["players"][str(user_id)] = {
            "user_id": user_id, "countries": [], "registered": True, "language": language,
        }
    for country, roster in ASSIGNMENTS.items():
        expected["countries"][country]["players"] = sorted(roster)
        for user_id in roster:
            expected["players"][str(user_id)]["countries"].append(country)

    for player in expected["players"].values():
        player["countries"].sort()

    with tempfile.TemporaryDirectory(prefix="1910-players-") as directory:
        path = Path(directory) / "database.json"
        path.write_bytes(source_bytes)
        db = Database(path=path, remote_mirror=None, default_language=language)
        if db.snapshot() != baseline or path.read_bytes() != source_bytes:
            raise ValueError("Baseline changes during canonical reload")
        with db.batch_update():
            def initial_controls(data):
                data["admins"] = [*INITIAL_OPERATORS, *REGULAR_ADMINS]
                data["sysadmins"] = INITIAL_OPERATORS.copy()
                data["settings"]["registration_password_required"] = False
                data["settings"]["registration_password"] = ""

            db.update(initial_controls)
            for user_id in UNASSIGNED_PLAYERS:
                db.register_player(user_id)
            for country, roster in ASSIGNMENTS.items():
                for user_id in roster:
                    db.register_player(user_id)
                    db.add_player_country(user_id, country)
        populated = db.snapshot()
        if populated != expected:
            raise ValueError("Unexpected changes outside ownership and initial operator/registration controls")
        persisted = path.read_bytes()
        reloaded = Database(path=path, remote_mirror=None, default_language=language)
        if reloaded.snapshot() != populated or path.read_bytes() != persisted:
            raise ValueError("Populated database changes during reload")
        for country, roster in ASSIGNMENTS.items():
            for user_id in roster:
                if not player_controls_country(reloaded.snapshot(), user_id, country):
                    raise ValueError("Registered country access failed")
    # Keep source key order so the artifact diff exposes the authorized changes.
    return expected


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Write only the separate tracked player snapshot")
    args = parser.parse_args()
    payload = build_populated_database()
    content = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if args.write:
        if DESTINATION.is_symlink() or (DESTINATION.exists() and DESTINATION.stat().st_nlink > 1):
            raise SystemExit("Refusing a linked player snapshot destination")
        DESTINATION.write_bytes(content)
    elif not DESTINATION.exists() or DESTINATION.read_bytes() != content:
        raise SystemExit("1910 player snapshot differs; inspect before using --write")
    print(f"1910 player snapshot {'written' if args.write else 'verified'}; "
          f"{len(payload['players'])} registered players, {len(ASSIGNMENTS)} assigned countries; sha256={hashlib.sha256(content).hexdigest()}")


if __name__ == "__main__":
    main()
