import sys
from pathlib import Path

import numpy as np
import pytest
from conftest import FIXTURES, load_dub, stems_from, voice_tone

from plot_twist_ads import whisper
from plot_twist_ads.dub import gen, plan
from plot_twist_ads.dub.gen import generate, make_prompts, run_worker
from plot_twist_ads.dub.plan import SR
from plot_twist_ads.env import tts_python
from plot_twist_ads.errors import DubError
from plot_twist_ads.media import load_wav

PROMPT = r"cues\[1\]\.voice\.prompt \[3\.5, 5\.0\] has no voiced audio; point prompt at a window where speaker 'a' talks"


@pytest.fixture
def voiced_stems(tmp_path):
    x = np.zeros(10 * SR)
    x[int(3.5 * SR) : int(5.0 * SR)] = voice_tone(1.5)  # cues[1] speaks at [3.5, 5.0]
    return stems_from(tmp_path, x)


def test_new_source_audio_regenerates_takes(dub_project, voiced_stems, fake, tmp_path):
    work = tmp_path / "work"
    g1 = generate(dub_project, voiced_stems, work, python=Path(sys.executable), script=fake)
    x = np.zeros(10 * SR)
    x[int(3.5 * SR) : int(5.0 * SR)] = voice_tone(1.5, hz=260.0)
    other = stems_from(tmp_path / "other", x)
    g2 = generate(dub_project, other, work, python=Path(sys.executable), script=fake)
    for i in g1:
        assert {t.path.name for t in g1[i]}.isdisjoint({t.path.name for t in g2[i]})
        assert all(t.path.exists() for t in g2[i])


@pytest.fixture
def silent_stems(tmp_path):
    return stems_from(tmp_path, np.zeros(10 * SR))


@pytest.fixture
def noise_floor_stems(tmp_path):
    return stems_from(tmp_path, 0.003 * np.random.default_rng(0).standard_normal(10 * SR))


@pytest.fixture
def broll_stems(tmp_path):
    """Loud, voiced-span-long, but pitchless: noise instead of a voice."""
    return stems_from(tmp_path, 0.2 * np.random.default_rng(0).standard_normal(10 * SR))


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
    project = load_dub(tmp_path / "shared")
    project.cues.append(project.cues[1].model_copy())  # a second cue cloning the same window
    prompts = make_prompts(project, voiced_stems, tmp_path / "work")
    assert list(prompts) == [(3.5, 5.0)]
    assert prompts[(3.5, 5.0)].name == "3.50-5.00.wav"
    x = load_wav(prompts[(3.5, 5.0)])
    assert abs(np.abs(x).max() - 0.7) < 0.01 and 1.4 < len(x) / SR <= 1.5


def test_prompt_slices_stems_relative_to_range_start(tmp_path):
    project = load_dub(tmp_path, {"source.range": [2, 10], "cues[0].at": [2.5, 3.0]})
    x = np.zeros(8 * SR)
    x[int(1.5 * SR) : int(3.0 * SR)] = voice_tone(1.5)  # stem t=1.5 is source second 3.5
    prompts = make_prompts(project, stems_from(tmp_path, x), tmp_path / "work")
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


def test_match_takes_the_better_of_say_and_the_subtitle(voiced_stems, fake, tmp_path):
    (tmp_path / "p").mkdir()
    project = load_dub(tmp_path / "p", {"cues[1].voice.say": "Gud bye"})  # phonetic say; Whisper writes the real spelling
    assert plan.match_ratio("Goodbye", "Gud bye") < 0.9
    work = project.root / "work"
    g = generate(project, voiced_stems, work, python=Path(sys.executable), script=fake)
    assert all(t.match == 1.0 for t in g[1])  # heard "Goodbye" equals the English subtitle
    project.cues[1].text["en"] = "Something else entirely"  # takes are reused (the take key ignores text) but rescored
    again = generate(project, voiced_stems, work, python=Path(sys.executable), script=fake)
    assert len(calls(tmp_path)) == 1 and all(t.match < 0.9 for t in again[1])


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
