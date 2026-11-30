"""project.yaml schema, loading and cross-field validation."""

import json
import re
import shlex
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from .errors import ProjectError, ToolError
from .media import probe
from .templates import TemplateSpec, load_registry

PROJECT_FILE = "project.yaml"

Span = tuple[float, float]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Brand(_Model):
    primary: Annotated[str, Field(pattern=r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")]
    font: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9 ]*$")]  # a Google Fonts family name
    logo: Path | None = None


class Product(_Model):
    name: str
    url: str | None = None
    pitch: str | None = None
    brand: Brand


class Source(_Model):
    file: Path | None = None
    origin: str | None = None
    license: Literal["creativeCommon", "standard", "user-owned"]
    rights_confirmed: bool = False
    range: Span


class Layout(_Model):
    format: Literal["9:16"]
    movie_box: Literal["auto"] | tuple[int, int, int, int]
    hook: dict[str, str]


class Subtitles(_Model):
    languages: Annotated[list[str], Field(min_length=1, max_length=2)]


class Dub(_Model):
    language: str
    speakers: dict[str, dict] = Field(default_factory=dict)


class Voice(_Model):
    speaker: str
    say: str
    prompt: Span | None = None


class Cue(_Model):
    at: Span
    text: dict[str, str]
    voice: Literal["keep"] | Voice


class Screenshot(_Model):
    url: str
    scroll: bool = False


class Scene(_Model):
    until: float
    template: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    media: Path | None = None
    screenshot: Screenshot | None = None


class Project(_Model):
    version: Literal[1]
    product: Product
    source: Source
    layout: Layout
    subtitles: Subtitles
    dub: Dub
    twist: float
    cues: list[Cue]
    scenes: list[Scene]
    root: Path


# pydantic puts union branch names into error locations; they are not part of the yaml path.
_UNION_BRANCH_MARKERS = ("literal[", "tuple[", "Voice")


def _path(loc: tuple[int | str, ...]) -> str:
    out = ""
    for part in loc:
        if isinstance(part, int):
            out += f"[{part}]"
        elif not part.startswith(_UNION_BRANCH_MARKERS):
            out += f".{part}" if out else part
    return out


def _format(e: ValidationError) -> list[str]:
    return [f"{_path(err['loc'])}: {err['msg']}" if err["loc"] else err["msg"] for err in e.errors()]


_PARAM_TYPES: dict[str, tuple[type, ...]] = {"str": (str,), "int": (int,), "list": (list,), "bool": (bool,)}


def _param_ok(kind: str, value: Any) -> bool:
    return isinstance(value, _PARAM_TYPES[kind]) and not (kind == "int" and isinstance(value, bool))


def _check_cues(p: Project) -> list[str]:
    errs: list[str] = []
    a, b = p.source.range
    for i, cue in enumerate(p.cues):
        start, end = cue.at
        if start >= end:
            errs.append(f"cues[{i}].at must have start before end")
        if i and start < p.cues[i - 1].at[0]:
            errs.append(f"cues[{i}].at starts before cues[{i - 1}].at")
        elif i and p.cues[i - 1].at[1] > start:
            errs.append(f"cues[{i - 1}].at overlaps cues[{i}]")
        if start < a or end > b:
            errs.append(f"cues[{i}].at outside source.range")
        for lang in p.subtitles.languages:
            if lang not in cue.text:
                errs.append(f"cues[{i}].text missing '{lang}'")
            elif not cue.text[lang].strip():
                errs.append(f"cues[{i}].text.{lang} must not be empty")
        if isinstance(cue.voice, str):
            continue
        if cue.voice.speaker not in p.dub.speakers:
            errs.append(f"cues[{i}].voice.speaker '{cue.voice.speaker}' not in dub.speakers")
        if cue.voice.prompt is not None:
            ps, pe = cue.voice.prompt
            if ps >= pe:
                errs.append(f"cues[{i}].voice.prompt must have start before end")
            elif ps < a or pe > b:
                errs.append(f"cues[{i}].voice.prompt outside source.range")
    return errs


def _check_scene(i: int, scene: Scene, registry: dict[str, TemplateSpec], root: Path) -> list[str]:
    chosen = [x for x in (scene.template, scene.media, scene.screenshot) if x is not None]
    if len(chosen) != 1:
        return [f"scenes[{i}] needs exactly one of template, media, screenshot"]
    if scene.media is not None:
        return [] if (root / scene.media).exists() else [f"scenes[{i}].media '{scene.media}' not found"]
    if scene.template is None:
        return []
    spec = registry.get(scene.template)
    if spec is None:
        return [f"scenes[{i}].template '{scene.template}' unknown"]
    errs = []
    for f, value in scene.params.items():
        if f not in spec.fields:
            errs.append(f"scenes[{i}].params unknown field '{f}' for template '{spec.name}'")
        elif not _param_ok(spec.fields[f], value):
            errs.append(f"scenes[{i}].params.{f} must be of type {spec.fields[f]}")
    errs += [f"scenes[{i}].params missing field '{f}'" for f in sorted(spec.required - scene.params.keys())]
    return errs


def _check_scenes(p: Project, registry: dict[str, TemplateSpec]) -> list[str]:
    errs: list[str] = []
    a, b = p.source.range
    if not a <= p.twist <= b:
        errs.append(f"twist {p.twist} outside source.range [{a}, {b}]")
    if not p.scenes:
        return errs + ["scenes must not be empty"]
    prev = p.twist
    for i, scene in enumerate(p.scenes):
        if scene.until <= prev:
            errs.append(f"scenes[{i}].until must be greater than {prev}")
        prev = scene.until
        errs += _check_scene(i, scene, registry, p.root)
    if p.scenes[-1].until != b:
        errs.append(f"scenes[-1].until {p.scenes[-1].until} != source.range[1] {b}")
    return errs


def _check_source(p: Project) -> list[str]:
    if p.source.file is None:
        return ["source.file not set; run fetch"]
    path = p.root / p.source.file
    if not path.exists():
        return [f"source.file '{p.source.file}' not found"]
    try:
        duration = probe(path).duration
    except ToolError as e:
        return [f"source.file: {e}"]
    end = p.source.range[1]
    return [f"source.range[1] {end} exceeds source duration {duration}"] if end > duration else []


def _check_brand(p: Project) -> list[str]:
    logo = p.product.brand.logo
    if logo is not None and not (p.root / logo).is_file():
        return [f"product.brand.logo '{logo}' not found"]
    return []


def _check_rights(p: Project) -> list[str]:
    """Rights must be confirmed through `fetch`, which records them in source/metadata.json."""
    src = p.source
    target = shlex.quote(src.origin) if src.origin else "<url|file>"
    fix = f"ask the user to confirm their rights, then run `plot-twist-ads fetch {target} --i-have-rights`"
    needs_rights = src.license != "creativeCommon"
    if needs_rights and not src.rights_confirmed:
        return [f"source.rights_confirmed must be true for license '{src.license}'; {fix}"]
    meta_path = p.root / "source" / "metadata.json"
    if not meta_path.is_file():
        return []
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        meta = None
    if not isinstance(meta, dict):
        return ["source/metadata.json is not valid JSON; run fetch again"]
    if src.license != meta.get("license"):
        return [f"source.license '{src.license}' does not match source/metadata.json '{meta.get('license')}'; run fetch again"]
    if needs_rights and meta.get("rights_confirmed") is not True:
        return [f"source.rights_confirmed was not set by fetch; {fix}"]
    return []


def validate(
    p: Project,
    registry: dict[str, TemplateSpec],
    check_source: bool = True,
    scope: Literal["full", "source"] = "full",
) -> list[str]:
    """Cross-field rules; returns every error found. Scope "source" checks only the source (range, rights, file)."""
    errs: list[str] = []
    a, b = p.source.range
    if a >= b:
        errs.append(f"source.range [{a}, {b}] must have start before end")
    errs += _check_rights(p)
    if scope == "source":
        return errs + (_check_source(p) if check_source else [])
    errs += _check_cues(p)
    errs += _check_scenes(p, registry)
    errs += _check_brand(p)
    for lang in p.subtitles.languages:
        if lang not in p.layout.hook:
            errs.append(f"layout.hook missing '{lang}'")
        elif not p.layout.hook[lang].strip():
            errs.append(f"layout.hook.{lang} must not be empty")
    if check_source:
        errs += _check_source(p)
    return errs


def _resolve(p: Project) -> None:
    """Make relative paths absolute against the project root."""
    if p.source.file is not None:
        p.source.file = p.root / p.source.file
    if p.product.brand.logo is not None:
        p.product.brand.logo = p.root / p.product.brand.logo
    for scene in p.scenes:
        if scene.media is not None:
            scene.media = p.root / scene.media


def _yaml() -> YAML:
    y = YAML()  # round-trip: keeps comments and key order
    y.preserve_quotes = True
    y.indent(mapping=2, sequence=4, offset=2)
    y.width = 4096
    return y


def _read(dir: Path, y: YAML | None = None) -> Any:
    path = dir / PROJECT_FILE
    if not path.is_file():
        raise ProjectError([f"{path} not found; run `plot-twist-ads init {dir}`"])
    try:
        return (y or YAML(typ="safe")).load(path.read_text(encoding="utf-8"))
    except YAMLError as e:
        raise ProjectError([f"{PROJECT_FILE} is not valid YAML: {e}"]) from e


def load_project(
    dir: Path,
    registry: dict[str, TemplateSpec] | None = None,
    check_source: bool = True,
    scope: Literal["full", "source"] = "full",
) -> Project:
    """Load `<dir>/project.yaml`; raise one ProjectError listing every problem."""
    data = _read(dir)
    if not isinstance(data, dict):
        raise ProjectError([f"{PROJECT_FILE} must be a mapping at the top level"])
    try:
        project = Project.model_validate({**data, "root": dir})
    except ValidationError as e:
        raise ProjectError(_format(e)) from e
    errs = validate(project, load_registry() if registry is None else registry, check_source, scope)
    if errs:
        raise ProjectError(errs)
    _resolve(project)
    return project


def _check_source_section(data: Any) -> None:
    if not isinstance(data, dict):
        raise ProjectError([f"{PROJECT_FILE} must be a mapping at the top level"])
    if not isinstance(data.get("source"), dict):
        raise ProjectError([f"{PROJECT_FILE} has no `source:` mapping"])


def require_source_section(dir: Path) -> None:
    """Raise ProjectError unless `<dir>/project.yaml` exists and has a `source:` mapping."""
    _check_source_section(_read(dir))


def save_source(dir: Path, **fields: Any) -> None:
    """Update keys under `source:` in place, keeping the file's comments."""
    path = dir / PROJECT_FILE
    y = _yaml()
    data = _read(dir, y)
    _check_source_section(data)
    for key, value in fields.items():
        data["source"][key] = str(value) if isinstance(value, Path) else value
    with path.open("w", encoding="utf-8") as f:
        y.dump(data, f)


SKELETON = """\
# plot-twist-ads project. Edit this file, then run: fetch -> analyze -> build.
version: 1

product:
  name: Acme Notes
  url: https://acme.example        # optional
  pitch: Notes that write themselves.   # optional
  brand:
    primary: "#ff5a36"
    font: Montserrat
    # logo: assets/logo.png        # optional, relative to this folder

source:
  file: null                       # set by `fetch`
  origin: null                     # set by `fetch`
  license: creativeCommon          # creativeCommon | standard | user-owned
  rights_confirmed: false          # must be true unless license is creativeCommon
  range: [0, 10]                   # seconds of the source clip that are used

layout:
  format: "9:16"
  movie_box: auto                  # auto | [x, y, w, h] in source pixels
  hook:                            # text shown above the clip until the twist, one per subtitle language
    en: What happens next?

subtitles:
  languages: [en]                  # first = primary line; add a second language for a smaller line

dub:
  language: en                     # a language Chatterbox cannot speak means subtitles only
  speakers:
    a: {}

twist: 6.0                         # second where the clip cuts to the product segment

cues:                              # sorted, non-overlapping, inside source.range
  - at: [1.0, 3.0]
    text: {en: "Original line, kept as is."}
    voice: keep
  - at: [3.5, 5.5]
    text: {en: "A new line in the actor's own voice."}
    voice:
      speaker: a
      say: A new line in the actor's own voice.
      # prompt: [3.5, 5.5]         # audio that is cloned; defaults to `at`

scenes:                            # contiguous from `twist` to source.range[1]
  - until: 8.0
    template: title
    params:
      kicker: Meet Acme
      title: Notes that write themselves
      subtitle: No typing. No tidying.
  - until: 10.0
    template: end-card
    params:
      name: Acme Notes
      url: acme.example
      tagline: Try it free.
      credit: ""
  # A scene can also use one of these instead of `template`:
  # - until: 10.0
  #   media: assets/demo.mp4
  # - until: 10.0
  #   screenshot: {url: "https://acme.example", scroll: true}
"""


def write_skeleton(dir: Path) -> Path:
    """Write a commented project.yaml into `dir` (created if needed); never overwrites."""
    path = dir / PROJECT_FILE
    if path.exists():
        raise ProjectError([f"{path} already exists; refusing to overwrite"])
    dir.mkdir(parents=True, exist_ok=True)
    path.write_text(SKELETON, encoding="utf-8")
    return path
