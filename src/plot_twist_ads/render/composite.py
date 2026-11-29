"""Final video: movie band, hook, scenes and subtitles over black, with the dubbed or original audio."""

import json
from contextlib import nullcontext
from pathlib import Path

from ..analyze import analyze
from ..dub.mix import LIMITER
from ..errors import ToolError
from ..media import probe, run
from ..project import Project, load_project
from .chrome import Chrome
from .layout import HEIGHT, WIDTH, Geometry, geometry
from .overlay import FPS, hook_png, subtitle_track
from .scenes import check_scenes, render_scene

AUDIO_SR = 44100


def prepare_audio(project: Project, mix: Path | None, work: Path) -> Path:
    """The dub mix if given; else the source range through limiter + loudnorm (silence if the source has no audio)."""
    if mix is not None:
        return mix
    a, b = project.source.range
    out = work / "audio.wav"
    out.parent.mkdir(parents=True, exist_ok=True)
    if probe(project.source.file).has_audio:
        src = ["-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", str(project.source.file), "-vn"]
    else:
        src = ["-f", "lavfi", "-t", f"{b - a:.3f}", "-i", f"anullsrc=r={AUDIO_SR}:cl=stereo"]
    run(["ffmpeg", "-v", "error", "-nostdin", "-y", *src, "-af", LIMITER, "-ar", str(AUDIO_SR), "-ac", "2", str(out)])
    return out


def composite(
    project: Project, geo: Geometry, scenes: list[Path], subs: Path, hook: Path, audio: Path, out: Path
) -> Path:
    """Black canvas; movie band until the twist, hook above it; scenes full-frame from the twist; subtitles throughout."""
    a, b = project.source.range
    total, twist = b - a, project.twist - a
    x, y, w, h = geo.crop
    n = len(scenes)
    hook_in, subs_in, audio_in = n + 1, n + 2, n + 3
    graph = ";".join(
        [
            f"color=black:s={WIDTH}x{HEIGHT}:r={FPS}:d={total:.3f}[bg]",
            f"[0:v]trim=0:{twist:.3f},setpts=PTS-STARTPTS,crop={w}:{h}:{x}:{y},scale={WIDTH}:{geo.movie_h},setsar=1[mv]",
            f"[bg][mv]overlay=0:{geo.movie_y}:eof_action=pass[a]",
            f"[a][{hook_in}:v]overlay=0:{geo.hook_y}:enable='lt(t,{twist:.3f})'[b]",
            *[f"[{k}:v]setsar=1[s{k}]" for k in range(1, n + 1)],
            "".join(f"[s{k}]" for k in range(1, n + 1)) + f"concat=n={n}:v=1:a=0,setpts=PTS-STARTPTS+{twist:.3f}/TB[br]",
            "[b][br]overlay=0:0:eof_action=pass[c]",
            f"[c][{subs_in}:v]overlay=0:{geo.subs_y}:eof_action=pass,format=yuv420p[v]",
        ]
    )  # fmt: skip
    out.parent.mkdir(parents=True, exist_ok=True)
    run(
        ["ffmpeg", "-v", "error", "-nostdin", "-y",
         "-ss", f"{a:.3f}", "-t", f"{total:.3f}", "-i", str(project.source.file),
         *[arg for s in scenes for arg in ("-i", str(s))],
         "-loop", "1", "-framerate", str(FPS), "-t", f"{total:.3f}", "-i", str(hook),
         "-i", str(subs), "-i", str(audio),
         "-filter_complex", graph, "-map", "[v]", "-map", f"{audio_in}:a", "-t", f"{total:.3f}", "-r", str(FPS),
         "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)]
    )  # fmt: skip
    return out


def resolve_movie_box(project: Project) -> tuple[int, int, int, int]:
    """`layout.movie_box`, running `analyze` first when it is 'auto'."""
    box = project.layout.movie_box
    if box != "auto":
        return box
    return tuple(json.loads(analyze(project.root).read_text(encoding="utf-8"))["movie_box"])


def render(dir: Path, mix: Path | None = None, chrome: Chrome | None = None) -> Path:
    """Render `out/video.mp4` from project.yaml; `mix` replaces the source audio (e.g. the dub mix). Always renders.

    A `chrome` that is already running is reused (one browser per thread); otherwise one is started."""
    if mix is not None and not mix.is_file():
        raise ToolError(f"mix file {mix} not found")
    project = load_project(dir)
    check_scenes(project)
    geo = geometry(resolve_movie_box(project))
    work = project.root / "work"
    with nullcontext(chrome) if chrome else Chrome() as chrome:
        hook = hook_png(chrome, project, work / "hook.png")
        subs = subtitle_track(chrome, project, work / "subs.mov")
        scenes, start = [], project.twist
        for i, scene in enumerate(project.scenes):
            scenes.append(render_scene(chrome, project, i, start, work))
            start = scene.until
    return composite(project, geo, scenes, subs, hook, prepare_audio(project, mix, work), project.root / "out" / "video.mp4")
