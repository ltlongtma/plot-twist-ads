import sys

import pytest

from plot_twist_ads.errors import DubError, ToolError
from plot_twist_ads.media import probe
from plot_twist_ads.stems import pick_outputs, separate


def test_pick_outputs(tmp_path):
    names = ["src_(vocals)_vocals_mel_band_roformer.wav", "src_(other)_vocals_mel_band_roformer.wav"]
    for n in names:
        (tmp_path / n).touch()
    s = pick_outputs(names, tmp_path)
    assert s.vocals.name == "vocals.wav" and s.rest.exists()


def test_pick_outputs_accepts_instrumental_and_capitalised(tmp_path):
    names = ["src_(Vocals)_m.wav", "src_(Instrumental)_m.wav"]
    for n in names:
        (tmp_path / n).touch()
    s = pick_outputs(names, tmp_path)
    assert s.vocals.exists() and s.rest.exists()


def test_pick_outputs_missing_stem(tmp_path):
    (tmp_path / "src_(vocals)_m.wav").touch()
    with pytest.raises(ToolError, match="vocals/rest"):
        pick_outputs(["src_(vocals)_m.wav"], tmp_path)


def test_missing_extra(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "audio_separator", None)
    with pytest.raises(DubError, match=r"plot-twist-ads\[stems\]") as e:
        separate(tmp_path / "a.mp4", 0, 1, tmp_path)
    assert "uv tool install" in str(e.value) and "pip install" in str(e.value)


@pytest.mark.slow
def test_separate_real(speech_clip, tmp_path):
    s = separate(speech_clip, 0, 5, tmp_path)
    assert probe(s.vocals).duration > 4.9
