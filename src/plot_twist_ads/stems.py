from dataclasses import dataclass
from pathlib import Path

from . import cache, media
from .env import MODELS_DIR, STEMS_INSTALL, with_retries
from .errors import DubError, ToolError

MODEL = "vocals_mel_band_roformer.ckpt"


@dataclass(frozen=True)
class Stems:
    vocals: Path
    rest: Path


def pick_outputs(files: list[str], out_dir: Path) -> Stems:
    """Rename audio-separator's `(vocals)` and `(other)`/`(instrumental)` outputs to vocals.wav / rest.wav."""
    names = [Path(f).name for f in files]
    vocals = next((n for n in names if "(vocals)" in n.lower()), None)
    rest = next((n for n in names if "(other)" in n.lower() or "(instrumental)" in n.lower()), None)
    if vocals is None or rest is None:
        raise ToolError(f"vocal separation produced no vocals/rest stems (got: {', '.join(names) or 'nothing'})")
    out = Stems(out_dir / "vocals.wav", out_dir / "rest.wav")
    (out_dir / vocals).replace(out.vocals)
    (out_dir / rest).replace(out.rest)
    return out


def separate(source: Path, start: float, end: float, work: Path) -> Stems:
    """Split source[start:end] into vocals/rest stems under work/stems; t=0 of each stem is source `start`."""
    try:
        from audio_separator.separator import Separator
    except ImportError as e:
        raise DubError(f"vocal separation needs the stems extra: {STEMS_INSTALL}") from e

    out_dir = work / "stems"
    key = cache.cache_key(source, start, end, "roformer")
    stems = Stems(out_dir / "vocals.wav", out_dir / "rest.wav")
    if cache.is_fresh(work, "stems", key) and stems.vocals.is_file() and stems.rest.is_file():
        return stems

    out_dir.mkdir(parents=True, exist_ok=True)
    src = out_dir / "src.wav"
    media.run(
        ["ffmpeg", "-v", "error", "-nostdin", "-y", "-ss", f"{start:.6f}", "-t", f"{end - start:.6f}",
         "-i", str(source), "-vn", "-ac", "2", "-ar", "44100", str(src)]
    )  # fmt: skip
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    sep = Separator(model_file_dir=str(MODELS_DIR), output_dir=str(out_dir))
    with_retries(lambda: sep.load_model(MODEL), attempts=3, base_delay=2.0)
    stems = pick_outputs(sep.separate(str(src)), out_dir)
    cache.mark(work, "stems", key)
    return stems
