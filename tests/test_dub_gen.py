import sys
from pathlib import Path

import numpy as np
import pytest
from conftest import FIXTURES, make

from plot_twist_ads import whisper
from plot_twist_ads.dub import gen
from plot_twist_ads.dub.gen import generate, make_prompts, run_worker
from plot_twist_ads.dub.plan import SR
from plot_twist_ads.env import tts_python
from plot_twist_ads.errors import DubError
from plot_twist_ads.media import load_wav, write_wav
from plot_twist_ads.project import load_project
from plot_twist_ads.stems import Stems
from plot_twist_ads.templates import TemplateSpec

PROMPT = r"cues\[1\]\.voice\.prompt \[3\.5, 5\.0\] has no voiced audio; point prompt at a window where speaker 'a' talks"


def _load(root: Path, changes: dict | None = None):
    registry = {
        "title": TemplateSpec("title", root, {"title": "str", "subtitle": "str"}, {"title"}),
        "end-card": TemplateSpec("end-card", root, {"name": "str"}, {"name"}),
    }
    return load_project(make(root, changes), registry, check_source=False)


@pytest.fixture
def dub_project(tmp_path):
    return _load(tmp_path)


def _stems(tmp_path: Path, vocals: np.ndarray) -> Stems:
    write_wav(tmp_path / "stems" / "vocals.wav", vocals.astype(np.float32), SR)
    write_wav(tmp_path / "stems" / "rest.wav", np.zeros_like(vocals, dtype=np.float32), SR)
    return Stems(tmp_path / "stems" / "vocals.wav", tmp_path / "stems" / "rest.wav")


def _voice(seconds: float) -> np.ndarray:
    t = np.arange(int(seconds * SR)) / SR
    return 0.4 * np.sin(2 * np.pi * (180 + 20 * np.sin(2 * np.pi * 3 * t)) * t)


@pytest.fixture
def voiced_stems(tmp_path):
    x = np.zeros(10 * SR)
    x[int(3.5 * SR) : int(5.0 * SR)] = _voice(1.5)  # cues[1] speaks at [3.5, 5.0]
    return _stems(tmp_path, x)


@pytest.fixture
def silent_stems(tmp_path):
    return _stems(tmp_path, np.zeros(10 * SR))


@pytest.fixture
def noise_floor_stems(tmp_path):
    return _stems(tmp_path, 0.003 * np.random.default_rng(0).standard_normal(10 * SR))


@pytest.fixture
def broll_stems(tmp_path):
    """Loud, voiced-span-long, but pitchless: noise instead of a voice."""
    return _stems(tmp_path, 0.2 * np.random.default_rng(0).standard_normal(10 * SR))


@pytest.fixture
def fake(monkeypatch, tmp_path):
    monkeypatch.setenv("CALLS_FILE", str(tmp_path / "calls.txt"))
    monkeypatch.setattr(whisper, "heard", lambda x, lang: "Goodbye")
    monkeypatch.setattr(gen.env, "device", lambda: "cpu")
    return FIXTURES / "fake_worker.py"


def calls(tmp_path) -> list[int]:
    f = tmp_path / "calls.txt"
    return [int(n) for n in f.read_text().split()] if f.exists() else []


@pytest.mark.parametrize("stems_fixture", ["silent_stems", "noise_floor_stems", "broll_stems"])
def test_unvoiced_prompt_rejected(request, dub_project, stems_fixture):  # Review Focus 4
    stems = request.getfixturevalue(stems_fixture)
    with pytest.raises(DubError, match=PROMPT):
        make_prompts(dub_project, stems, dub_project.root / "work")


def test_unvoiced_prompt_stops_before_worker(dub_project, silent_stems, fake, tmp_path):
    with pytest.raises(DubError, match="has no voiced audio"):
        generate(dub_project, silent_stems, dub_project.root / "work", python=Path(sys.executable), script=fake)
    assert calls(tmp_path) == []


