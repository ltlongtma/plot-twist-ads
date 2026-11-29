"""Jinja environment plus the hook image and the subtitle track (transparent overlays)."""

import re
import tempfile
from pathlib import Path

from jinja2 import Environment, PackageLoader, StrictUndefined
from markupsafe import Markup
from PIL import Image

from ..media import run
from ..project import Project
from .chrome import Chrome
from .layout import SUBS_H, WIDTH

HOOK_H = 300
FPS = 30

_TOKEN = re.compile(r"\[\[(.+?)\]\]|COUNT(\d+)")


def _tokens(s: str) -> list[tuple[str, str | Markup | int]]:
    """Split a line into ("text", s) / ("mark", s) for `[[s]]` / ("count", n) for `COUNT<n>`; markup-ness is kept."""
    raw, wrap, out, pos = str(s), (Markup if isinstance(s, Markup) else str), [], 0
    for m in _TOKEN.finditer(raw):
        if m.start() > pos:
            out.append(("text", wrap(raw[pos : m.start()])))
        out.append(("mark", wrap(m[1])) if m[1] is not None else ("count", int(m[2])))
        pos = m.end()
    if pos < len(raw):
        out.append(("text", wrap(raw[pos:])))
    return out


def jinja_env() -> Environment:
    env = Environment(loader=PackageLoader("plot_twist_ads", "templates"), autoescape=True, undefined=StrictUndefined)
    env.filters["tokens"] = _tokens
    return env


def _lines(project: Project, texts: dict[str, str]) -> dict[str, str | None]:
    primary, *rest = project.subtitles.languages
    return {"primary": texts[primary], "secondary": texts[rest[0]] if rest else None}


def _render(project: Project, template: str, texts: dict[str, str]) -> str:
    return jinja_env().get_template(template).render(
        brand=project.product.brand, product=project.product, **_lines(project, texts)
    )


def hook_png(chrome: Chrome, project: Project, out: Path) -> Path:
    """1080x300 transparent hook text (primary language large, second language small)."""
    html = _render(project, "subtitles/hook.html", project.layout.hook)
    return chrome.still(html, out, WIDTH, HOOK_H, transparent=True)


def _concat_line(path: Path) -> str:
    return "file '" + str(path).replace("'", "'\\''") + "'\n"


def subtitle_track(chrome: Chrome, project: Project, out: Path) -> Path:
    """Alpha .mov (png codec, 30 fps) as long as source.range: one still per cue, transparent between cues."""
    start, end = project.source.range
    total = end - start
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        blank = tmp / "blank.png"
        Image.new("RGBA", (WIDTH, SUBS_H)).save(blank)
        parts: list[tuple[Path, float]] = []
        t = 0.0
        for i, cue in enumerate(project.cues):
            a, b = cue.at[0] - start, cue.at[1] - start
            png = chrome.still(_render(project, "subtitles/subtitle.html", cue.text), tmp / f"cue{i:03d}.png", WIDTH, SUBS_H, transparent=True)
            if a > t:
                parts.append((blank, a - t))
            parts.append((png, b - a))
            t = b
        if total > t:
            parts.append((blank, total - t))
        listing = tmp / "subs.txt"
        listing.write_text("".join(_concat_line(p) + f"duration {d:.3f}\n" for p, d in parts) + _concat_line(parts[-1][0]))
        run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "concat", "-safe", "0", "-i", str(listing),
             "-vf", f"fps={FPS},format=rgba", "-t", f"{total:.3f}", "-c:v", "png", str(out)])  # fmt: skip
    return out
