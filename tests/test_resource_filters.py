import importlib
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


models = importlib.import_module("bot.models")
resource_filters = importlib.import_module("bot.resource_filters")

resource_list_for_country = resource_filters.resource_list_for_country
_all_resource_names = resource_filters.all_resource_names
_shared_base_resources = resource_filters.shared_base_resources
BASE_RESOURCES = models.BASE_RESOURCES
Country = models.Country


def test_resource_list_for_country_filters_disabled_extras():
    snapshot = {
        "countries": {
            "Testland": {
                "resources": {"steel": 10},
                "extra_resources": {"uranium": 5, "aluminium": 3},
                "disabled_resources": ["aluminium"],
            }
        }
    }

    assert resource_list_for_country(snapshot, "Testland") == ["steel", "uranium"]


def test_resource_list_for_country_excludes_disabled_base():
    snapshot = {
        "countries": {
            "Demo": {
                "resources": {"steel": 12, "oil": 5},
                "extra_resources": {},
                "disabled_resources": ["oil"],
            }
        }
    }

    assert resource_list_for_country(snapshot, "Demo") == ["steel"]


def test_all_resource_names_omits_disabled_extras():
    snapshot = {
        "countries": {
            "Testland": {
                "resources": {"steel": 10},
                "extra_resources": {"uranium": 5, "aluminium": 3},
                "disabled_resources": ["aluminium"],
            },
            "Allied": {
                "resources": {"oil": 7},
                "extra_resources": {"copper": 4},
                "disabled_resources": [],
            },
        }
    }

    assert _all_resource_names(snapshot) == ["copper", "oil", "steel", "uranium"]


def test_all_resource_names_skips_disabled_base():
    snapshot = {
        "countries": {
            "Testland": {
                "resources": {"steel": 10, "oil": 7},
                "extra_resources": {},
                "disabled_resources": ["oil"],
            },
            "Ally": {
                "resources": {"money": 5},
                "extra_resources": {},
                "disabled_resources": [],
            },
        }
    }

    assert _all_resource_names(snapshot) == ["money", "steel"]


def test_shared_base_resources_excludes_disabled_flags():
    snapshot = {
        "countries": {
            "Testland": {
                "resources": {"steel": 10, "money": 5},
                "extra_resources": {"uranium": 5},
                "disabled_resources": ["oil"],
            },
            "Allied": {
                "resources": {"steel": 7, "money": 20, "oil": 3},
                "extra_resources": {"copper": 4},
                "disabled_resources": [],
            },
        }
    }

    assert _shared_base_resources(snapshot) == ["money", "steel"]


def test_shared_base_resources_defaults_to_all_base_when_empty():
    snapshot = {"countries": {}}

    assert _shared_base_resources(snapshot) == sorted(BASE_RESOURCES)


def test_country_all_resources_respects_disabled_flag():
    country = Country(
        name="Testland",
        flag="🏳️",
        resources={"steel": 10},
        extra_resources={"uranium": 5, "aluminium": 3},
        disabled_resources=["uranium", "steel"],
    )

    assert country.all_resources() == {"aluminium": 3}
    assert country.all_resources(include_disabled=True) == {
        "steel": 10,
        "uranium": 5,
        "aluminium": 3,
    }
