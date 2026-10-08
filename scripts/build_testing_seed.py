"""Build/verify only the tracked player-free Testing seed, using accepted config.

No dotenv, environment credentials, runtime files or remote I/O are used.
The default verifies bytes and schema. --write changes only data/seeds/testing.json.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bot.campaign_baseline import build_campaign_baseline
from bot.campaign_seed import validate_campaign_seed
from bot.config import BotConfig
from bot.testing_seed import TESTING_SEED, load_testing_seed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Replace only the committed Testing seed")
    args = parser.parse_args()
    source = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    source["bot_token"] = "offline-testing-seed"
    payload = validate_campaign_seed(build_campaign_baseline(BotConfig.parse_obj(source)), label="Testing")
    content = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if args.write:
        if any(path.is_symlink() for path in (TESTING_SEED, *TESTING_SEED.parents)):
            raise SystemExit("Refusing a linked seed destination")
        protected = [*(ROOT / "data").rglob("*.json"),
                     ROOT / "docs/Games/Third-Svitova-Burya-1910/database.json"]
        for path in protected:
            if path != TESTING_SEED and TESTING_SEED.exists() and path.samefile(TESTING_SEED):
                raise SystemExit("Refusing a seed linked to runtime storage")
        TESTING_SEED.write_bytes(content)
    elif not TESTING_SEED.exists() or TESTING_SEED.read_bytes() != content:
        raise SystemExit("Testing seed differs from accepted bootstrap; inspect before using --write")
    load_testing_seed()
    print(f"Testing seed {'written' if args.write else 'verified'}; sha256={hashlib.sha256(content).hexdigest()}")
    print("Inventory:", len(payload["countries"]), sum(map(len, payload["control_decisions"].values())),
          len(payload["spirits"]), len(payload["trigger_definitions"]),
          sum(len(country["deals"]) for country in payload["countries"].values()))


if __name__ == "__main__":
    main()
