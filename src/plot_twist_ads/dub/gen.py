"""Prompt preparation and take generation: Chatterbox runs as a subprocess in the isolated TTS venv."""

import json
import math
import subprocess
import sys
import tempfile
import threading
from collections import deque
from pathlib import Path

import numpy as np

from .. import env, media, whisper
from ..audio import pitch, trim, voiced_span
from ..cache import cache_key
from ..errors import DubError
from ..project import Cue, Project, Voice
from ..stems import Stems
from . import plan

WORKER = Path(__file__).with_name("worker.py")
PROMPT_PEAK = 0.7
MIN_VOICED_S = 0.3  # shortest voiced stretch a prompt may have
MIN_PEAK = 0.01  # quieter windows are noise floor, not speech


def _voiced_cues(project: Project) -> list[tuple[int, Voice]]:
    return [(i, c.voice) for i, c in enumerate(project.cues) if not isinstance(c.voice, str)]


def _unvoiced(window: np.ndarray) -> bool:
    span = voiced_span(window, thr=0.05)
    if span is None or span[1] - span[0] < MIN_VOICED_S or float(np.abs(window).max()) < MIN_PEAK:
        return True
    return math.isnan(pitch(window)[0])


def make_prompts(project: Project, stems: Stems, work: Path) -> dict[tuple[float, float], Path]:
    """Write one prompt wav per unique prompt window; reject windows that are not someone talking."""
    vocals = media.load_wav(stems.vocals, plan.SR)
    origin = project.source.range[0]  # stems start at source.range[0]
    out_dir = work / "dub" / "prompts"
    out_dir.mkdir(parents=True, exist_ok=True)
    prompts: dict[tuple[float, float], Path] = {}
    for i, voice in _voiced_cues(project):
        window = plan.prompt_window(project.cues[i])
        if window in prompts:
            continue
        a, b = (round((t - origin) * plan.SR) for t in window)
        x = vocals[max(a, 0) : max(b, 0)]
        if _unvoiced(x):
            raise DubError(
                f"cues[{i}].voice.prompt {list(window)} has no voiced audio; "
                f"point prompt at a window where speaker '{voice.speaker}' talks"
            )
        x = trim(x)
        path = out_dir / f"{window[0]:.2f}-{window[1]:.2f}.wav"
        media.write_wav(path, x * (PROMPT_PEAK / max(float(np.abs(x).max()), 1e-6)), plan.SR)
        prompts[window] = path
    return prompts


def run_worker(jobs: list[dict], language: str, python: Path, script: Path = WORKER) -> None:
    """Run the TTS worker over `jobs`, echoing its progress lines; failure raises DubError with its stderr tail."""
    spec = {"language": language, "device": env.device(), "jobs": jobs}
    with tempfile.TemporaryDirectory() as tmp:
        jobs_file = Path(tmp) / "jobs.json"
        jobs_file.write_text(json.dumps(spec), encoding="utf-8")
        proc = subprocess.Popen(
            [str(python), str(script), str(jobs_file)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            text=True,
        )
        tail: deque[str] = deque(maxlen=20)

        def drain() -> None:
            for line in proc.stderr:
                tail.append(line.rstrip("\n"))

        reader = threading.Thread(target=drain, daemon=True)
        reader.start()
        for line in proc.stdout:
            print(line, end="", file=sys.stderr, flush=True)
        code = proc.wait()
        reader.join()
    if code != 0:
        raise DubError(f"TTS worker failed (exit {code}):\n" + "\n".join(tail))


def _load_cache(path: Path) -> dict[str, dict]:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _nan(v: float | None) -> float:
    return float("nan") if v is None else v


def _match(heard: str, cue: Cue, language: str) -> float:
    """How well `heard` matches `voice.say` or, when the cue has one, the subtitle in the dub language (the better of the two)."""
    targets = [cue.voice.say, *([cue.text[language]] if language in cue.text else [])]
    return max(plan.match_ratio(heard, t) for t in targets)


def _analyze(path: Path, cue: Cue, language: str, exaggeration: float, seed: int) -> plan.TakeStats:
    x = trim(media.load_wav(path, plan.SR))
    heard = whisper.heard(media.load_wav(path, 16000), language)
    median, iqr = pitch(x)
    return plan.TakeStats(path, exaggeration, seed, heard, _match(heard, cue, language), median, iqr, len(x) / plan.SR)


def generate(
    project: Project, stems: Stems, work: Path, python: Path | None = None, script: Path = WORKER
) -> dict[int, list[plan.TakeStats]]:
    """Ensure every voiced cue has a take per GRID point, and return their scored stats by cue index."""
    language = project.dub.language
    prompts = make_prompts(project, stems, work)  # validates every window before any generation
    takes_dir = work / "dub" / "takes"
    wanted: dict[int, list[tuple[Path, float, int]]] = {}
    jobs: dict[Path, dict] = {}
    for i, voice in _voiced_cues(project):
        window = plan.prompt_window(project.cues[i])
        key = plan.take_key(voice.speaker, voice.say, window, language, cache_key(prompts[window]))
        wanted[i] = []
        for exaggeration, seed in plan.GRID:
            path = takes_dir / plan.take_name(key, exaggeration, seed)
            wanted[i].append((path, exaggeration, seed))
            if not path.exists():
                jobs[path] = {
                    "text": voice.say,
                    "prompt": str(prompts[window]),
                    "exaggeration": exaggeration,
                    "seed": seed,
                    "cfg_weight": plan.CFG_WEIGHT,
                    "out": str(path),
                }

    cache_file = work / "dub" / "takes.json"
    cache = _load_cache(cache_file)
    if jobs:
        for path in jobs:
            cache.pop(path.name, None)  # regenerated: old stats are stale
        run_worker(list(jobs.values()), language, python or env.tts_python(), script)

    result: dict[int, list[plan.TakeStats]] = {}
    for i, takes in wanted.items():
        cue = project.cues[i]
        result[i] = []
        for path, exaggeration, seed in takes:
            if path.name not in cache:
                s = _analyze(path, cue, language, exaggeration, seed)
                cache[path.name] = {  # no match: it depends on the cue text, which the take key does not cover
                    "heard": s.heard,
                    "median_st": None if math.isnan(s.median_st) else s.median_st,
                    "iqr_st": None if math.isnan(s.iqr_st) else s.iqr_st,
                    "duration": s.duration,
                }
            c = cache[path.name]
            result[i].append(
                plan.TakeStats(
                    path, exaggeration, seed, c["heard"], _match(c["heard"], cue, language),
                    _nan(c["median_st"]), _nan(c["iqr_st"]), c["duration"],
                )  # fmt: skip
            )
    cache_file.write_text(json.dumps(cache, indent=1), encoding="utf-8")
    return result
