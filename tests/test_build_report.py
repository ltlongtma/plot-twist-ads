import json
import math
import subprocess

import pytest
from conftest import patch, stats
from ruamel.yaml import YAML
from typer.testing import CliRunner

from plot_twist_ads import build as build_mod
from plot_twist_ads.build import build
from plot_twist_ads.cli import app
from plot_twist_ads.dub.plan import Choice
from plot_twist_ads.errors import ProjectError
from plot_twist_ads.media import probe
from plot_twist_ads.project import load_project
from plot_twist_ads.report import build_report, qa_sheet


def set_yaml(root, changes: dict) -> None:
    y = YAML()
    y.width = 4096
    f = root / "project.yaml"
    data = y.load(f.read_text(encoding="utf-8"))
    patch(data, changes)
    with f.open("w", encoding="utf-8") as out:
        y.dump(data, out)


def choice(**kw) -> Choice:
    base = dict(take=stats(heard="Clod", match=0.8), tempo=1.1, start=3.6, overflow_s=0.0, misheard=False, pitch_delta_st=0.5)
    return Choice(**{**base, **kw})


@pytest.fixture
def fake_video(letterbox10_clip):
    return letterbox10_clip


def load(project):
    return load_project(project.root)


def test_unsupported_language_skips_dub(project_fixture, chrome, google_fonts, monkeypatch):  # Review Focus 3
    set_yaml(project_fixture.root, {"dub.language": "vi", "cues[1].voice": {"speaker": "a", "say": "Tam biet"}})
    monkeypatch.setattr("plot_twist_ads.env.tts_python", lambda: pytest.fail("TTS env touched"))
    r = json.loads(build(project_fixture.root, chrome=chrome).read_text())
    assert r["dub"] == {"status": "skipped", "reason": "language 'vi' not supported by Chatterbox; kept original audio"}
    assert r["cues"] == [] and r["resolution"] == [1080, 1920]
    assert (project_fixture.root / "out/qa.jpg").exists()


def test_no_voiced_cues_skips_dub(project_fixture, chrome, google_fonts, monkeypatch):
    monkeypatch.setattr("plot_twist_ads.dub.mix.dub", lambda d: pytest.fail("dub called"))
    r = json.loads(build(project_fixture.root, chrome=chrome).read_text())
    assert r["dub"] == {"status": "skipped", "reason": "no voiced cues"}


def test_dub_mix_goes_into_render_and_report(project_fixture, chrome, google_fonts, monkeypatch, tmp_path_factory, capsys):
    set_yaml(project_fixture.root, {"cues[1].voice": {"speaker": "a", "say": "Goodbye"}})
    wav = tmp_path_factory.mktemp("mix") / "mix.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i", "sine=f=330:d=10", str(wav)], check=True)
    ch = {1: choice(overflow_s=0.31, misheard=True, pitch_delta_st=-4.2)}
    monkeypatch.setattr("plot_twist_ads.dub.mix.dub", lambda d: (wav, ch))
    seen = {}
    real = build_mod.composite.render
    monkeypatch.setattr(build_mod.composite, "render", lambda d, m=None, c=None: seen.update(mix=m) or real(d, m, c))
    path = build(project_fixture.root, chrome=chrome)
    r = json.loads(path.read_text())
    assert seen["mix"] == wav and r["dub"] == {"status": "done"}
    assert [c["index"] for c in r["cues"]] == [1] and r["cues"][0]["heard"] == "Clod" and r["cues"][0]["at"] == [3.5, 5.0]
    assert r["warnings"] == ["cues[1] overflows by 0.31s", "cues[1] misheard: 'Clod'", "cues[1] pitch off by -4.2 st"]
    assert "warning: cues[1] overflows by 0.31s" in capsys.readouterr().err


def test_report_warnings(project_fixture, fake_video):
    ch = {0: choice(overflow_s=0.31, misheard=True, pitch_delta_st=-4.2)}
    w = build_report(load(project_fixture), fake_video, {"status": "done"}, ch)["warnings"]
    assert w == ["cues[0] overflows by 0.31s", "cues[0] misheard: 'Clod'", "cues[0] pitch off by -4.2 st"]


@pytest.mark.parametrize("delta", [3.0, -3.0, 0.0, math.nan])
def test_pitch_within_tolerance_or_nan_does_not_warn(project_fixture, fake_video, delta):
    r = build_report(load(project_fixture), fake_video, {"status": "done"}, {0: choice(pitch_delta_st=delta)})
    assert r["warnings"] == []


