from pathlib import Path

import pytest
from conftest import make, write_metadata
from typer.testing import CliRunner

from plot_twist_ads.cli import app
from plot_twist_ads.errors import ProjectError
from plot_twist_ads.media import Probe
from plot_twist_ads.project import load_project, save_source, write_skeleton
from plot_twist_ads.templates import load_registry


def _template(scenes: Path, name: str, fields: str, required: str) -> None:
    scenes.joinpath(f"{name}.html").write_text(
        "<html><body>\n"
        f'<script type="application/json" id="params">{{"fields": {fields}, "required": {required}}}</script>\n'
        "</body></html>\n"
    )


@pytest.fixture
def reg(tmp_path_factory):
    root = tmp_path_factory.mktemp("templates")
    scenes = root / "scenes"
    scenes.mkdir()
    _template(scenes, "title", '{"title": "str", "subtitle": "str"}', '["title"]')
    _template(scenes, "end-card", '{"name": "str", "url": "str"}', '["name"]')
    return load_registry(root)


def test_registry_parses_fields(reg):
    spec = reg["title"]
    assert spec.name == "title" and spec.path.name == "title.html"
    assert spec.fields == {"title": "str", "subtitle": "str"} and spec.required == {"title"}
    assert set(reg) == {"title", "end-card"}


def test_registry_missing_dir_is_empty(tmp_path):
    assert load_registry(tmp_path / "nope") == {}


def test_registry_rejects_bad_template(tmp_path):
    (tmp_path / "scenes").mkdir()
    _template(tmp_path / "scenes", "bad", '{"x": "float"}', "[]")
    with pytest.raises(ProjectError, match="field 'x' has unknown type"):
        load_registry(tmp_path)


def test_valid_loads(tmp_path, reg):
    p = load_project(make(tmp_path), reg, check_source=False)
    assert p.twist == 6.0 and p.source.range == (0.0, 10.0) and p.root == tmp_path


@pytest.mark.parametrize(
    "changes,msg",
    [
        ({"cues[1].at": [1.0, 2.5]}, "cues[0].at overlaps cues[1]"),
        ({"cues[1].at": [0.5, 2.5]}, "cues[1].at starts before cues[0].at"),
        ({"cues[1].at": [3.5, 12.0]}, "cues[1].at outside source.range"),
        ({"cues[0].text": {"vi": "x"}}, "cues[0].text missing 'en'"),
        ({"cues[0].voice": {"speaker": "zz", "say": "x"}}, "cues[0].voice.speaker 'zz' not in dub.speakers"),
        ({"cues[1].voice.speaker": "zz"}, "cues[1].voice.speaker 'zz' not in dub.speakers"),
        ({"scenes[1].until": 9.5}, "scenes[-1].until 9.5 != source.range[1] 10.0"),
        ({"scenes[0].until": 5.0}, "scenes[0].until must be greater than 6.0"),
        ({"scenes[1].until": 8.0}, "scenes[1].until must be greater than 8.0"),
        ({"scenes[0].template": None}, "scenes[0] needs exactly one of template, media, screenshot"),
        ({"scenes[0].media": "a.mp4"}, "scenes[0] needs exactly one of template, media, screenshot"),
        ({"scenes[0].template": "nope"}, "scenes[0].template 'nope' unknown"),
        ({"scenes[0].params.foo": 1}, "scenes[0].params unknown field 'foo' for template 'title'"),
        ({"scenes[0].params": {"subtitle": "x"}}, "scenes[0].params missing field 'title'"),
        ({"scenes[0].params.title": 3}, "scenes[0].params.title must be of type str"),
        ({"scenes[0].template": None, "scenes[0].media": "assets/x.mp4"}, "scenes[0].media 'assets/x.mp4' not found"),
        ({"layout.hook": {"vi": "x"}}, "layout.hook missing 'en'"),
        (
            {"source.license": "standard", "source.rights_confirmed": False},
            "source.rights_confirmed must be true for license 'standard'; ask the user to confirm their rights, "
            "then run `plot-twist-ads fetch <url|file> --i-have-rights`",
        ),
        ({"twist": 12.0}, "twist 12.0 outside source.range [0.0, 10.0]"),
        ({"cues[0].at": [3.0, 1.0]}, "cues[0].at must have start before end"),
        ({"cues[0].at": [2.0, 2.0]}, "cues[0].at must have start before end"),
        ({"cues[1].voice.prompt": [5.0, 4.0]}, "cues[1].voice.prompt must have start before end"),
        ({"cues[1].voice.prompt": [3.5, 12.0]}, "cues[1].voice.prompt outside source.range"),
        ({"source.range": [2, 10], "cues[0].at": [2.5, 3.0], "cues[1].voice.prompt": [1.0, 2.0]}, "cues[1].voice.prompt outside source.range"),
        ({"cues[0].text": {"vi": "x", "en": "  "}}, "cues[0].text.en must not be empty"),
        ({"cues[1].text": {"vi": "", "en": "x"}}, "cues[1].text.vi must not be empty"),
        ({"layout.hook": {"vi": "x", "en": ""}}, "layout.hook.en must not be empty"),
        ({"layout.hook": {"vi": " \t", "en": "x"}}, "layout.hook.vi must not be empty"),
        ({"product.brand.logo": "assets/logo.png"}, "product.brand.logo 'assets/logo.png' not found"),
    ],
)
def test_errors(tmp_path, reg, changes, msg):
    with pytest.raises(ProjectError) as e:
        load_project(make(tmp_path, changes), reg, check_source=False)
    assert msg in e.value.errors
    assert msg in str(e.value)


