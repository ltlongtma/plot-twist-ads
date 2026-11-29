import socket
import threading

import pytest
from conftest import alpha_coverage, frame, mean_luma
from jinja2 import Environment
from markupsafe import Markup

from plot_twist_ads.errors import RenderError
from plot_twist_ads.media import probe
from plot_twist_ads.render.layout import geometry
from plot_twist_ads.render.overlay import hook_png, jinja_env, subtitle_track

FADE_IN_1S_HTML = (
    "<style>html,body{margin:0;background:#000}div{width:64px;height:64px;background:#fff;"
    "animation:f 1s linear both}@keyframes f{from{opacity:0}to{opacity:1}}</style><div></div>"
)


def test_geometry_letterbox():
    g = geometry((0, 140, 1920, 800))
    assert (g.movie_h, g.subs_y) == (450, 1052)
    assert g.crop == (0, 140, 1920, 800) and (g.movie_y, g.hook_y, g.subs_h) == (550, 250, 260)


def test_geometry_tall_source_capped():
    g = geometry((0, 0, 1080, 1920))
    assert g.movie_h == 900 and g.crop == (0, 510, 1080, 900) and g.subs_y == 1502


def render_macro(source: str, **ctx) -> str:
    env = jinja_env()
    return env.from_string('{% from "macros.html" import anim, typed, count, mark, stagger, scene with context %}' + source).render(**ctx)


def test_macros_anim_typed_count_mark():
    assert render_macro("{{ anim('up', 1, 0.4) }}") == "animation:up 0.400s cubic-bezier(.2,.8,.2,1) 1.000s both;"
    out = render_macro("{{ typed('<b>hi</b>', 0.5, 0.4) }}")
    assert "width:9ch" in out and "steps(9)" in out and "&lt;b&gt;hi&lt;/b&gt;" in out  # plain text is escaped and counted as typed
    assert "width:2ch" in render_macro("{{ typed(s, 0.5, 0.4) }}", s=Markup("<b>hi</b>"))  # markup counts visible characters
    out = render_macro("{{ count(412, 1, 0.5) }}")
    assert "@keyframes c412 { to { --v: 412 } }" in out and "width:3ch" in out
    assert 'class="mark"' in render_macro("{{ mark('x', 1) }}")


def test_macros_stagger_marks_counts_and_escapes():
    out = render_macro("{{ stagger(lines, 1.0, 0.5) }}", lines=["a [[b]] COUNT7", "", "<i>"])
    assert out.count('class="ln"') == 3
    assert 'class="mark"' in out and "c7" in out and "&nbsp;" in out and "&lt;i&gt;" in out
    assert "animation:rise 0.300s cubic-bezier(.2,.8,.2,1) 1.500s both" in out  # second line starts one step later


def test_scene_macro_uses_brand_color(tmp_path):
    from conftest import load_dub

    p = load_dub(tmp_path)
    out = render_macro("{{ scene('<p>x</p>', 2) }}", brand=p.product.brand)
    assert "--brand: #ff5a36" in out and "&lt;p&gt;" in out and "animation:push 2.000s" in out
    assert "F5C342" not in out


def test_template_env_is_autoescaped_package_loader():
    env = jinja_env()
    assert isinstance(env, Environment) and env.autoescape
    assert {"macros.html", "base.css", "subtitles/subtitle.html", "subtitles/hook.html"} <= set(env.list_templates())


def test_missing_font_fails(chrome, tmp_path):  # Review Focus 1
    with pytest.raises(RenderError, match="font 'NoSuchFont' did not load"):
        chrome.still('<p style="font-family:NoSuchFont">x</p>', tmp_path / "x.png", fonts=["NoSuchFont"])


def test_stalled_font_request_fails_with_render_error(chrome, monkeypatch, tmp_path):
    """A server that accepts but never answers must give RenderError, not a raw Playwright timeout."""
    server = socket.create_server(("127.0.0.1", 0))
    held = []

    def accept_and_stall():
        try:
            while True:
                held.append(server.accept()[0])
        except OSError:  # server closed
            pass

    threading.Thread(target=accept_and_stall, daemon=True).start()
    html = f'<link rel="stylesheet" href="http://127.0.0.1:{server.getsockname()[1]}/css"><p style="font-family:Montserrat">x</p>'
    monkeypatch.setattr(chrome, "timeout", 1)
    try:
        with pytest.raises(RenderError, match="font 'Montserrat' did not load"):
            chrome.still(html, tmp_path / "x.png")
    finally:
        server.close()
        for conn in held:
            conn.close()


def test_film_frame_exact(chrome, tmp_path):
    out = chrome.film(FADE_IN_1S_HTML, tmp_path / "f.mp4", 1.0, width=64, height=64, fonts=[])
    assert probe(out).duration == pytest.approx(1.0, abs=0.04)
    assert mean_luma(frame(out, 0.0)) < 20 and mean_luma(frame(out, 0.96)) > 230


def test_hook_png_is_transparent_overlay(chrome, google_fonts, project_fixture, tmp_path):
    img = frame(hook_png(chrome, project_fixture, tmp_path / "hook.png"), 0)
    assert img.shape == (300, 1080, 4)
    assert img[0, 0, 3] == 0 and 0.01 < alpha_coverage(img) < 0.5


def test_subtitle_track_alpha_and_timing(chrome, google_fonts, project_fixture, tmp_path):
    mov = subtitle_track(chrome, project_fixture, tmp_path / "s.mov")
    p = probe(mov)
    assert (p.width, p.height) == (1080, 260) and p.duration == pytest.approx(10.0, abs=0.05)
    assert alpha_coverage(frame(mov, 1.5)) > 0.01 and alpha_coverage(frame(mov, 9.9)) == 0
    assert alpha_coverage(frame(mov, 3.2)) == 0  # gap between cues