def test_report_shape_and_json_safe(project_fixture, fake_video):
    ch = {1: choice(pitch_delta_st=math.nan, take=stats(heard="Goodbye", match=0.95, median_st=math.nan))}
    r = build_report(load(project_fixture), fake_video, {"status": "done"}, ch)
    p = probe(fake_video)
    assert (r["video"], r["resolution"], r["layout"]) == (str(fake_video), [1920, 1080], {"subs_y": 550 + 450 + 52})
    assert r["duration"] == pytest.approx(p.duration, abs=0.01)
    c = r["cues"][0]
    assert c == {
        "index": 1, "at": [3.5, 5.0], "start": 3.6, "tempo": 1.1, "overflow_s": 0.0, "match": 0.95, "misheard": False,
        "heard": "Goodbye", "pitch_delta_st": None, "take": "t.wav",
    }  # fmt: skip
    json.dumps(r, allow_nan=False)


def test_qa_sheet_has_a_thumbnail_per_cue_and_scene(project_fixture, fake_video, tmp_path):
    out = qa_sheet(load(project_fixture), fake_video, tmp_path / "qa.jpg")
    from PIL import Image

    with Image.open(out) as im:
        assert im.width == 270 * 4 and im.height > 0  # 2 cues + 2 scenes, one row of 4


def test_second_build_reuses_cache(project_fixture, chrome, google_fonts):
    build(project_fixture.root, chrome=chrome)
    video = project_fixture.root / "out/video.mp4"
    t = video.stat().st_mtime_ns
    build(project_fixture.root, chrome=chrome)
    assert video.stat().st_mtime_ns == t
    set_yaml(project_fixture.root, {"twist": 5.5})
    build(project_fixture.root, chrome=chrome)
    assert video.stat().st_mtime_ns != t


def test_build_fails_fast_on_bad_scene_params(project_fixture, monkeypatch):
    set_yaml(project_fixture.root, {"cues[1].voice": {"speaker": "a", "say": "Goodbye"}, "scenes[0].template": "steps", "scenes[0].params": {"title": "x", "steps": []}})
    monkeypatch.setattr("plot_twist_ads.dub.mix.dub", lambda d: pytest.fail("dub ran before scene check"))
    with pytest.raises(ProjectError, match=r"scenes\[0\]\.params\.steps must not be empty"):
        build(project_fixture.root)


def test_build_rerenders_after_video_overwritten_elsewhere(project_fixture, chrome, google_fonts, monkeypatch, tmp_path_factory):
    calls = []
    real = build_mod.composite.render
    monkeypatch.setattr(build_mod.composite, "render", lambda d, m=None, c=None: calls.append(m) or real(d, m, c))
    build(project_fixture.root, chrome=chrome)
    build(project_fixture.root, chrome=chrome)
    assert len(calls) == 1
    wav = tmp_path_factory.mktemp("mix") / "other.wav"  # what `render --mix` does: overwrite out/video.mp4, leave the build key alone
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i", "sine=f=330:d=10", str(wav)], check=True)
    real(project_fixture.root, wav, chrome)
    build(project_fixture.root, chrome=chrome)
    assert len(calls) == 2


def test_build_rerenders_when_the_logo_changes(project_fixture, chrome, google_fonts, monkeypatch):
    from PIL import Image

    logo = project_fixture.root / "logo.png"
    Image.new("RGB", (200, 100), (0, 255, 0)).save(logo)
    set_yaml(project_fixture.root, {"product.brand.logo": "logo.png"})
    calls = []
    real = build_mod.composite.render
    monkeypatch.setattr(build_mod.composite, "render", lambda d, m=None, c=None: calls.append(m) or real(d, m, c))
    build(project_fixture.root, chrome=chrome)
    build(project_fixture.root, chrome=chrome)
    assert len(calls) == 1
    Image.new("RGB", (200, 100), (0, 0, 255)).save(logo)
    build(project_fixture.root, chrome=chrome)
    assert len(calls) == 2


def test_build_with_missing_logo_fails_validation(project_fixture):
    set_yaml(project_fixture.root, {"product.brand.logo": "nope.png"})
    with pytest.raises(ProjectError, match=r"product\.brand\.logo 'nope\.png' not found"):
        build(project_fixture.root)


def test_cli_build_prints_report_path(project_fixture, monkeypatch):
    monkeypatch.setattr(build_mod, "build", lambda d: d / "out/report.json")
    res = CliRunner().invoke(app, ["-p", str(project_fixture.root), "build"])
    assert res.exit_code == 0 and f"wrote {project_fixture.root / 'out/report.json'}" in res.output


def test_cli_build_pta_error_exits_2(tmp_path):
    res = CliRunner().invoke(app, ["-p", str(tmp_path), "build"])
    assert res.exit_code == 2 and "error:" in res.output
