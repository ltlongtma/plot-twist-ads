import json
import re
import subprocess
from math import isnan, nan
from pathlib import Path

import numpy as np
import pytest
from conftest import load_dub, stats, stems_from, voice_tone

from plot_twist_ads.audio import pitch, trim
from plot_twist_ads.dub import mix
from plot_twist_ads.dub.mix import Placed, dub, place, render_mix
from plot_twist_ads.dub.plan import SR
from plot_twist_ads.errors import DubError
from plot_twist_ads.media import load_wav, write_wav

BURST_HZ = 440
TAKE_HZ = 300


def tone(hz: float, seconds: float, amp: float = 0.3) -> np.ndarray:
    return amp * np.sin(2 * np.pi * hz * np.arange(int(seconds * SR)) / SR)


def rms(x: np.ndarray, a: float, b: float) -> float:
    seg = x[int(a * SR) : int(b * SR)]
    return float(np.sqrt((seg**2).mean()))


def band_energy(x: np.ndarray, hz: float, a: float, b: float) -> float:
    seg = x[int(a * SR) : int(b * SR)] * np.hanning(int(b * SR) - int(a * SR))
    spec = np.abs(np.fft.rfft(seg)) / len(seg)
    freqs = np.fft.rfftfreq(len(seg), 1 / SR)
    return float((spec[np.abs(freqs - hz) < 20] ** 2).sum())


def lufs(path: Path) -> float:
    err = subprocess.run(
        ["ffmpeg", "-nostdin", "-i", str(path), "-af", "ebur128=peak=true", "-f", "null", "-"],
        capture_output=True, text=True, check=True,
    ).stderr  # fmt: skip
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", err)[-1])


