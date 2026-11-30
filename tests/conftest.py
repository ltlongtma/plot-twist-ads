"""Shared pytest fixtures and helpers; later tasks extend this module."""

import json
import re
import shutil
import socket
import subprocess
from pathlib import Path

import numpy as np
import pytest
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


def write_metadata(root: Path, **kw) -> Path:
    """Write root/source/metadata.json with `kw` as its keys (what `fetch` records)."""
    path = root / "source" / "metadata.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(kw), encoding="utf-8")
    return path


def _ffmpeg(out: Path, *args: str) -> Path:
    subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", "-y", *args, "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(out)],
        check=True,
    )
    return out


@pytest.fixture(scope="session")
def clips(tmp_path_factory) -> Path:
    return tmp_path_factory.mktemp("clips")


@pytest.fixture(scope="session")
def plain_clip(clips) -> Path:
    """3 s 1280x720 test pattern with a 220 Hz tone."""
    return _ffmpeg(
        clips / "plain.mp4", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=25:d=3", "-f", "lavfi", "-i", "sine=f=220:d=3", "-shortest"
    )


@pytest.fixture(scope="session")
def letterboxed_clip(clips) -> Path:
    """3 s 1920x800 test pattern padded with black bars to 1920x1080."""
    return _ffmpeg(
        clips / "letterbox.mp4", "-f", "lavfi", "-i", "testsrc2=s=1920x800:r=25:d=3", "-vf", "pad=1920:1080:0:140:black"
    )


@pytest.fixture(scope="session")
def red_then_blue_clip(clips) -> Path:
    """10 s 320x180 clip: red until 5 s, then blue, with a 220 Hz tone."""
    return _ffmpeg(
        clips / "red_blue.mp4",
        "-f", "lavfi", "-i", "color=c=red:s=320x180:r=25:d=5",
        "-f", "lavfi", "-i", "color=c=blue:s=320x180:r=25:d=5",
        "-f", "lavfi", "-i", "sine=f=220:d=10",
        "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]", "-map", "[v]", "-map", "2:a", "-shortest",
    )  # fmt: skip


@pytest.fixture(scope="session")
def speech_clip(clips) -> Path:
    """6 s clip with synthesized speech (macOS `say`, else a vibrato tone) over low noise."""
    voice = clips / "speech.wav"
    if shutil.which("say"):
        subprocess.run(["say", "-o", str(clips / "speech.aiff"), "plot twist ads turn a movie clip into a promo, and the actor sounds the same"], check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(clips / "speech.aiff"), "-ar", "44100", "-t", "6", str(voice)], check=True)
    else:
        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i", "aevalsrc=0.4*sin(2*PI*(180+30*sin(2*PI*3*t))*t):d=6:s=44100", str(voice)], check=True)
    return _ffmpeg(
        clips / "speech.mp4",
        "-f", "lavfi", "-i", "color=c=black:s=320x180:r=25:d=6",
        "-i", str(voice),
        "-f", "lavfi", "-i", "anoisesrc=a=0.01:d=6",
        "-filter_complex", "[1:a][2:a]amix=inputs=2:duration=longest[a]", "-map", "0:v", "-map", "[a]", "-t", "6",
    )  # fmt: skip


def stats(**kw):
    """TakeStats factory with neutral defaults (a perfect, 1 s take)."""
    from plot_twist_ads.dub.plan import TakeStats

    base = dict(path=Path("t.wav"), exaggeration=0.5, seed=1, heard="", match=1.0, median_st=10.0, iqr_st=1.0, duration=1.0)
    return TakeStats(**{**base, **kw})


def load_dub(root: Path, changes: dict | None = None, check_source: bool = False):
    """Load tests/fixtures/valid.yaml (with `changes`) as a Project against the real template registry."""
    from plot_twist_ads.project import load_project

    return load_project(make(root, changes), check_source=check_source)


@pytest.fixture
def dub_project(tmp_path):
    return load_dub(tmp_path)


def stems_from(tmp_path: Path, vocals: np.ndarray, rest: np.ndarray | None = None):
    """Write vocals.wav / rest.wav under tmp_path/stems (rest defaults to silence) and return Stems."""
    from plot_twist_ads.dub.plan import SR
    from plot_twist_ads.media import write_wav
    from plot_twist_ads.stems import Stems

    rest = np.zeros_like(vocals) if rest is None else rest
    write_wav(tmp_path / "stems" / "vocals.wav", vocals.astype(np.float32), SR)
    write_wav(tmp_path / "stems" / "rest.wav", rest.astype(np.float32), SR)
    return Stems(tmp_path / "stems" / "vocals.wav", tmp_path / "stems" / "rest.wav")


def voice_tone(seconds: float, hz: float = 180.0) -> np.ndarray:
    """Vibrato tone around `hz` (default 180) that pyin tracks as a voice."""
    from plot_twist_ads.dub.plan import SR

    t = np.arange(int(seconds * SR)) / SR
    return 0.4 * np.sin(2 * np.pi * (hz + 20 * np.sin(2 * np.pi * 3 * t)) * t)


