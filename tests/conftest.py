"""Shared pytest fixtures and helpers; later tasks extend this module."""

import re
import subprocess
from pathlib import Path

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