def test_rights_error_points_at_fetch(tmp_path):
    root = make(tmp_path, {"source.license": "standard", "source.rights_confirmed": False, "source.origin": "https://y/v"})
    with pytest.raises(
        ProjectError,
        match=r"ask the user to confirm their rights, then run `plot-twist-ads fetch https://y/v --i-have-rights`",
    ):
        load_project(root, check_source=False)


def test_rights_hint_shell_quotes_the_origin(tmp_path):
    origin = "https://youtube.com/watch?v=X&list=RDX"
    root = make(tmp_path, {"source.license": "standard", "source.rights_confirmed": False, "source.origin": origin})
    with pytest.raises(ProjectError) as e:
        load_project(root, check_source=False)
    assert f"plot-twist-ads fetch '{origin}' --i-have-rights" in str(e.value)


def test_hand_set_rights_flag_is_refused(tmp_path):
    root = make(tmp_path, {"source.license": "standard", "source.rights_confirmed": True})
    write_metadata(root, license="standard", rights_confirmed=False)  # what fetch wrote
    with pytest.raises(ProjectError, match="source.rights_confirmed was not set by fetch"):
        load_project(root, check_source=False)


def test_hand_upgraded_license_is_refused(tmp_path):
    root = make(tmp_path, {"source.license": "creativeCommon", "source.rights_confirmed": False})
    write_metadata(root, license="standard", rights_confirmed=False)
    with pytest.raises(
        ProjectError,
        match=r"source.license 'creativeCommon' does not match source/metadata.json 'standard'; run fetch again",
    ):
        load_project(root, check_source=False)


def test_rights_without_metadata_follow_yaml(tmp_path):  # projects with no fetch metadata keep working
    load_project(make(tmp_path, {"source.license": "standard", "source.rights_confirmed": True}), check_source=False)


@pytest.mark.parametrize("raw", [b"{not json", b"\xff\xfe\x00", b"[]"])
def test_corrupt_metadata_is_a_project_error(tmp_path, raw):
    root = make(tmp_path, {"source.license": "standard", "source.rights_confirmed": True})
    (root / "source").mkdir()
    (root / "source" / "metadata.json").write_bytes(raw)
    with pytest.raises(ProjectError, match=r"source/metadata.json is not valid JSON; run fetch again"):
        load_project(root, check_source=False)


def test_brand_font_must_be_a_font_family_name(tmp_path, reg):
    with pytest.raises(ProjectError, match=r"product\.brand\.font"):
        load_project(make(tmp_path, {"product.brand.font": "x;}</style>"}), reg, check_source=False)


def test_existing_logo_loads_and_resolves_against_project(tmp_path, reg):
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "logo.png").write_bytes(b"x")
    p = load_project(make(tmp_path, {"product.brand.logo": "assets/logo.png"}), reg, check_source=False)
    assert p.product.brand.logo == tmp_path / "assets" / "logo.png"


def test_user_owned_with_rights_confirmed_ok(tmp_path, reg):
    changes = {"source.license": "user-owned", "source.rights_confirmed": True}
    load_project(make(tmp_path, changes), reg, check_source=False)


def test_collects_all_errors(tmp_path, reg):
    with pytest.raises(ProjectError) as e:
        load_project(make(tmp_path, {"twist": 12.0, "cues[0].voice": {"speaker": "zz", "say": "x"}}), reg, False)
    assert len(e.value.errors) >= 2


def test_structural_errors_name_the_path(tmp_path, reg):
    changes = {"cues[1].voice": {"speaker": "a"}, "layout.movie_box": [1, 2], "subtitles.languages": []}
    with pytest.raises(ProjectError) as e:
        load_project(make(tmp_path, changes), reg, check_source=False)
    text = str(e.value)
    assert "cues[1].voice.say: " in text and "layout.movie_box: " in text and "subtitles.languages: " in text


