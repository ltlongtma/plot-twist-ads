"""Scene template registry: each `scenes/*.html` declares its parameters in a JSON `<script id="params">` block."""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .errors import ProjectError

FieldKind = Literal["str", "int", "list", "bool"]
FIELD_KINDS = ("str", "int", "list", "bool")
DEFAULT_ROOT = Path(__file__).parent / "templates"

_PARAMS_RE = re.compile(r'<script\s+type="application/json"\s+id="params"\s*>(.*?)</script>', re.DOTALL)


@dataclass(frozen=True)
class TemplateSpec:
    name: str
    path: Path
    fields: dict[str, FieldKind]
    required: set[str]


def _parse(path: Path) -> TemplateSpec:
    def bad(msg: str) -> ProjectError:
        return ProjectError([f"template '{path.stem}': {msg}"])

    m = _PARAMS_RE.search(path.read_text(encoding="utf-8"))
    if not m:
        raise bad('missing <script type="application/json" id="params"> block')
    try:
        data = json.loads(m.group(1))
    except json.JSONDecodeError as e:
        raise bad(f"params block is not valid JSON ({e})") from e
    fields, required = data.get("fields"), data.get("required", [])
    if not isinstance(fields, dict) or not isinstance(required, list):
        raise bad("params block needs {\"fields\": {...}, \"required\": [...]}")
    for f, kind in fields.items():
        if kind not in FIELD_KINDS:
            raise bad(f"field '{f}' has unknown type {kind!r}; use one of {', '.join(FIELD_KINDS)}")
    for f in required:
        if f not in fields:
            raise bad(f"required field '{f}' is not declared in fields")
    return TemplateSpec(path.stem, path, fields, set(required))


def load_registry(root: Path | None = None) -> dict[str, TemplateSpec]:
    """Map template name -> spec for every `<root>/scenes/*.html`; empty when the scenes dir is missing."""
    scenes = (root or DEFAULT_ROOT) / "scenes"
    if not scenes.is_dir():
        return {}
    return {p.stem: _parse(p) for p in sorted(scenes.glob("*.html"))}
