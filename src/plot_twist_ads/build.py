"""One-shot build: validate, analyze, dub when possible, render, report."""

import json
from pathlib import Path

import typer

from . import cache
from .dub import mix
from .dub.plan import DUB_LANGUAGES
from .project import load_project
from .render import composite
from .render.chrome import Chrome
from .render.scenes import check_scenes
from .report import build_report, qa_sheet
from .templates import DEFAULT_ROOT


def _dub_step(project) -> tuple[dict, Path | None, dict]:
    """(status, mix path or None, choices). Decides skipping before anything touches the TTS environment."""
    language = project.dub.language
    if language not in DUB_LANGUAGES:
        return {"status": "skipped", "reason": f"language '{language}' not supported by Chatterbox; kept original audio"}, None, {}
    if all(isinstance(c.voice, str) for c in project.cues):
        return {"status": "skipped", "reason": "no voiced cues"}, None, {}
    mix_path, choices = mix.dub(project.root)
    return {"status": "done"}, mix_path, choices


def _stamp(key: str, video: Path) -> str:
    """The render key tied to the video it produced, so any other write to out/video.mp4 makes it stale."""
    st = video.stat()
    return f"{key}:{st.st_size}:{st.st_mtime_ns}"


def build(dir: Path, *, chrome: Chrome | None = None) -> Path:
    """Build out/video.mp4, out/report.json and out/qa.jpg; print warnings; return the report path.

    A running `chrome` is reused (one browser per thread)."""
    project = load_project(dir)
    check_scenes(project)
    composite.resolve_movie_box(project)  # runs analyze when the box is 'auto'
    dub_status, mix_path, choices = _dub_step(project)

    work = project.root / "work"
    video = project.root / "out" / "video.mp4"
    sources = [project.source.file, project.product.brand.logo, *(s.media for s in project.scenes)]
    key = cache.cache_key(
        project.root / "project.yaml",
        mix_path,
        sorted(p for p in DEFAULT_ROOT.rglob("*") if p.is_file()),
        [s for s in sources if s is not None],
    )
    if not (video.is_file() and cache.is_fresh(work, "render", _stamp(key, video))):
        composite.render(project.root, mix_path, chrome)
        cache.mark(work, "render", _stamp(key, video))

    report = build_report(project, video, dub_status, choices)
    qa_sheet(project, video, project.root / "out" / "qa.jpg")
    path = project.root / "out" / "report.json"
    path.write_text(json.dumps(report, indent=1, allow_nan=False), encoding="utf-8")
    for w in report["warnings"]:
        typer.echo(f"warning: {w}", err=True)
    return path