def test_missing_project_file(tmp_path, reg):
    with pytest.raises(ProjectError, match="project.yaml not found"):
        load_project(tmp_path, reg)


def test_relative_paths_resolve_against_project_dir(tmp_path, reg):
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets/x.mp4").touch()
    changes = {"scenes[0].template": None, "scenes[0].media": "assets/x.mp4", "scenes[0].params": {}}
    p = load_project(make(tmp_path, changes), reg, check_source=False)
    assert p.scenes[0].media == tmp_path / "assets/x.mp4"


def test_source_file_unset_when_checking_source(tmp_path, reg):
    with pytest.raises(ProjectError) as e:
        load_project(make(tmp_path), reg)
    assert "source.file not set; run fetch" in e.value.errors


def test_range_beyond_source(tmp_path, reg, monkeypatch):
    d = make(tmp_path, {"source.range": [0, 70.0], "scenes[1].until": 70.0, "source.file": "source/s.mp4"})
    (d / "source").mkdir()
    (d / "source/s.mp4").touch()
    monkeypatch.setattr("plot_twist_ads.project.probe", lambda p: Probe(52.2, 854, 480, 24.0, True))
    with pytest.raises(ProjectError) as e:
        load_project(d, reg)
    assert "source.range[1] 70.0 exceeds source duration 52.2" in e.value.errors


def test_source_within_duration_loads(tmp_path, reg, monkeypatch):
    d = make(tmp_path, {"source.file": "source/s.mp4"})
    (d / "source").mkdir()
    (d / "source/s.mp4").touch()
    monkeypatch.setattr("plot_twist_ads.project.probe", lambda p: Probe(52.2, 854, 480, 24.0, True))
    assert load_project(d, reg).source.file == d / "source/s.mp4"


def test_save_source_keeps_comments(tmp_path):
    d = make(tmp_path)
    save_source(d, file="source/x.mp4", rights_confirmed=True)
    txt = (d / "project.yaml").read_text()
    assert "# keep-me" in txt and "source/x.mp4" in txt and "rights_confirmed: true" in txt


def test_skeleton_is_valid_yaml_but_unfetched(tmp_path):
    write_skeleton(tmp_path)
    with pytest.raises(ProjectError, match="source.file not set; run fetch"):
        load_project(tmp_path)


def test_skeleton_is_otherwise_valid(tmp_path):
    """Against the shipped templates, the unfetched source is the only error."""
    write_skeleton(tmp_path)
    with pytest.raises(ProjectError) as e:
        load_project(tmp_path)
    assert e.value.errors == ["source.file not set; run fetch"]
    p = load_project(tmp_path, check_source=False)
    assert p.cues[1].voice != "keep" and p.cues[1].voice.speaker in p.dub.speakers


def test_skeleton_keeps_comments_on_save(tmp_path):
    write_skeleton(tmp_path)
    save_source(tmp_path, file="source/a.mp4", origin="https://example.com/v")
    txt = (tmp_path / "project.yaml").read_text()
    assert "file: source/a.mp4" in txt and "# set by `fetch`" in txt and "origin: https://example.com/v" in txt


def test_write_skeleton_refuses_overwrite(tmp_path):
    write_skeleton(tmp_path)
    with pytest.raises(ProjectError, match="already exists"):
        write_skeleton(tmp_path)


def test_init_cli_creates_dir_and_refuses_overwrite(tmp_path):
    target = tmp_path / "new" / "proj"
    runner = CliRunner()
    ok = runner.invoke(app, ["init", str(target)])
    assert ok.exit_code == 0 and (target / "project.yaml").is_file()
    again = runner.invoke(app, ["init", str(target)])
    assert again.exit_code == 2 and "already exists" in again.output


def test_source_scope_ignores_script_errors(tmp_path):
    root = make(tmp_path, {"source.range": [12.0, 20.0]})  # cues, twist, scenes now outside the range
    with pytest.raises(ProjectError):
        load_project(root, check_source=False)
    p = load_project(root, check_source=False, scope="source")
    assert p.source.range == (12.0, 20.0)


def test_source_scope_still_checks_range_and_rights(tmp_path):
    root = make(tmp_path, {"source.range": [5.0, 5.0], "source.license": "standard", "source.rights_confirmed": False})
    with pytest.raises(ProjectError) as e:
        load_project(root, check_source=False, scope="source")
    assert "must have start before end" in str(e.value) and "rights_confirmed" in str(e.value)
