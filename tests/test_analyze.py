import json
import shutil

import pytest
from PIL import Image

from conftest import make
from plot_twist_ads import analyze as analyze_mod
from plot_twist_ads import project as project_mod
from plot_twist_ads import whisper
from plot_twist_ads.analyze import analyze, contact_sheet, detect_movie_box, scene_cuts
from plot_twist_ads.cli import app
from plot_twist_ads.templates import TemplateSpec


def test_movie_box_letterbox(letterboxed_clip):
    assert detect_movie_box(letterboxed_clip, [1, 2, 3]) == (0, 140, 1920, 800)


def test_movie_box_full_frame(plain_clip):
    assert detect_movie_box(plain_clip, [1, 2]) == (0, 0, 1280, 720)


def test_scene_cut(red_then_blue_clip):
    cuts = scene_cuts(red_then_blue_clip, 0, 10)
    assert len(cuts) == 1 and abs(cuts[0] - 5.0) < 0.1


def test_scene_cut_times_are_absolute(red_then_blue_clip):
    cuts = scene_cuts(red_then_blue_clip, 3, 8)
    assert len(cuts) == 1 and abs(cuts[0] - 5.0) < 0.1


def test_contact_sheet(plain_clip, tmp_path):
    out = contact_sheet(plain_clip, [0.5, 1, 1.5], ["a", "b", "c"], tmp_path / "c.jpg")
    assert Image.open(out).width == 270 * 3


def test_contact_sheet_wraps_rows(plain_clip, tmp_path):
    im = Image.open(contact_sheet(plain_clip, [0.2, 0.4, 0.6], ["a", "b", "c"], tmp_path / "c.jpg", cols=2))
    assert im.width == 270 * 2 and im.height > 270 * 9 // 16 * 2


@pytest.fixture
def project(tmp_path, red_then_blue_clip, monkeypatch):
    (tmp_path / "source").mkdir()
    shutil.copy(red_then_blue_clip, tmp_path / "source/s.mp4")
    make(tmp_path, {"source.file": "source/s.mp4", "source.range": [2, 10], "cues[0].at": [2.5, 3.5]})
    # Scene templates arrive in a later task; the schema only needs their names and fields here.
    registry = {
        "title": TemplateSpec("title", tmp_path, {"title": "str", "subtitle": "str"}, {"title"}),
        "end-card": TemplateSpec("end-card", tmp_path, {"name": "str", "url": "str"}, {"name"}),
    }
    monkeypatch.setattr(project_mod, "load_registry", lambda: registry)
    calls = []

    def fake(x, lang=None, model="small"):
        calls.append(len(x))
        return [whisper.Segment(0.5, 1.5, "hello there", [(0.5, 1.5, "hello there")])]

    monkeypatch.setattr(whisper, "transcribe", fake)
    return tmp_path, calls


def test_analyze_writes_absolute_times(project):
    d, calls = project
    out = analyze(d)
    data = json.loads(out.read_text())
    assert out == d / "work/analysis.json" and (d / "work/contact.jpg").is_file()
    assert abs(data["duration"] - 10) < 0.2 and data["movie_box"] == [0, 0, 320, 180]
    assert len(data["cuts"]) == 1 and abs(data["cuts"][0] - 5.0) < 0.1
    (seg,) = data["segments"]
    assert (seg["start"], seg["end"], seg["text"]) == (2.5, 3.5, "hello there")
    assert abs(seg["median_st"] - 13.65) < 0.3 and abs(seg["rms"] - 0.0884) < 0.01
    assert calls == [8 * 16000]  # only source.range was transcribed


def test_analyze_is_cached(project, monkeypatch):
    d, calls = project
    analyze(d)
    monkeypatch.setattr(analyze_mod, "scene_cuts", lambda *a, **k: pytest.fail("not cached"))
    analyze(d)
    assert len(calls) == 1


def test_cli_analyze(project):
    from typer.testing import CliRunner

    d, _ = project
    r = CliRunner().invoke(app, ["-p", str(d), "analyze"])
    assert r.exit_code == 0 and "analysis.json" in r.output


@pytest.mark.slow
def test_transcribe_say(tmp_path):
    import subprocess

    from plot_twist_ads import media

    aiff = tmp_path / "say.aiff"
    subprocess.run(["say", "-o", str(aiff), "hello world"], check=True)
    assert "hello" in whisper.heard(media.load_wav(aiff, sr=16000), "en").lower()