def test_prompts_are_trimmed_peak_normalised_and_shared(voiced_stems, tmp_path):
    (tmp_path / "shared").mkdir()
    project = _load(tmp_path / "shared")
    project.cues.append(project.cues[1].model_copy())  # a second cue cloning the same window
    prompts = make_prompts(project, voiced_stems, tmp_path / "work")
    assert list(prompts) == [(3.5, 5.0)]
    assert prompts[(3.5, 5.0)].name == "3.50-5.00.wav"
    x = load_wav(prompts[(3.5, 5.0)])
    assert abs(np.abs(x).max() - 0.7) < 0.01 and 1.4 < len(x) / SR <= 1.5


def test_prompt_slices_stems_relative_to_range_start(tmp_path):
    project = _load(tmp_path, {"source.range": [2, 10], "cues[0].at": [2.5, 3.0]})
    x = np.zeros(8 * SR)
    x[int(1.5 * SR) : int(3.0 * SR)] = _voice(1.5)  # stem t=1.5 is source second 3.5
    prompts = make_prompts(project, _stems(tmp_path, x), tmp_path / "work")
    assert len(load_wav(prompts[(3.5, 5.0)])) / SR > 1.4


def test_generate_only_missing(dub_project, voiced_stems, fake, tmp_path):
    work = dub_project.root / "work"
    g = generate(dub_project, voiced_stems, work, python=Path(sys.executable), script=fake)
    assert all(len(v) == 6 for v in g.values()) and calls(tmp_path) == [6 * len(g)]
    assert list(g) == [1]
    t = g[1][0]
    assert t.heard == "Goodbye" and t.match == 1.0 and 0.9 < t.duration < 1.05 and t.path.parent == work / "dub" / "takes"
    assert abs(t.median_st - 12) < 0.5  # 200 Hz is 12 semitones above 100 Hz
    again = generate(dub_project, voiced_stems, work, python=Path(sys.executable), script=fake)
    assert len(calls(tmp_path)) == 1
    assert again == g


def test_generate_regenerates_deleted_take(dub_project, voiced_stems, fake, tmp_path):
    work = dub_project.root / "work"
    g = generate(dub_project, voiced_stems, work, python=Path(sys.executable), script=fake)
    g[1][2].path.unlink()
    generate(dub_project, voiced_stems, work, python=Path(sys.executable), script=fake)
    assert calls(tmp_path) == [6, 1]


def test_worker_failure_surfaces_stderr(dub_project, voiced_stems, tmp_path):
    bad = tmp_path / "bad.py"
    bad.write_text("import sys; sys.stderr.write('CUDA boom'); sys.exit(3)")
    with pytest.raises(DubError, match="CUDA boom"):
        generate(dub_project, voiced_stems, tmp_path, python=Path(sys.executable), script=bad)


def test_worker_failure_keeps_last_20_stderr_lines(tmp_path):
    bad = tmp_path / "bad.py"
    bad.write_text("import sys\nfor i in range(30): print(f'line{i}', file=sys.stderr)\nsys.exit(1)")
    with pytest.raises(DubError) as e:
        run_worker([{"out": str(tmp_path / "t.wav")}], "en", Path(sys.executable), bad)
    assert "line29" in str(e.value) and "line10" in str(e.value) and "line9\n" not in str(e.value)


def test_worker_module_parses_without_torch():
    import ast

    tree = ast.parse(gen.WORKER.read_text())
    top = {a.name.split(".")[0] for n in tree.body if isinstance(n, ast.Import) for a in n.names}
    top |= {n.module.split(".")[0] for n in tree.body if isinstance(n, ast.ImportFrom)}
    assert top <= {"json", "sys", "time", "pathlib"}


@pytest.mark.slow
def test_real_worker_one_take(voiced_stems, dub_project, tmp_path):
    prompt = make_prompts(dub_project, voiced_stems, tmp_path)[(3.5, 5.0)]
    job = {"text": "Goodbye", "prompt": str(prompt), "exaggeration": 0.5, "seed": 1, "cfg_weight": 0.5, "out": str(tmp_path / "t.wav")}
    run_worker([job], "en", tts_python())
    assert (tmp_path / "t.wav").exists()
