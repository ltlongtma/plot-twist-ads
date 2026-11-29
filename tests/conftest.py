"""Shared pytest fixtures and helpers; later tasks extend this module."""

import re
from pathlib import Path

from ruamel.yaml import YAML

FIXTURES = Path(__file__).parent / "fixtures"


def patch(data, changes: dict) -> None:
    """Set dotted-path keys in nested mappings/lists, e.g. {"cues[1].at": [1, 2], "scenes[-1].until": 9}."""
    for path, value in changes.items():
        *parents, last = path.split(".")
        node = data
        for part in parents:
            name, *idx = re.fullmatch(r"(\w+)(?:\[(-?\d+)\])?", part).groups()
            node = node[name]
            if idx[0] is not None:
                node = node[int(idx[0])]
        node[last] = value


def make(tmp_path: Path, changes: dict | None = None) -> Path:
    """Write tests/fixtures/valid.yaml (with `changes` applied) to tmp_path/project.yaml; return tmp_path."""
    y = YAML()
    y.width = 4096
    data = y.load((FIXTURES / "valid.yaml").read_text(encoding="utf-8"))
    patch(data, changes or {})
    with (tmp_path / "project.yaml").open("w", encoding="utf-8") as f:
        y.dump(data, f)
    return tmp_path
