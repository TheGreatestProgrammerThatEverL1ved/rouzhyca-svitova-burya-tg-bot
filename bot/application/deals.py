"""Reviewed Deal definition saves through the existing atomic aggregate boundary."""
from copy import deepcopy

from ..domain.deals import normalize_deal
from ..roles import role_ids_from_state


class StaleDeal(ValueError):
    """The reviewed definition or authoring authority is no longer current."""


class DealDefinitionService:
    def __init__(self, db, config):
        self.db = db
        self.config = config

    def save(self, *, actor_id, country, proposed, expected, session_current):
        definition = normalize_deal(proposed)

        def mutate(data):
            if (not session_current()
                    or actor_id not in role_ids_from_state("admin", self.config, data)):
                raise StaleDeal()
            record = data.get("countries", {}).get(country)
            if record is None:
                raise StaleDeal()
            entries = record.setdefault("deals", [])
            matches = [(i, entry) for i, entry in enumerate(entries)
                       if isinstance(entry, dict) and str(entry.get("id", "")).strip() == definition["id"]]
            if expected is None:
                if matches:
                    raise StaleDeal()
                entries.append(deepcopy(definition))
                return
            if len(matches) != 1 or matches[0][1] != expected:
                raise StaleDeal()
            index, live = matches[0]
            definition["revision"] = normalize_deal(live)["revision"] + 1
            # Unknown metadata belongs to the live definition, not to the form.
            replacement = {key: deepcopy(value) for key, value in live.items()
                           if key not in {"resource", "price_per_unit", "cap_exempt_outputs"}}
            replacement.update(deepcopy(definition))
            entries[index] = replacement

        self.db.update(mutate)
