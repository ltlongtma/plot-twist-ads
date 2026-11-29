import json
import subprocess
import sys

import pytest
from conftest import (
    band_std,
    frame,
    luma_std,
    media_project,
    one_scene_project,
    screenshot_project,
)
from typer.testing import CliRunner

from plot_twist_ads.cli import app
from plot_twist_ads.errors import ProjectError
from plot_twist_ads.media import probe
from plot_twist_ads.render import scenes as scenes_mod
from plot_twist_ads.render.composite import prepare_audio, render
from plot_twist_ads.render.scenes import check_scenes, render_scene
from plot_twist_ads.templates import load_registry

NAMES = ["title", "terminal", "feature-grid", "steps", "offer", "end-card"]


def test_registry_matches_templates():
    assert set(load_registry()) == set(NAMES)


def test_registry_declares_required_fields():
    reg = load_registry()
    assert reg["title"].required == {"title"} and reg["terminal"].required == {"title", "lines"}
    assert reg["feature-grid"].required == {"title", "items"} and reg["steps"].required == {"title", "steps"}
    assert reg["offer"].required == {"headline", "cta"} and reg["end-card"].required == {"name"}
    assert reg["end-card"].fields == {"name": "str", "url": "str", "tagline": "str", "credit": "str"}


@pytest.mark.parametrize("name", NAMES)
def test_template_renders(chrome, google_fonts, name, tmp_path, sample_params):
    out = render_scene(chrome, one_scene_project(tmp_path, name, sample_params[name]), 0, 6.0, tmp_path)
    p = probe(out)
    assert (p.width, p.height) == (1080, 1920) and p.fps == pytest.approx(30) and p.duration == pytest.approx(2.0, abs=0.04)
    assert luma_std(frame(out, 1.5)) > 5  # not a blank frame


def test_optional_params_may_be_omitted(chrome, google_fonts, tmp_path):
    project = one_scene_project(tmp_path, "end-card", {"name": "Acme"})  # no url: the mono font is not required
    assert luma_std(frame(render_scene(chrome, project, 0, 6.0, tmp_path), 1.5)) > 5


def test_terminal_types_lines_in_sequence(chrome, google_fonts, tmp_path, sample_params):
    p = one_scene_project(tmp_path, "terminal", {**sample_params["terminal"], "lines": [{"prompt": "a" * 30}, {"ok": "done"}]})
    out = render_scene(chrome, p, 0, 6.0, tmp_path / "w")
    assert band_std(frame(out, 0.1), 400, 400) < band_std(frame(out, 1.9), 400, 400)  # the window fills up over time


def test_check_scenes_names_bad_entries(tmp_path, sample_params):
    (tmp_path / "ok").mkdir()
    check_scenes(one_scene_project(tmp_path / "ok", "terminal", sample_params["terminal"]))
    bad = {
        "terminal": ({"title": "t", "lines": [{"prompt": "x"}, {"boom": "y"}]}, "scenes[0].params.lines[1]"),
        "feature-grid": ({"title": "t", "items": [{"name": "only one"}]}, "scenes[0].params.items needs 2 to 6"),
        "steps": ({"title": "t", "steps": ["a", 3]}, "scenes[0].params.steps[1] must be a string"),
    }
    for name, (params, msg) in bad.items():
        (tmp_path / name).mkdir()
        with pytest.raises(ProjectError, match=msg.replace("[", r"\[").replace("]", r"\]")):
            check_scenes(one_scene_project(tmp_path / name, name, params))


def test_media_image_scene(chrome, tmp_path, png):
    out = render_scene(chrome, media_project(tmp_path, png), 0, 6.0, tmp_path)
    p = probe(out)
    assert (p.width, p.height) == (1080, 1920) and p.duration == pytest.approx(2.0, abs=0.04)
    first, last = frame(out, 0.0), frame(out, 1.9)
    assert luma_std(first) > 5 and abs(first.astype(int) - last.astype(int)).mean() > 0.5  # pictured and zooming


def test_media_video_scene_is_extended(chrome, tmp_path, plain_clip):
    p = media_project(tmp_path, plain_clip, until=10.0)  # 4 s scene from a 3 s clip
    out = render_scene(chrome, p, 0, 6.0, tmp_path)
    info = probe(out)
    assert (info.width, info.height) == (1080, 1920) and info.duration == pytest.approx(4.0, abs=0.05)
    assert luma_std(frame(out, 3.8)) > 5  # still showing the last frame, not black


