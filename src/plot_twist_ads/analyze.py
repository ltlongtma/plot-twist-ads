"""Analyze the source clip: movie box, scene cuts, transcript with delivery stats, contact sheet."""

import json
import math
import re
import tempfile
from collections import Counter
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import audio, media, whisper
from .cache import cache_key, is_fresh, mark
from .project import load_project

THUMB_W = 270
LABEL_H = 20
SHEET_STEP = 2.0
ANALYSIS_VERSION = 2  # bump when analysis.json gains or changes fields, so cached analyses recompute


def detect_movie_box(video: Path, times: list[float]) -> tuple[int, int, int, int]:
    """(x, y, w, h) of the picture inside black bars: the most frequent cropdetect result over 1 s at each time."""
    found: Counter[tuple[int, int, int, int]] = Counter()
    for t in times:
        out = media.run(
            ["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{t:.3f}", "-t", "1", "-i", str(video),
             "-vf", "cropdetect=24:2:0,metadata=print:file=-", "-an", "-f", "null", "-"]
        )  # fmt: skip
        vals = {k: int(v) for k, v in re.findall(r"lavfi\.cropdetect\.([xywh])=(\d+)", out)}
        if len(vals) == 4:  # cropdetect with reset=0 accumulates: the last frame holds the final box
            found[(vals["x"], vals["y"], vals["w"], vals["h"])] += 1
    if found:
        return found.most_common(1)[0][0]
    p = media.probe(video)
    return (0, 0, p.width or 0, p.height or 0)


def scene_cuts(video: Path, start: float, end: float, thr: float = 0.4) -> list[float]:
    """Absolute times in [start, end] where the picture changes by more than `thr`."""
    out = media.run(
        ["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", str(video),
         "-vf", f"select='gt(scene,{thr})',metadata=print:file=-", "-an", "-f", "null", "-"]
    )  # fmt: skip
    return [round(start + float(t), 3) for t in re.findall(r"pts_time:([0-9.]+)", out)]


def contact_sheet(video: Path, times: list[float], labels: list[str], out: Path, cols: int = 6) -> Path:
    """One 270 px thumbnail per time in a grid, with its label under it."""
    cols = min(cols, len(times))
    rows = math.ceil(len(times) / cols)
    font = ImageFont.load_default()
    thumbs: list[Image.Image] = []
    with tempfile.TemporaryDirectory() as tmp:
        for i, t in enumerate(times):
            f = Path(tmp) / f"{i}.png"
            media.run(
                ["ffmpeg", "-v", "error", "-nostdin", "-y", "-ss", f"{t:.3f}", "-i", str(video),
                 "-frames:v", "1", "-vf", f"scale={THUMB_W}:-2", str(f)]
            )  # fmt: skip
            with Image.open(f) as im:
                thumbs.append(im.convert("RGB"))
    cell_h = max(im.height for im in thumbs) + LABEL_H
    sheet = Image.new("RGB", (THUMB_W * cols, cell_h * rows), "black")
    draw = ImageDraw.Draw(sheet)
    for i, (im, label) in enumerate(zip(thumbs, labels)):
        x, y = (i % cols) * THUMB_W, (i // cols) * cell_h
        sheet.paste(im, (x, y))
        draw.text((x + 4, y + im.height + 4), label, fill="white", font=font)
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, quality=85)
    return out


def _num(v: float) -> float | None:
    return None if math.isnan(v) else round(v, 3)


def analyze(dir: Path) -> Path:
    """Write work/analysis.json and work/contact.jpg for source.range; times are absolute source seconds."""
    p = load_project(dir, scope="source")
    video = p.source.file
    a, b = p.source.range
    work = p.root / "work"
    result = work / "analysis.json"
    key = cache_key(video, list(p.source.range), ANALYSIS_VERSION)
    if result.is_file() and is_fresh(work, "analyze", key):
        return result

    box = detect_movie_box(video, [a + (b - a) * f for f in (0.25, 0.5, 0.75)])
    cuts = scene_cuts(video, a, b)
    x = media.load_wav(video, sr=16000, start=a, end=b) if media.probe(video).has_audio else None
    segments = []
    for s in whisper.transcribe(x) if x is not None else []:
        clip = x[int(s.start * 16000) : int(s.end * 16000)]
        med, iqr = audio.pitch(clip, sr=16000)
        segments.append(
            {
                "start": round(a + s.start, 3),
                "end": round(a + s.end, 3),
                "text": s.text,
                "words": [
                    {"start": round(a + ws, 3), "end": round(a + we, 3), "text": wt.strip()} for ws, we, wt in s.words
                ],
                "median_st": _num(med),
                "iqr_st": _num(iqr),
                "rms": round(audio.active_rms(clip), 5),
            }
        )

    marks = {round(a + i * SHEET_STEP, 3): False for i in range(math.ceil((b - a) / SHEET_STEP))}
    marks.update({t: True for t in cuts})
    times = sorted(marks)
    contact_sheet(video, times, [f"{t:.1f}s" + (" cut" if marks[t] else "") for t in times], work / "contact.jpg")
    work.mkdir(parents=True, exist_ok=True)
    result.write_text(
        json.dumps(
            {"duration": media.probe(video).duration, "movie_box": list(box), "cuts": cuts, "segments": segments},
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    mark(work, "analyze", key)
    return result

