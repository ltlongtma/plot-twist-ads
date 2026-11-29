"""faster-whisper wrapper. The model loads lazily on first use and is cached per model name."""

from dataclasses import dataclass, field

import numpy as np

from .env import with_retries


@dataclass
class Segment:
    start: float
    end: float
    text: str
    words: list[tuple[float, float, str]] = field(default_factory=list)


_models: dict[str, object] = {}


def _model(name: str):
    if name not in _models:
        from faster_whisper import WhisperModel

        _models[name] = with_retries(lambda: WhisperModel(name, device="cpu", compute_type="int8"))
    return _models[name]


def transcribe(x: np.ndarray, lang: str | None = None, model: str = "small") -> list[Segment]:
    """Transcribe 16 kHz float32 audio; `lang=None` auto-detects. Times are seconds from the start of `x`."""
    segs, _ = _model(model).transcribe(x, language=lang, beam_size=5, word_timestamps=True)
    return [
        Segment(s.start, s.end, s.text.strip(), [(w.start, w.end, w.word) for w in s.words or []]) for s in segs
    ]


def heard(x: np.ndarray, lang: str | None) -> str:
    """The transcript of 16 kHz audio as one string."""
    return " ".join(s.text for s in transcribe(x, lang))
