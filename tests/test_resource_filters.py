from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


from bot.main import _all_resource_names, resource_list_for_country
from bot.models import Country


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


def test_country_all_resources_respects_disabled_flag():
    country = Country(
        name="Testland",
        flag="🏳️",
        resources={"steel": 10},
        extra_resources={"uranium": 5, "aluminium": 3},
        disabled_resources=["uranium"],
    )

    assert country.all_resources() == {"steel": 10, "aluminium": 3}
    assert country.all_resources(include_disabled=True) == {
        "steel": 10,
        "uranium": 5,
        "aluminium": 3,
    }