def placed(start=1.04, end=2.0, next_start=None, wav=None, gain_ref=0.1, at=None, index=1) -> Placed:
    wav = np.zeros(SR // 2, dtype=np.float32) if wav is None else wav
    return Placed(index, start, end, next_start, wav, gain_ref, at or (start - 0.04, end))


def take_file(tmp_path, name, seconds, median_st=nan):
    p = write_wav(tmp_path / "takes" / f"{name}.wav", tone(200, seconds).astype(np.float32), SR)
    return stats(path=p, duration=seconds, median_st=median_st, iqr_st=0.0 if not isnan(median_st) else nan, match=1.0)


@pytest.fixture
def stems_fixture(tmp_path):
    """5 s: loud 440 Hz vocal bursts at [1, 2] and [3, 4] over quiet noise."""
    n = 5 * SR
    vocals = np.zeros(n)
    for a in (1, 3):
        vocals[a * SR : (a + 1) * SR] = tone(BURST_HZ, 1.0, 0.3)
    rest = 0.01 * np.random.default_rng(0).standard_normal(n)
    return stems_from(tmp_path, vocals, rest)


@pytest.fixture
def long_takes(tmp_path):
    """Six 3 s takes for cue 1: far too long for its 1.5 s window even at 1.3x."""
    out = []
    for e, s in [(0.3, 1), (0.3, 2), (0.55, 1), (0.55, 2), (0.8, 1), (0.8, 2)]:
        p = write_wav(tmp_path / "takes" / f"e{e}_s{s}.wav", tone(200, 3.0, 0.3).astype(np.float32), SR)
        out.append(stats(path=p, exaggeration=e, seed=s, duration=3.0))
    return {1: out}


def test_ducks_inside_window_only(stems_fixture, tmp_path):
    x = load_wav(render_mix(stems_fixture, [placed()], tmp_path / "m.wav"))
    assert rms(x, 1.2, 1.8) < 0.2 * rms(x, 3.2, 3.8)


def test_duck_ramps_sit_outside_the_window(stems_fixture, tmp_path):
    x = load_wav(render_mix(stems_fixture, [placed(start=1.54, end=2.5, at=(1.5, 2.5))], tmp_path / "m.wav"))
    assert band_energy(x, BURST_HZ, 1.0, 1.45) > 0.5 * band_energy(x, BURST_HZ, 3.0, 3.45)  # untouched before the ramp
    assert band_energy(x, BURST_HZ, 1.55, 2.0) < 0.01 * band_energy(x, BURST_HZ, 3.0, 3.45)  # silent inside the window


def test_overflow_truncated_at_next_cue(stems_fixture, tmp_path):  # Review Focus 2
    p = placed(start=1.0, end=2.0, next_start=2.5, wav=tone(TAKE_HZ, 3.0).astype(np.float32), at=(0.96, 2.0))
    x = load_wav(render_mix(stems_fixture, [p], tmp_path / "m.wav"))
    assert band_energy(x, TAKE_HZ, 2.56, 3.5) < 0.01 * band_energy(x, TAKE_HZ, 1.2, 2.0)
    assert band_energy(x, TAKE_HZ, 2.2, 2.45) > 0.1 * band_energy(x, TAKE_HZ, 1.2, 1.45)  # plays up to the cut


def test_take_is_levelled_to_gain_ref(stems_fixture, tmp_path):
    quiet = placed(start=1.0, wav=tone(TAKE_HZ, 0.9, 0.05).astype(np.float32), gain_ref=0.1)
    loud = placed(start=1.0, wav=tone(TAKE_HZ, 0.9, 0.5).astype(np.float32), gain_ref=0.1)
    a = load_wav(render_mix(stems_fixture, [quiet], tmp_path / "a.wav"))
    b = load_wav(render_mix(stems_fixture, [loud], tmp_path / "b.wav"))
    assert band_energy(a, TAKE_HZ, 1.1, 1.8) == pytest.approx(band_energy(b, TAKE_HZ, 1.1, 1.8), rel=0.1)


def test_loudness(tmp_path):
    steady = stems_from(tmp_path, tone(BURST_HZ, 5.0, 0.1), 0.05 * np.random.default_rng(0).standard_normal(5 * SR))
    assert abs(lufs(render_mix(steady, [], tmp_path / "m.wav")) + 14) < 1.0


def test_output_is_44k_stereo_and_stem_length(stems_fixture, tmp_path):
    out = render_mix(stems_fixture, [placed()], tmp_path / "m.wav")
    import soundfile as sf

    info = sf.info(str(out))
    assert (info.samplerate, info.channels) == (SR, 2) and abs(info.duration - 5.0) < 0.05


def test_overlong_take_stops_at_stem_end(stems_fixture, tmp_path):
    out = render_mix(stems_fixture, [placed(start=4.5, end=5.0, wav=tone(TAKE_HZ, 3.0).astype(np.float32))], tmp_path / "m.wav")
    assert len(load_wav(out)) / SR < 5.05


def test_place_reports_overflow(dub_project, stems_fixture, long_takes):
    _, choices = place(dub_project, long_takes, stems_fixture)
    assert choices[1].overflow_s > 0 and choices[1].tempo == pytest.approx(1.3)


def test_place_fits_take_and_derives_window_timings(dub_project, tmp_path, long_takes):
    vocals = np.zeros(10 * SR)
    vocals[int(3.5 * SR) : int(5.0 * SR)] = voice_tone(1.5)
    stems = stems_from(tmp_path, vocals)
    ps, choices = place(dub_project, long_takes, stems)
    (p,) = ps
    assert p.index == 1 and p.at == (3.5, 5.0) and p.end == 5.0 and p.next_start is None
    assert p.start == pytest.approx(3.54) and choices[1].start == pytest.approx(3.54)  # on screen, onset at the window start
    assert len(p.wav) / SR == pytest.approx(3.0 / 1.3, abs=0.05)  # sped up by atempo
    assert 0.08 < p.gain_ref < 0.4  # the original's active level
    assert not isnan(choices[1].pitch_delta_st)


def test_place_uses_absolute_times_with_stem_relative_placement(tmp_path, long_takes):
    project = load_dub(tmp_path, {"source.range": [2, 10], "cues[0].at": [2.5, 3.0]})
    vocals = np.zeros(8 * SR)
    vocals[int(1.5 * SR) : int(3.0 * SR)] = voice_tone(1.5)  # stem t=1.5 is source second 3.5
    ps, choices = place(project, long_takes, stems_from(tmp_path, vocals))
    assert ps[0].at == (1.5, 3.0) and ps[0].start == pytest.approx(1.54)
    assert choices[1].start == pytest.approx(3.54)


def test_place_silent_window_falls_back(tmp_path, long_takes):
    project = load_dub(tmp_path, {"cues[0].voice": {"speaker": "a", "say": "Hello"}})
    stems = stems_from(tmp_path, np.zeros(10 * SR))
    ps, choices = place(project, {0: long_takes[1], 1: long_takes[1]}, stems)
    assert [p.index for p in ps] == [0, 1]
    assert ps[0].next_start == 3.5 and ps[1].next_start is None  # the next cue's window start
    assert ps[0].gain_ref == 0.08 and ps[0].start == pytest.approx(1.04)  # fallback level; starts just inside the window
    assert isnan(choices[0].pitch_delta_st)


def test_place_measures_pitch_on_the_prompt(tmp_path):
    project = load_dub(tmp_path, {"cues[1].voice": {"speaker": "a", "say": "Goodbye", "prompt": [6.0, 7.5]}})
    vocals = np.zeros(10 * SR)
    vocals[int(3.5 * SR) : int(5.0 * SR)] = voice_tone(1.5, hz=110.0)  # someone else in `at`
    vocals[int(6.0 * SR) : int(7.5 * SR)] = voice_tone(1.5, hz=220.0)  # the cloned speaker
    hi, lo = (pitch(trim(voice_tone(1.5, hz=hz).astype(np.float32)))[0] for hz in (220.0, 110.0))  # what place will measure
    takes = {1: [take_file(tmp_path, "hi", 1.2, median_st=hi), take_file(tmp_path, "lo", 1.2, median_st=lo)]}
    _, choices = place(project, takes, stems_from(tmp_path, vocals))
    assert choices[1].take.path.stem == "hi"
    assert abs(choices[1].pitch_delta_st) < 1.0


def test_place_silent_window_targets_the_available_length(tmp_path):
    project = load_dub(tmp_path)  # cue 1 at [3.5, 5.0], prompt defaults to `at`
    takes = {1: [take_file(tmp_path, "short", 0.4), take_file(tmp_path, "fits", 1.3)]}
    _, choices = place(project, takes, stems_from(tmp_path, np.zeros(10 * SR)))
    assert choices[1].take.path.stem == "fits"  # avail = 5.0 - 0.04 - 3.54 = 1.42 s


def test_place_after_twist_ignores_onset(tmp_path, long_takes):
    project = load_dub(tmp_path, {"twist": 3.0})  # cue 1 starts after the twist: over b-roll
    vocals = np.zeros(10 * SR)
    vocals[int(4.0 * SR) : int(5.0 * SR)] = voice_tone(1.0)  # actor speaks 0.5 s into the window
    ps, _ = place(project, long_takes, stems_from(tmp_path, vocals))
    assert ps[0].start == pytest.approx(3.54)


def _fake_pipeline(monkeypatch, tmp_path, project, long_takes):
    calls = {"separate": 0, "generate": 0}

    def separate(source, start, end, work):
        calls["separate"] += 1
        return stems_from(tmp_path, np.concatenate([np.zeros(int(3.5 * SR)), voice_tone(1.5), np.zeros(5 * SR)]))

    def generate(project, stems, work):
        calls["generate"] += 1
        return long_takes

    monkeypatch.setattr(mix, "load_project", lambda d: project)
    monkeypatch.setattr(mix, "separate", separate)
    monkeypatch.setattr(mix, "generate", generate)
    return calls


def test_dub_writes_mix_and_choices_and_caches(dub_project, long_takes, monkeypatch, tmp_path):
    long_takes[1][0] = stats(path=long_takes[1][0].path, duration=3.0, median_st=nan)
    calls = _fake_pipeline(monkeypatch, tmp_path, dub_project, long_takes)
    out, choices = dub(dub_project.root)
    work = dub_project.root / "work"
    assert out == work / "mix.wav" and out.is_file()
    data = json.loads((work / "dub" / "choices.json").read_text())
    assert list(data) == ["1"] and data["1"]["take"]["path"].endswith(".wav") and data["1"]["overflow_s"] > 0
    assert set(data["1"]) >= {"tempo", "start", "overflow_s", "misheard", "pitch_delta_st", "take"}
    assert dub_project.cues[1].voice.say == "Goodbye"

    again_out, again = dub(dub_project.root)
    assert calls == {"separate": 2, "generate": 1}  # separate is itself cached; generate/place/mix are skipped
    assert again_out == out and {i: mix._choice_json(c) for i, c in again.items()} == {i: mix._choice_json(c) for i, c in choices.items()}


def test_dub_reruns_when_cues_change(dub_project, long_takes, monkeypatch, tmp_path):
    calls = _fake_pipeline(monkeypatch, tmp_path, dub_project, long_takes)
    dub(dub_project.root)
    dub_project.cues[1].voice.say = "Farewell"
    dub(dub_project.root)
    assert calls["generate"] == 2


def test_dub_rejects_unsupported_language(monkeypatch, tmp_path, long_takes):
    project = load_dub(tmp_path, {"dub.language": "vi"})
    calls = _fake_pipeline(monkeypatch, tmp_path, project, long_takes)
    with pytest.raises(DubError, match="language 'vi' not supported"):
        dub(tmp_path)
    assert calls["separate"] == 0


def test_dub_rejects_project_without_voiced_cues(monkeypatch, tmp_path, long_takes):
    project = load_dub(tmp_path, {"cues[1].voice": "keep"})
    calls = _fake_pipeline(monkeypatch, tmp_path, project, long_takes)
    with pytest.raises(DubError, match="no cue has a voice to dub"):
        dub(tmp_path)
    assert calls["separate"] == 0
