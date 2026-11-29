"""Check a rendered promo: duration, resolution and a visible subtitle band at a cue midpoint.

Usage: python tests/smoke_check.py VIDEO SUBS_Y
Standalone: needs only numpy, ffmpeg and ffprobe on PATH. Exits 0 when every check passes, else 1.
"""

import json
import subprocess
import sys

import numpy as np

WIDTH, HEIGHT = 1080, 1920
DURATION_S, DURATION_TOL_S = 10.0, 0.1
SUBS_H = 260
MIN_BAND_STD = 10.0
CUE_MIDPOINTS_S = (2.25, 4.9)  # midpoints of the cues in examples/cc-demo/project.yaml


def probe(video: str) -> tuple[float, int, int]:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:format=duration", "-of", "json", video],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    data = json.loads(out)
    stream = data["streams"][0]
    return float(data["format"]["duration"]), stream["width"], stream["height"]


def band_std(video: str, t: float, y: int) -> float:
    """Luma standard deviation of the subtitle band [y, y + SUBS_H) in the frame at `t` seconds."""
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{t:.3f}", "-i", video, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        check=True,
        capture_output=True,
    ).stdout
    frame = np.frombuffer(raw, dtype=np.uint8).reshape(HEIGHT, WIDTH)
    return float(frame[y : y + SUBS_H].std())


def check(video: str, subs_y: int) -> list[str]:
    duration, width, height = probe(video)
    failures = []
    if abs(duration - DURATION_S) > DURATION_TOL_S:
        failures.append(f"duration {duration:.2f}s, expected {DURATION_S:g}s +/- {DURATION_TOL_S:g}s")
    if (width, height) != (WIDTH, HEIGHT):
        failures.append(f"resolution {width}x{height}, expected {WIDTH}x{HEIGHT}")
        return failures  # the band maths below assumes the expected frame size
    for t in CUE_MIDPOINTS_S:
        std = band_std(video, t, subs_y)
        if std <= MIN_BAND_STD:
            failures.append(f"subtitle band y={subs_y}..{subs_y + SUBS_H} at t={t}s has luma std {std:.1f}, expected > {MIN_BAND_STD:g}")
    return failures


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    video, subs_y = argv[1], int(argv[2])
    failures = check(video, subs_y)
    for f in failures:
        print(f"FAIL: {f}", file=sys.stderr)
    if not failures:
        print(f"ok: {video} is {DURATION_S:g}s {WIDTH}x{HEIGHT} with visible subtitles")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
