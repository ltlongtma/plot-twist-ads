import numpy as np
import pytest

from plot_twist_ads.cache import cache_key, is_fresh, mark
from plot_twist_ads import env
from plot_twist_ads.env import tts_python, with_retries
from plot_twist_ads.errors import DubError, ProjectError, PtaError, ToolError
from plot_twist_ads.media import load_wav, probe, run, write_wav


def test_cache_key_changes_with_file_content(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("x")
    k1 = cache_key("s", f)
    f.write_text("y")
    assert cache_key("s", f) != k1
    assert cache_key({"b": 1, "a": 2}) == cache_key({"a": 2, "b": 1})


def test_cache_key_path_hashes_content_not_name(tmp_path):
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    a.write_text("same")
    b.write_text("same")
    assert cache_key(a) == cache_key(b)


def test_fresh_after_mark(tmp_path):
    assert not is_fresh(tmp_path, "render", "k")
    mark(tmp_path, "render", "k")
    assert is_fresh(tmp_path, "render", "k") and not is_fresh(tmp_path, "render", "k2")


def test_mark_creates_work_dir(tmp_path):
    work = tmp_path / "work"
    mark(work, "dub", "k")
    assert (work / "dub.key").read_text() == "k"


def test_with_retries_backoff():
    calls, sleeps = [], []

    def boom():
        calls.append(1)
        raise OSError("net")

    with pytest.raises(OSError):
        with_retries(boom, sleep=sleeps.append)
    assert len(calls) == 3 and sleeps == [2.0, 4.0]


def test_with_retries_returns_after_transient_failure():
    calls, sleeps = [], []

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise OSError("net")
        return "ok"

    assert with_retries(flaky, sleep=sleeps.append) == "ok"
    assert sleeps == [2.0, 4.0]


def test_tts_python_env_override(monkeypatch, tmp_path):
    py = tmp_path / "python"
    py.touch()
    monkeypatch.setenv("PTA_TTS_PYTHON", str(py))
    assert tts_python() == py
    monkeypatch.setenv("PTA_TTS_PYTHON", str(tmp_path / "nope"))
    with pytest.raises(DubError, match="doctor --install-tts"):
        tts_python()


def test_load_wav_roundtrip_and_probe(tmp_path):
    x = np.sin(2 * np.pi * 440 * np.arange(44100) / 44100).astype(np.float32) * 0.5
    p = write_wav(tmp_path / "t.wav", x)
    y = load_wav(p, start=0.25, end=0.75)
    assert y.dtype == np.float32 and y.ndim == 1 and y.flags.writeable
    assert abs(len(y) - 22050) <= 1 and abs(probe(p).duration - 1.0) < 0.01
    info = probe(p)
    assert info.has_audio and info.width is None and info.height is None


def test_float_wav_keeps_samples_above_full_scale_and_stereo_loads(tmp_path):
    x = np.full((100, 2), 1.5, dtype=np.float32)
    y = load_wav(write_wav(tmp_path / "f.wav", x, subtype="FLOAT"), channels=2)
    assert y.shape == (100, 2) and abs(float(y.max()) - 1.5) < 1e-3
    assert load_wav(write_wav(tmp_path / "m.wav", x[:, 0]), channels=2).shape == (100, 2)  # mono is duplicated


def test_run_raises_tool_error_with_stderr_tail():
    with pytest.raises(ToolError, match="boom"):
        run(["sh", "-c", "echo boom >&2; exit 3"])


def test_run_returns_stdout():
    assert run(["echo", "hi"]).strip() == "hi"


def test_project_error_joins_messages():
    e = ProjectError(["a is bad", "b is bad"])
    assert str(e) == "a is bad\nb is bad" and e.errors == ["a is bad", "b is bad"]
    assert isinstance(e, PtaError)


def test_install_tts_skips_venv_creation_when_python_exists(monkeypatch, tmp_path):
    py = tmp_path / "bin" / "python"
    py.parent.mkdir()
    py.touch()
    calls = []
    monkeypatch.setattr(env.media, "run", lambda cmd: calls.append(cmd) or "")
    assert env.install_tts(tmp_path) == py
    assert len(calls) == 1 and calls[0][:3] == ["uv", "pip", "install"]


def test_install_tts_creates_venv_when_missing(monkeypatch, tmp_path):
    dest = tmp_path / "venv"
    calls = []
    monkeypatch.setattr(env.media, "run", lambda cmd: calls.append(cmd) or "")
    env.install_tts(dest)
    assert calls[0] == ["uv", "venv", "--python", "3.11", str(dest)]
    assert calls[1][:3] == ["uv", "pip", "install"]
