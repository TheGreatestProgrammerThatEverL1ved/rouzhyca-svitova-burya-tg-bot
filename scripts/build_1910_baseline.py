"""Reproduce/check the tracked 1910 template without credentials or live I/O.

Only --write changes the fixed documentation artifact. It never writes runtime
storage, discovers environment credentials, or initializes opening move 1.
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
from bot.config import BotConfig

DESTINATION = ROOT / "docs" / "Games" / "Third-Svitova-Burya-1910" / "database.json"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Replace only the tracked documentation template")
    args = parser.parse_args()
    source = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    source["bot_token"] = "offline-baseline"
    config = BotConfig.parse_obj(source)
    payload = build_campaign_baseline(config)
    content = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if args.write:
        if DESTINATION.is_symlink():
            raise SystemExit("Refusing a linked template destination")
        # The fixed destination must not alias any existing runtime file.
        for path in (ROOT / "data").rglob("*.json"):
            if DESTINATION.exists() and path.samefile(DESTINATION):
                raise SystemExit("Refusing a template linked to runtime storage")
        DESTINATION.write_bytes(content)
    elif not DESTINATION.exists() or DESTINATION.read_bytes() != content:
        raise SystemExit("1910 baseline differs from accepted bootstrap; inspect before using --write")
    print(f"1910 baseline {'written' if args.write else 'verified'}; sha256={hashlib.sha256(content).hexdigest()}")
    print("Inventory:", len(payload["countries"]), sum(map(len, payload["control_decisions"].values())),
          len(payload["spirits"]), len(payload["trigger_definitions"]),
          sum(len(country["deals"]) for country in payload["countries"].values()))


if __name__ == "__main__":
    main()
