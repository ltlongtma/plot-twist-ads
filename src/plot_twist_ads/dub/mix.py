"""Take placement and mixing: fit each chosen take into its cue window, duck the original voice, loudness-normalise."""

import json
import math
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .. import cache, media
from ..audio import active_rms, pitch, trim, voiced_span
from ..errors import DubError
from ..project import Project, load_project
from ..stems import Stems, separate
from .gen import generate
from .plan import DUB_LANGUAGES, SR, Choice, Ref, TakeStats, cue_start, pick, prompt_window

RAMP_S = 0.03  # duck ramps and the fade-out of a truncated take
TAIL_S = 0.04  # a take should end this long before its window does
RMS_FALLBACK = 0.08  # take level when the original is too quiet to measure
RMS_FLOOR = 0.01
ONSET_THR = 0.05
LIMITER = "alimiter=limit=0.9,loudnorm=I=-14:TP=-1:LRA=11"


@dataclass(frozen=True)
class Placed:
    """A take ready to mix. Times are seconds from the stem start (source.range[0]), not absolute."""

    index: int
    start: float
    end: float  # end of the cue window
    next_start: float | None  # start of the next cue's window; the take is cut here
    wav: np.ndarray  # trimmed and tempo-fitted, mono at SR
    gain_ref: float  # active RMS the take is levelled to
    at: tuple[float, float]  # cue window, ducked in the original vocals


