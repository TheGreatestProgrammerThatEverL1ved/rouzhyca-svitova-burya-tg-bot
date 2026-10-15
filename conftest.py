"""Classify every discovered repository test before pytest marker filtering."""
import pytest


def pytest_addoption(parser):
    parser.addini(
        "core_tests", "Core modules, test functions or exact parameter node IDs", type="linelist"
    )


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items):
    # Classify before pytest's -m filter. Unlisted/new tests always belong to Edge.
    selected = set(config.getini("core_tests"))
    for item in items:
        module = item.path.relative_to(config.rootpath).as_posix()
        test = item.nodeid.split("[", 1)[0]
        core = item.get_closest_marker("core") is not None
        edge = item.get_closest_marker("edge") is not None
        if core and edge:
            raise pytest.UsageError(f"Both core and edge markers: {item.nodeid}")
        if not core and not edge:
            item.add_marker(
                pytest.mark.core if {module, test, item.nodeid} & selected else pytest.mark.edge
            )