def test_screenshot_scene_scrolls(chrome, tmp_path):
    page = tmp_path / "page.html"
    page.write_text("<style>body{margin:0;height:5000px;background:linear-gradient(red,blue)}</style>")
    p = screenshot_project(tmp_path, page.as_uri(), scroll=True)
    out = render_scene(chrome, p, 0, 6.0, tmp_path)
    assert (probe(out).width, probe(out).height) == (1080, 1920) and probe(out).duration == pytest.approx(2.0, abs=0.04)
    assert frame(out, 0.0)[0, :, 0].mean() > 200 and frame(out, 1.9)[0, :, 2].mean() > frame(out, 0.0)[0, :, 2].mean() + 100


def test_screenshot_scene_without_scroll_pushes_in(chrome, tmp_path):
    page = tmp_path / "page.html"
    page.write_text("<style>body{margin:0;height:5000px;background:linear-gradient(red,blue)}</style>")
    out = render_scene(chrome, screenshot_project(tmp_path, page.as_uri(), scroll=False), 0, 6.0, tmp_path)
    assert frame(out, 0.0)[0, :, 0].mean() > 200 and frame(out, 1.9)[0, :, 0].mean() > 200  # stays at the top of the page


def test_scene_is_cached_and_invalidated(chrome, google_fonts, tmp_path, sample_params, monkeypatch):
    p = one_scene_project(tmp_path, "offer", sample_params["offer"])
    out = render_scene(chrome, p, 0, 6.0, tmp_path)
    mtime = out.stat().st_mtime_ns
    monkeypatch.setattr(chrome, "film", lambda *a, **k: pytest.fail("cache miss"))
    assert render_scene(chrome, p, 0, 6.0, tmp_path) == out and out.stat().st_mtime_ns == mtime
    monkeypatch.undo()
    p.scenes[0].params["price"] = "$19"
    render_scene(chrome, p, 0, 6.0, tmp_path)
    assert out.stat().st_mtime_ns != mtime


def test_prepare_audio_returns_mix_untouched(project_fixture, tmp_path):
    assert prepare_audio(project_fixture, tmp_path / "mix.wav", tmp_path) == tmp_path / "mix.wav"


def test_prepare_audio_normalises_source_range(project_fixture, tmp_path):
    out = prepare_audio(project_fixture, None, tmp_path)
    info = probe(out)
    assert info.has_audio and info.duration == pytest.approx(10.0, abs=0.1)
    loud = subprocess.run(["ffmpeg", "-nostdin", "-i", str(out), "-af", "loudnorm=print_format=json", "-f", "null", "-"], capture_output=True, text=True).stderr
    assert float(json.loads(loud[loud.rindex("{") : loud.rindex("}") + 1])["input_i"]) == pytest.approx(-14, abs=1.5)


def test_render_without_dub(chrome, google_fonts, project_fixture):  # 10 s synthetic source: 1920x800 content letterboxed in 1920x1080, twist 6
    v = render(project_fixture.root, chrome=chrome)
    p = probe(v)
    assert v == project_fixture.root / "out" / "video.mp4"
    assert (p.width, p.height) == (1080, 1920) and p.fps == pytest.approx(30) and p.duration == pytest.approx(10.0, abs=0.1) and p.has_audio
    assert band_std(frame(v, 1.5), y=1052, h=260) > 10  # subs_y for that box (Task 9 geometry)
    assert band_std(frame(v, 1.5), y=250, h=300) > 10  # hook above the movie before the twist
    assert band_std(frame(v, 3.0), y=550, h=450) > 10  # movie band
    after = frame(v, 7.0)
    assert band_std(after, y=250, h=300) < band_std(frame(v, 1.5), y=250, h=300) or luma_std(after) > 5  # scene replaces the movie
    assert luma_std(after) > 5


def test_cli_render_with_mix(google_fonts, project_fixture, tmp_path):
    mix = tmp_path / "mix.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i", "sine=f=440:d=10", str(mix)], check=True)
    # A separate process: the session `chrome` fixture already owns this thread's Playwright loop.
    r = subprocess.run(
        [sys.executable, "-c", "from plot_twist_ads.cli import app; app()", "-p", str(project_fixture.root), "render", "--mix", str(mix)],
        capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL,
    )  # fmt: skip
    video = project_fixture.root / "out" / "video.mp4"
    assert r.returncode == 0 and r.stdout.strip() == f"wrote {video}", r.stderr
    assert probe(video).has_audio


def test_cli_render_reports_errors(tmp_path):
    r = CliRunner().invoke(app, ["-p", str(tmp_path), "render"])
    assert r.exit_code == 2 and r.output.startswith("error: ")
