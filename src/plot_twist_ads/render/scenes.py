"""Scene videos: templates, images, clips and web pages, each rendered to a 1080x1920 30 fps mp4."""

import base64
import mimetypes
from pathlib import Path

from PIL import Image

from ..cache import cache_key, is_fresh, mark
from ..errors import ProjectError
from ..media import run
from ..project import Project, Scene
from ..templates import DEFAULT_ROOT, load_registry
from .chrome import Chrome
from .layout import HEIGHT, WIDTH
from .overlay import FPS, jinja_env

MONO = "JetBrains Mono"
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
LINE_KINDS = ("prompt", "out", "ok", "dim")
GRID_ITEMS = (2, 6)
ENCODE = ["-c:v", "libx264", "-crf", "16", "-preset", "fast", "-pix_fmt", "yuv420p", "-r", str(FPS)]

# A blurred, zoomed copy of the picture fills the frame; the picture itself is fitted inside it.
_FIT = (
    f"split[a][b];[a]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,crop={WIDTH}:{HEIGHT},boxblur=40:5,setsar=1[bg];"
    f"[b]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1[fg];"
    "[bg][fg]overlay=(W-w)/2:(H-h)/2"
)


def _scene_errors(i: int, scene: Scene) -> list[str]:
    if scene.template is None:
        return []
    params, at = scene.params, f"scenes[{i}].params"
    errs: list[str] = []
    if scene.template == "terminal":
        if not params["lines"]:
            errs.append(f"{at}.lines must not be empty")
        for j, line in enumerate(params["lines"]):
            if not (isinstance(line, dict) and len(line) == 1 and next(iter(line)) in LINE_KINDS and isinstance(next(iter(line.values())), str)):
                errs.append(f"{at}.lines[{j}] must be one of {', '.join(LINE_KINDS)} with a string, e.g. {{prompt: ls}}")
    elif scene.template == "feature-grid":
        lo, hi = GRID_ITEMS
        if not lo <= len(params["items"]) <= hi:
            errs.append(f"{at}.items needs {lo} to {hi} entries, got {len(params['items'])}")
        for j, item in enumerate(params["items"]):
            if not (isinstance(item, dict) and set(item) <= {"icon", "name", "text"} and all(isinstance(v, str) for v in item.values())):
                errs.append(f"{at}.items[{j}] must be a mapping with string icon, name, text")
    elif scene.template == "steps":
        if not params["steps"]:
            errs.append(f"{at}.steps must not be empty")
        errs += [f"{at}.steps[{j}] must be a string" for j, s in enumerate(params["steps"]) if not isinstance(s, str)]
    return errs


def check_scenes(project: Project) -> None:
    """Raise ProjectError for template params whose list entries have the wrong shape (the schema only checks types)."""
    errs = [e for i, scene in enumerate(project.scenes) for e in _scene_errors(i, scene)]
    if errs:
        raise ProjectError(errs)


def _fonts(project: Project, scene: Scene) -> tuple[str, ...]:
    """Families the page must have loaded: the brand font (Montserrat is only its fallback, so it is not checked when the brand
    font differs), and the mono font only where the template shows monospace text."""
    fonts = (project.product.brand.font,)
    if scene.template == "terminal" or (scene.template == "end-card" and scene.params.get("url")):
        fonts += (MONO,)
    return fonts


def _logo_uri(project: Project) -> str | None:
    """`product.brand.logo` as a data URI (a page set from a string cannot load file:// images)."""
    logo = project.product.brand.logo
    if logo is None:
        return None
    mime = mimetypes.guess_type(logo.name)[0] or "image/png"
    return f"data:{mime};base64,{base64.b64encode(logo.read_bytes()).decode()}"


def _encode(inputs: list[str], graph: str, frames: int, out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    run(["ffmpeg", "-v", "error", "-nostdin", "-y", *inputs, "-filter_complex", f"[0:v]{graph}[v]", "-map", "[v]",
         "-an", "-frames:v", str(frames), *ENCODE, str(out)])  # fmt: skip
    return out


def _push_in(image: Path, frames: int, out: Path) -> Path:
    """Image fitted over a blurred fill, slowly zooming 1.0 -> 1.06 (rendered at 2x so the zoom does not jitter)."""
    zoom = f"zoompan=z='1+0.06*on/{frames}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s={WIDTH}x{HEIGHT}:fps={FPS}"
    graph = f"{_FIT},scale={WIDTH * 2}:{HEIGHT * 2},{zoom},setsar=1"
    return _encode(["-loop", "1", "-framerate", str(FPS), "-i", str(image)], graph, frames, out)


def _clip(video: Path, dur: float, frames: int, out: Path) -> Path:
    """Video fitted over a blurred fill, cut to `dur`; a shorter clip freezes on its last frame."""
    graph = f"fps={FPS},{_FIT},tpad=stop_mode=clone:stop_duration={dur:.3f},trim=end={dur:.3f},setpts=PTS-STARTPTS,setsar=1"
    return _encode(["-i", str(video)], graph, frames, out)


def _scroll(image: Path, dur: float, frames: int, out: Path) -> Path:
    """Pan a tall page top to bottom over the whole scene."""
    graph = f"crop={WIDTH}:{HEIGHT}:0:'(ih-{HEIGHT})*min(t/{dur:.3f},1)',setsar=1"
    return _encode(["-loop", "1", "-framerate", str(FPS), "-i", str(image)], graph, frames, out)


def _template(chrome: Chrome, project: Project, scene: Scene, dur: float, out: Path) -> Path:
    spec = load_registry()[scene.template]
    ctx = {f: scene.params.get(f) for f in spec.fields}
    html = jinja_env().get_template(f"scenes/{scene.template}.html").render(
        brand=project.product.brand, product=project.product, dur=dur, logo=_logo_uri(project), **ctx
    )
    return chrome.film(html, out, dur, WIDTH, HEIGHT, FPS, fonts=_fonts(project, scene))


def render_scene(chrome: Chrome, project: Project, i: int, start: float, work: Path) -> Path:
    """Render `project.scenes[i]` (which runs from `start` to its `until`) to `work/scenes/scene<i>.mp4`; cached per scene."""
    scene = project.scenes[i]
    dur = scene.until - start
    frames = round(dur * FPS)
    out = work / "scenes" / f"scene{i}.mp4"
    parts: list = [scene.model_dump(mode="json"), project.product.model_dump(mode="json"), start, scene.media]
    if scene.template:
        parts += [load_registry()[scene.template].path, DEFAULT_ROOT / "macros.html", DEFAULT_ROOT / "base.css", project.product.brand.logo]
    key = cache_key(*parts)
    if out.is_file() and is_fresh(work / "scenes", f"scene{i}", key):
        return out

    if scene.template:
        _template(chrome, project, scene, dur, out)
    elif scene.media:
        if scene.media.suffix.lower() in IMAGE_SUFFIXES:
            _push_in(scene.media, frames, out)
        else:
            _clip(scene.media, dur, frames, out)
    else:
        shot = chrome.screenshot(scene.screenshot.url, work / "scenes" / f"scene{i}.png", WIDTH, HEIGHT, full_page=scene.screenshot.scroll)
        with Image.open(shot) as im:
            tall = im.height > HEIGHT
        if scene.screenshot.scroll and tall:
            _scroll(shot, dur, frames, out)
        else:
            _push_in(shot, frames, out)
    mark(work / "scenes", f"scene{i}", key)
    return out
