import numpy as np

from plot_twist_ads.audio import active_rms, frame_rms, pitch, trim, voiced_span

SR = 44100


def tone(hz: float, secs: float, amp: float = 0.5) -> np.ndarray:
    return (amp * np.sin(2 * np.pi * hz * np.arange(int(SR * secs)) / SR)).astype(np.float32)


def test_voiced_span_and_silence():
    x = np.r_[np.zeros(22050), tone(220, 1.0), np.zeros(22050)]
    a, b = voiced_span(x)
    assert abs(a - 0.5) < 0.02 and abs(b - 1.5) < 0.02
    assert voiced_span(np.zeros(44100)) is None


def test_voiced_span_other_sample_rate():
    x = np.r_[np.zeros(8000), 0.5 * np.sin(np.arange(16000) * 0.1), np.zeros(8000)]
    a, b = voiced_span(x, sr=16000)
    assert abs(a - 0.5) < 0.02 and abs(b - 1.5) < 0.02


def test_frame_rms_of_tone():
    rms = frame_rms(tone(220, 1.0, amp=1.0))
    assert len(rms) == 100 and np.allclose(rms, 1 / np.sqrt(2), atol=0.05)


def test_trim_and_active_rms():
    x = np.r_[np.zeros(22050), tone(220, 1.0), np.zeros(22050)]
    assert abs(len(trim(x)) / SR - 1.0) < 0.1
    assert abs(active_rms(x) - 0.5 / np.sqrt(2)) < 0.02
    assert active_rms(np.zeros(SR)) == 0.0


def test_pitch_of_220hz():
    med, iqr = pitch(tone(220, 1.0))
    assert abs(med - 13.65) < 0.3 and iqr < 0.5


def test_pitch_of_silence_is_nan():
    med, iqr = pitch(np.zeros(SR, dtype=np.float32))
    assert np.isnan(med) and np.isnan(iqr)
