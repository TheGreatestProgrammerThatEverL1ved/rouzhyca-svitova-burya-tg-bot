"""Verify the real Core/Edge partition and detect stale Core manifest entries.

Collection only: no gameplay, persistence or network fixtures run.
"""
from configparser import ConfigParser
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def collect(*options):
    result = subprocess.run(
        [sys.executable, '-m', 'pytest', '--collect-only', '-q', '--color=no', *options],
        cwd=ROOT, capture_output=True, text=True,
    )
    if result.returncode:
        raise RuntimeError(result.stdout + result.stderr)
    nodes = [line for line in result.stdout.splitlines() if '.py::' in line and not line.startswith(' ')]
    if not nodes or len(nodes) != len(set(nodes)):
        raise RuntimeError('Missing or duplicate collected node IDs')
    return set(nodes)


def main():
    full = collect()
    core = collect('-m', 'core')
    edge = collect('-m', 'edge')
    if core & edge or core | edge != full:
        raise RuntimeError('Core and Edge must be disjoint and cover the complete suite')
    config = ConfigParser(interpolation=None)
    config.read(ROOT / 'pytest.ini')
    entries = [line.strip() for line in config['pytest']['core_tests'].splitlines()
               if line.strip()]
    known = {node.split('::', 1)[0] for node in full}
    known.update(node.split('[', 1)[0] for node in full)
    known.update(full)
    stale = set(entries) - known
    if len(entries) != len(set(entries)) or stale:
        raise RuntimeError(f'Duplicate or stale Core entries: {sorted(stale)}')
    print(f'PASS: {len(core)} Core + {len(edge)} Edge = {len(full)} total; no overlap or stale entries')


if __name__ == '__main__':
    main()