def _atempo(x: np.ndarray, tempo: float) -> np.ndarray:
    with tempfile.TemporaryDirectory() as tmp:
        src, dst = Path(tmp) / "in.wav", Path(tmp) / "out.wav"
        media.write_wav(src, x, SR, subtype="FLOAT")
        media.run(
            ["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(src), "-af", f"atempo={tempo:.4f}", "-ar", str(SR), str(dst)]
        )  # fmt: skip
        return media.load_wav(dst, SR)


def place(
    project: Project, takes: dict[int, list[TakeStats]], stems: Stems
) -> tuple[list[Placed], dict[int, Choice]]:
    """Pick the best take for every cue in `takes` and fit it into its window.

    `Choice.start` is absolute source seconds like the rest of the project; `Placed` times are stem-relative.
    """
    origin = project.source.range[0]
    vocals = media.load_wav(stems.vocals, SR)
    placed: list[Placed] = []
    choices: dict[int, Choice] = {}
    for i in sorted(takes):
        a, b = project.cues[i].at
        window = vocals[max(round((a - origin) * SR), 0) : max(round((b - origin) * SR), 0)]
        span = voiced_span(window, thr=ONSET_THR)
        pa, pb = prompt_window(project.cues[i])
        prompt = vocals[max(round((pa - origin) * SR), 0) : max(round((pb - origin) * SR), 0)]
        median, iqr = pitch(trim(prompt)) if voiced_span(prompt, thr=ONSET_THR) else (math.nan, math.nan)
        start = cue_start((a, b), span[0] if span else None, a < project.twist)
        end = b - TAIL_S
        ref = Ref(median, iqr, span[1] - span[0] if span else end - start)
        choice = pick(takes[i], ref, start, end)
        x = trim(media.load_wav(choice.take.path, SR))
        if choice.tempo > 1:
            x = _atempo(x, choice.tempo)
        level = active_rms(window)
        next_cue = project.cues[i + 1].at[0] - origin if i + 1 < len(project.cues) else None
        placed.append(
            Placed(i, start - origin, b - origin, next_cue, x, level if level > RMS_FLOOR else RMS_FALLBACK, (a - origin, b - origin))
        )
        choices[i] = choice
    return placed, choices


def _fit(x: np.ndarray, n: int) -> np.ndarray:
    """Cut `x` to `n` samples with a RAMP_S fade-out when something was cut off."""
    if len(x) <= n:
        return x
    x = x[:n].copy()
    f = min(round(RAMP_S * SR), n)
    x[n - f :] *= np.linspace(1, 0, f, dtype=np.float32)
    return x


def _duck(total: int, placed: list[Placed]) -> np.ndarray:
    gain = np.ones(total, dtype=np.float32)
    ramp = round(RAMP_S * SR)
    for p in placed:
        s0, s1 = (min(max(round(t * SR), 0), total) for t in p.at)
        gain[s0:s1] = 0
        r0 = max(s0 - ramp, 0)
        gain[r0:s0] = np.minimum(gain[r0:s0], np.linspace(1, 0, s0 - r0, dtype=np.float32))
        gain[s1 : s1 + ramp] = np.minimum(gain[s1 : s1 + ramp], np.linspace(0, 1, len(gain[s1 : s1 + ramp]), dtype=np.float32))
    return gain


def render_mix(stems: Stems, placed: list[Placed], out: Path) -> Path:
    """Original vocals (ducked over each cue window) + rest + dubbed takes, limited and normalised to -14 LUFS."""
    vocals = media.load_wav(stems.vocals, SR)
    rest = media.load_wav(stems.rest, SR, channels=2)
    total = max(len(vocals), len(rest))
    vocals = np.pad(vocals, (0, total - len(vocals)))
    rest = np.pad(rest, ((0, total - len(rest)), (0, 0)))
    voice = vocals * _duck(total, placed)
    for p in placed:
        s = round(p.start * SR)
        stop = total if p.next_start is None else min(round(p.next_start * SR), total)
        if s >= stop:
            continue
        x = _fit(p.wav * (p.gain_ref / max(active_rms(p.wav), 1e-6)), stop - s)
        e = min(s + len(x), total)
        voice[s:e] += x[: e - s]
    with tempfile.TemporaryDirectory() as tmp:
        raw = media.write_wav(Path(tmp) / "raw.wav", rest + voice[:, None], SR, subtype="FLOAT")  # float: no clipping before the limiter
        out.parent.mkdir(parents=True, exist_ok=True)
        media.run(
            ["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(raw), "-af", LIMITER, "-ar", str(SR), "-ac", "2", str(out)]
        )  # fmt: skip
    return out


def _nan_to_none(v: float) -> float | None:
    return None if math.isnan(v) else v


def _choice_json(c: Choice) -> dict:
    t = c.take
    return {
        "take": {
            "path": str(t.path), "exaggeration": t.exaggeration, "seed": t.seed, "heard": t.heard, "match": t.match,
            "median_st": _nan_to_none(t.median_st), "iqr_st": _nan_to_none(t.iqr_st), "duration": t.duration,
        },
        "tempo": c.tempo, "start": c.start, "overflow_s": c.overflow_s, "misheard": c.misheard,
        "pitch_delta_st": _nan_to_none(c.pitch_delta_st),
    }  # fmt: skip


def _none_to_nan(v: float | None) -> float:
    return math.nan if v is None else v


def _choice_from_json(d: dict) -> Choice:
    t = d["take"]
    take = TakeStats(
        Path(t["path"]), t["exaggeration"], t["seed"], t["heard"], t["match"],
        _none_to_nan(t["median_st"]), _none_to_nan(t["iqr_st"]), t["duration"],
    )  # fmt: skip
    return Choice(take, d["tempo"], d["start"], d["overflow_s"], d["misheard"], _none_to_nan(d["pitch_delta_st"]))


def dub(dir: Path) -> tuple[Path, dict[int, Choice]]:
    """Validate, separate, generate, place and mix; write work/mix.wav and work/dub/choices.json (cached)."""
    project = load_project(dir)
    language = project.dub.language
    if language not in DUB_LANGUAGES:
        raise DubError(f"dub.language '{language}' not supported by Chatterbox")
    if all(isinstance(c.voice, str) for c in project.cues):
        raise DubError("no cue has a voice to dub; add a `voice:` with `speaker` and `say` to a cue")
    work = project.root / "work"
    a, b = project.source.range
    stems = separate(project.source.file, a, b, work)

    out, choices_file = work / "mix.wav", work / "dub" / "choices.json"
    key = cache.cache_key(stems.vocals, stems.rest, [a, b], project.model_dump(mode="json", include={"cues", "dub", "twist"}))
    if cache.is_fresh(work, "mix", key) and out.is_file() and choices_file.is_file():
        data = json.loads(choices_file.read_text(encoding="utf-8"))
        return out, {int(i): _choice_from_json(c) for i, c in data.items()}

    placed, choices = place(project, generate(project, stems, work), stems)
    render_mix(stems, placed, out)
    choices_file.parent.mkdir(parents=True, exist_ok=True)
    choices_file.write_text(json.dumps({str(i): _choice_json(c) for i, c in choices.items()}, indent=1), encoding="utf-8")
    cache.mark(work, "mix", key)
    return out, choices
