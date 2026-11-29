"""Audio primitives: frame energy, voiced span, trimming, active level and f0 in semitones."""

import numpy as np


def frame_rms(x: np.ndarray, fr: int = 441) -> np.ndarray:
    """RMS of each non-overlapping `fr`-sample frame (441 samples = 10 ms at 44.1 kHz)."""
    n = len(x) // fr
    return np.sqrt((x[: n * fr].reshape(n, fr) ** 2).mean(1))


def voiced_span(x: np.ndarray, thr: float = 0.2, sr: int = 44100) -> tuple[float, float] | None:
    """(start, end) in seconds of the part louder than `thr` * peak frame RMS; None when nothing passes."""
    rms = frame_rms(x, sr // 100)
    on = np.where(rms > thr * rms.max())[0] if len(rms) else []
    return (on[0] * 0.01, (on[-1] + 1) * 0.01) if len(on) else None


def trim(x: np.ndarray, thr: float = 0.02) -> np.ndarray:
    """Cut leading and trailing frames quieter than `thr` * peak, keeping a small margin."""
    rms = frame_rms(x)
    on = np.where(rms > thr * rms.max())[0] if len(rms) else []
    return x[max(on[0] - 2, 0) * 441 : min(on[-1] + 4, len(rms)) * 441] if len(on) else x


def active_rms(x: np.ndarray) -> float:
    """RMS over the frames louder than a quarter of the peak; 0.0 for silence."""
    rms = frame_rms(x)
    if not len(rms) or rms.max() < 1e-4:
        return 0.0
    act = rms[rms > 0.25 * rms.max()]
    return float(np.sqrt((act**2).mean()))


def pitch(x: np.ndarray, sr: int = 44100) -> tuple[float, float]:
    """Median and interquartile spread of f0 in semitones re 100 Hz; (nan, nan) for <= 5 voiced frames."""
    import librosa

    y = x if sr == 16000 else librosa.resample(x, orig_sr=sr, target_sr=16000)
    f0, voiced, _ = librosa.pyin(y, fmin=60, fmax=700, sr=16000, frame_length=1024, hop_length=160)
    st = 12 * np.log2(f0[voiced] / 100)
    if len(st) <= 5:
        return (float("nan"), float("nan"))
    return float(np.median(st)), float(np.percentile(st, 75) - np.percentile(st, 25))
