import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .errors import ToolError


@dataclass(frozen=True)
class Probe:
    duration: float
    width: int | None
    height: int | None
    fps: float | None
    has_audio: bool


def _run(cmd: list[str]) -> bytes:
    try:
        proc = subprocess.run(cmd, capture_output=True)
    except FileNotFoundError as e:
        raise ToolError(f"{cmd[0]} not found; run `plot-twist-ads doctor`") from e
    if proc.returncode != 0:
        tail = "\n".join(proc.stderr.decode(errors="replace").splitlines()[-20:])
        raise ToolError(f"{cmd[0]} failed (exit {proc.returncode}):\n{tail}")
    return proc.stdout


def run(cmd: list[str]) -> str:
    """Run `cmd` and return stdout; non-zero exit raises ToolError with the last 20 stderr lines."""
    return _run(cmd).decode(errors="replace")


def _fps(rate: str | None) -> float | None:
    if not rate:
        return None
    num, _, den = rate.partition("/")
    try:
        n, d = float(num), float(den or 1)
    except ValueError:
        return None
    return n / d if d else None


def probe(path: Path) -> Probe:
    info = json.loads(
        run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)])
    )
    streams = info.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    duration = info.get("format", {}).get("duration")
    if duration is None:
        duration = next((s["duration"] for s in streams if "duration" in s), 0)
    return Probe(
        duration=float(duration),
        width=video.get("width") if video else None,
        height=video.get("height") if video else None,
        fps=_fps(video.get("avg_frame_rate")) if video else None,
        has_audio=any(s.get("codec_type") == "audio" for s in streams),
    )


def load_wav(path: Path, sr: int = 44100, start: float = 0, end: float | None = None, channels: int = 1) -> np.ndarray:
    """Decode audio (any ffmpeg-readable file) to float32 at `sr`, optionally the [start, end] window.

    Mono gives shape (n,); `channels` > 1 gives (n, channels)."""
    cmd = ["ffmpeg", "-v", "error", "-nostdin"]
    if start:
        cmd += ["-ss", f"{start:.6f}"]
    if end is not None:
        cmd += ["-t", f"{end - start:.6f}"]
    cmd += ["-i", str(path), "-vn", "-ac", str(channels), "-ar", str(sr), "-f", "f32le", "-"]
    x = np.frombuffer(bytearray(_run(cmd)), dtype="<f4").astype(np.float32, copy=False)
    return x.reshape(-1, channels) if channels > 1 else x


def write_wav(path: Path, x: np.ndarray, sr: int = 44100, subtype: str = "PCM_16") -> Path:
    import soundfile as sf

    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), x, sr, subtype=subtype)
    return path