@pytest.fixture(scope="session")
def letterbox10_clip(clips) -> Path:
    """10 s 1920x1080 clip: 1920x800 test pattern letterboxed with black bars, with a 220 Hz tone."""
    return _ffmpeg(
        clips / "letterbox10.mp4",
        "-f", "lavfi", "-i", "testsrc2=s=1920x800:r=25:d=10",
        "-f", "lavfi", "-i", "sine=f=220:d=10",
        "-vf", "pad=1920:1080:0:140:black", "-shortest",
    )  # fmt: skip


@pytest.fixture
def project_fixture(tmp_path, letterbox10_clip):
    """The valid.yaml project on the letterboxed 10 s source: box [0,140,1920,800], twist 6, subtitles vi+en, all cues kept."""
    (tmp_path / "source").mkdir()
    shutil.copy(letterbox10_clip, tmp_path / "source" / "clip.mp4")
    return load_dub(
        tmp_path,
        {"source.file": "source/clip.mp4", "layout.movie_box": [0, 140, 1920, 800], "cues[1].voice": "keep"},
        check_source=True,
    )


@pytest.fixture(scope="session")
def chrome():
    from plot_twist_ads.render.chrome import Chrome

    with Chrome() as c:
        yield c


@pytest.fixture(scope="session")
def google_fonts():
    """Skip tests that need Google Fonts when it is unreachable."""
    try:
        socket.create_connection(("fonts.googleapis.com", 443), 2).close()
    except OSError:
        pytest.skip("Google Fonts unreachable")


def frame(path: Path, t: float) -> np.ndarray:
    """The RGBA frame at `t` seconds as an (h, w, 4) uint8 array."""
    from plot_twist_ads.media import probe

    p = probe(path)
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{t:.3f}", "-i", str(path), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgba", "-"],
        check=True,
        capture_output=True,
    ).stdout
    return np.frombuffer(raw, dtype=np.uint8).reshape(p.height, p.width, 4)


def mean_luma(img: np.ndarray) -> float:
    return float((img[..., :3] @ np.array([0.299, 0.587, 0.114])).mean())


def alpha_coverage(img: np.ndarray) -> float:
    """Fraction of pixels that are not fully transparent."""
    return float((img[..., 3] > 0).mean())


def _luma(img: np.ndarray) -> np.ndarray:
    return img[..., :3] @ np.array([0.299, 0.587, 0.114])


def luma_std(img: np.ndarray) -> float:
    return float(_luma(img).std())


def band_std(img: np.ndarray, y: int, h: int) -> float:
    """Luma standard deviation of the rows [y, y + h)."""
    return float(_luma(img[y : y + h]).std())


SAMPLE_PARAMS = {
    "title": {"kicker": "Meet Acme", "title": "Notes that write themselves", "subtitle": "No typing. No tidying."},
    "terminal": {
        "title": "acme",
        "lines": [{"prompt": "acme sync"}, {"out": "Reading 3 notes"}, {"ok": "Done in 2 s"}, {"dim": "next sync in 1 h"}],
    },
    "feature-grid": {
        "title": "Why Acme",
        "items": [{"icon": "⚡", "name": "Fast", "text": "Instant sync"}, {"icon": "🔒", "name": "Private", "text": "Local first"}, {"name": "Open", "text": "MIT"}],
    },
    "steps": {"title": "Get started", "steps": ["Install Acme", "Open a [[note]]", "Sync COUNT3 devices"]},
    "offer": {"headline": "Launch week", "price": "$9", "cta": "Start free"},
    "end-card": {"name": "Acme Notes", "url": "acme.example", "tagline": "Try it free.", "credit": "Clip: CC BY Example"},
}


@pytest.fixture
def sample_params() -> dict:
    return SAMPLE_PARAMS


def _scene_project(root: Path, scenes: list[dict]):
    """valid.yaml with `scenes` replaced (the last must end at 10) and no source file."""
    return load_dub(root, {"scenes": scenes})


def one_scene_project(root: Path, template: str, params: dict):
    """Project whose first scene (6 -> 8 s) is `template`, followed by an end card to 10 s."""
    return _scene_project(root, [{"until": 8.0, "template": template, "params": params}, {"until": 10.0, "template": "end-card", "params": {"name": "Acme"}}])


def media_project(root: Path, media: Path, until: float = 8.0):
    """Project whose first scene (6 -> `until`) is the media file copied into the project folder."""
    shutil.copy(media, root / media.name)
    scenes: list[dict] = [{"until": until, "media": media.name}]
    if until < 10:
        scenes.append({"until": 10.0, "template": "end-card", "params": {"name": "Acme"}})
    return _scene_project(root, scenes)


def screenshot_project(root: Path, url: str, scroll: bool):
    return _scene_project(root, [{"until": 8.0, "screenshot": {"url": url, "scroll": scroll}}, {"until": 10.0, "template": "end-card", "params": {"name": "Acme"}}])


@pytest.fixture(scope="session")
def png(tmp_path_factory) -> Path:
    """A 900x600 gradient picture (landscape, so it needs the blurred fill)."""
    from PIL import Image

    x = np.linspace(0, 255, 900, dtype=np.uint8)
    img = np.stack([np.tile(x, (600, 1)), np.tile(x[::-1], (600, 1)), np.full((600, 900), 90, np.uint8)], axis=-1)
    path = tmp_path_factory.mktemp("img") / "pic.png"
    Image.fromarray(img).save(path)
    return path
