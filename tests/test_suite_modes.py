"""Exercise the actual collection hook in a disposable suite, including new tests."""
from pathlib import Path
import os
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def _collect(directory, *options):
    environment = dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD='1')
    environment.pop('PYTEST_ADDOPTS', None)
    return subprocess.run(
        [sys.executable, '-m', 'pytest', '--collect-only', '-q', '--color=no', *options],
        cwd=directory, env=environment, capture_output=True, text=True,
    )


def _suite(directory, source):
    (directory / 'conftest.py').write_bytes((ROOT / 'conftest.py').read_bytes())
    (directory / 'pytest.ini').write_text(
        '[pytest]\nmarkers =\n    core: core\n    edge: edge\n'
        'core_tests =\n    test_examples.py::test_parameterized\n'
        '    test_examples.py::test_explicit_edge\n'
        '    test_examples.py::test_selected_parameter[two]\n'
    )
    (directory / 'test_examples.py').write_text(source)


def test_new_tests_parameter_cases_and_explicit_overrides_form_one_partition(tmp_path):
    _suite(tmp_path, '''
import pytest

@pytest.mark.parametrize('value', [1, 2])
def test_parameterized(value): pass

@pytest.mark.parametrize('value', ['one', 'two'])
def test_selected_parameter(value): pass

def test_new_unlisted(): pass

@pytest.mark.core
def test_explicit_core(): pass

@pytest.mark.edge
def test_explicit_edge(): pass
''')
    partitions = []
    for options in ((), ('-m', 'core'), ('-m', 'edge')):
        result = _collect(tmp_path, *options)
        assert result.returncode == 0, result.stdout + result.stderr
        partitions.append({line for line in result.stdout.splitlines()
                           if line.startswith('test_examples.py::')})
    full, core, edge = partitions
    assert len(full) == 7 and len(core) == 4 and len(edge) == 3
    assert not core & edge and core | edge == full
    assert 'test_examples.py::test_new_unlisted' in edge
    assert 'test_examples.py::test_explicit_core' in core
    assert 'test_examples.py::test_explicit_edge' in edge
    assert 'test_examples.py::test_selected_parameter[two]' in core
    assert 'test_examples.py::test_selected_parameter[one]' in edge


def test_conflicting_mode_markers_fail_collection(tmp_path):
    _suite(tmp_path, '''
import pytest

@pytest.mark.core
@pytest.mark.edge
def test_conflict(): pass
''')
    result = _collect(tmp_path)
    assert result.returncode == 4
    assert 'Both core and edge markers: test_examples.py::test_conflict' in result.stderr
