"""Shared pytest fixtures and helpers; later tasks extend this module."""

import re
import shutil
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


def load_dub(root: Path, changes: dict | None = None):
    """Load tests/fixtures/valid.yaml (with `changes`) as a Project with the title/end-card templates registered."""
    from plot_twist_ads.project import load_project
    from plot_twist_ads.templates import TemplateSpec

    registry = {
        "title": TemplateSpec("title", root, {"title": "str", "subtitle": "str"}, {"title"}),
        "end-card": TemplateSpec("end-card", root, {"name": "str"}, {"name"}),
    }
    return load_project(make(root, changes), registry, check_source=False)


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


def voice_tone(seconds: float) -> np.ndarray:
    """Vibrato tone around 180 Hz that pyin tracks as a voice."""
    from plot_twist_ads.dub.plan import SR

    t = np.arange(int(seconds * SR)) / SR
    return 0.4 * np.sin(2 * np.pi * (180 + 20 * np.sin(2 * np.pi * 3 * t)) * t)
