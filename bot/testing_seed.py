"""Load Testing's committed pristine campaign, never runtime/bootstrap player data."""
import json
from pathlib import Path

from .campaign_seed import validate_campaign_seed


TESTING_SEED = Path(__file__).resolve().parent.parent / "data" / "seeds" / "testing.json"


def load_testing_seed() -> dict:
    payload = json.loads(TESTING_SEED.read_text(encoding="utf-8"))
    return validate_campaign_seed(payload, label="Testing")
