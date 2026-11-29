"""Build report (out/report.json) and the QA contact sheet."""

import math
from pathlib import Path

from .analyze import contact_sheet
from .dub.plan import Choice
from .media import probe
from .project import Project
from .render.composite import resolve_movie_box
from .render.layout import geometry

PITCH_WARN_ST = 3.0


def _num(v: float) -> float | None:
    return None if math.isnan(v) else round(v, 3)


def _warnings(choices: dict[int, Choice]) -> list[str]:
    out: list[str] = []
    for i, c in sorted(choices.items()):
        if c.overflow_s > 0:
            out.append(f"cues[{i}] overflows by {c.overflow_s:.2f}s")
        if c.misheard:
            out.append(f"cues[{i}] misheard: '{c.take.heard}'")
        if abs(c.pitch_delta_st) > PITCH_WARN_ST:  # NaN compares false: never warns
            out.append(f"cues[{i}] pitch off by {c.pitch_delta_st:.1f} st")
    return out


def build_report(project: Project, video: Path, dub_status: dict, choices: dict[int, Choice]) -> dict:
    """JSON-safe summary of a build: output facts, layout, dub status, one entry per dubbed cue, warnings."""
    p = probe(video)
    cues = [
        {
            "index": i,
            "at": list(project.cues[i].at),
            "start": _num(c.start),
            "tempo": _num(c.tempo),
            "overflow_s": _num(c.overflow_s),
            "match": _num(c.take.match),
            "misheard": c.misheard,
            "heard": c.take.heard,
            "pitch_delta_st": _num(c.pitch_delta_st),
            "take": str(c.take.path),
        }
        for i, c in sorted(choices.items())
    ]
    return {
        "video": str(video),
        "duration": round(p.duration, 3),
        "resolution": [p.width, p.height],
        "layout": {"subs_y": geometry(resolve_movie_box(project)).subs_y},
        "dub": dub_status,
        "cues": cues,
        "warnings": _warnings(choices),
    }


def qa_sheet(project: Project, video: Path, out: Path) -> Path:
    """Contact sheet of the output at each cue midpoint (`c<i>`) and each scene midpoint (`s<i>`)."""
    origin = project.source.range[0]
    times = [(c.at[0] + c.at[1]) / 2 - origin for c in project.cues]
    labels = [f"c{i}" for i in range(len(project.cues))]
    start = project.twist
    for i, scene in enumerate(project.scenes):
        times.append((start + scene.until) / 2 - origin)
        labels.append(f"s{i}")
        start = scene.until
    return contact_sheet(video, times, labels, out)
