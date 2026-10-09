"""Load the validated versioned fictional Showcase source."""
import json
from pathlib import Path

from .campaign_seed import validate_campaign_seed


SHOWCASE_SEED = Path(__file__).resolve().parent.parent / "data" / "seeds" / "showcase.json"


def load_showcase_seed() -> dict:
    payload = json.loads(SHOWCASE_SEED.read_text(encoding="utf-8"))
    return validate_campaign_seed(payload, label="Showcase", credential_free_registration=True,
                                  campaign_locales=True)
