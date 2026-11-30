"""Dub planning and take scoring (pure: no I/O)."""

import difflib
import hashlib
import math
from dataclasses import dataclass
from pathlib import Path

from plot_twist_ads.project import Cue

SR = 44100
GRID = [(e, s) for e in (0.3, 0.55, 0.8) for s in (1, 2)]
CFG_WEIGHT = 0.5
MIN_MATCH = 0.9
MAX_TEMPO = 1.3
DUB_LANGUAGES = frozenset("ar da de el en es fi fr he hi it ja ko ms nl no pl pt ru sv sw tr zh".split())


def norm_text(s: str) -> str:
    """Lowercase; keep [a-z0-9] and non-ASCII letters, drop everything else."""
    return "".join(c for c in s.lower() if c.isascii() and c.isalnum() or not c.isascii() and c.isalpha())


def match_ratio(heard: str, target: str) -> float:
    return difflib.SequenceMatcher(None, norm_text(heard), norm_text(target)).ratio()


def prompt_window(cue: Cue) -> tuple[float, float]:
    """Source window the voice is cloned from: the cue's `voice.prompt`, else its own `at`."""
    return tuple(cue.voice.prompt or cue.at)


def take_key(speaker: str, say: str, window: tuple[float, float], language: str, prompt_id: str) -> str:
    """Names a take by everything that shapes it; `prompt_id` is the hash of the prompt audio the voice is cloned from."""
    raw = f"{speaker}|{say}|{window[0]:.3f}-{window[1]:.3f}|{language}|{prompt_id}|cfg{CFG_WEIGHT}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]


def take_name(key: str, exaggeration: float, seed: int) -> str:
    return f"{key}_e{exaggeration}_s{seed}.wav"


def cue_start(at: tuple[float, float], onset: float | None, on_screen: bool) -> float:
    """Where the dubbed line starts: on the actor's onset if visible, else just inside the window."""
    if on_screen and onset is not None:
        return at[0] + max(onset - 0.02, 0.04)
    return at[0] + 0.04


def tempo_needed(duration: float, avail: float) -> float:
    if avail <= 0:
        return MAX_TEMPO
    return min(max(duration / avail, 1.0), MAX_TEMPO)


@dataclass(frozen=True)
class Ref:
    median_st: float
    iqr_st: float
    voiced_len: float


@dataclass(frozen=True)
class TakeStats:
    path: Path
    exaggeration: float
    seed: int
    heard: str
    match: float
    median_st: float
    iqr_st: float
    duration: float


@dataclass(frozen=True)
class Choice:
    take: TakeStats
    tempo: float
    start: float
    overflow_s: float
    misheard: bool
    pitch_delta_st: float


def score(t: TakeStats, ref: Ref, avail: float) -> float:
    """Lower is better: pitch distance + tempo penalty + length mismatch + overflow penalty."""
    tempo = tempo_needed(t.duration, avail)
    length = t.duration / tempo
    if math.isnan(ref.median_st) or math.isnan(t.median_st):
        pitch = 0.0
    else:
        pitch = abs(t.median_st - ref.median_st) / 3 + abs(t.iqr_st - ref.iqr_st) / 3
    return (
        pitch
        + 6 * (tempo - 1)
        + abs(length - ref.voiced_len) / max(ref.voiced_len, 0.5)
        + (20 if length > avail + 1e-3 else 0)
    )


def pick(takes: list[TakeStats], ref: Ref, start: float, end: float) -> Choice:
    avail = end - start
    good = [t for t in takes if t.match >= MIN_MATCH]
    best = min(good or takes, key=lambda t: score(t, ref, avail))
    tempo = tempo_needed(best.duration, avail)
    return Choice(
        take=best,
        tempo=tempo,
        start=start,
        overflow_s=max(0.0, best.duration / tempo - avail),
        misheard=not good,
        pitch_delta_st=best.median_st - ref.median_st,
    )
