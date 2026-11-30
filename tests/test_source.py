import json
from pathlib import Path

import pytest
from conftest import make
from ruamel.yaml import YAML
from typer.testing import CliRunner
from yt_dlp.utils import DownloadError

from plot_twist_ads.cli import app
from plot_twist_ads import source as source_mod
from plot_twist_ads.errors import ProjectError, RightsError, SourceError
from plot_twist_ads.source import Candidate, classify_license, fetch, search

CC = "Creative Commons Attribution license (reuse allowed)"


def entry(id: str, license: str | None = None, duration: float = 60, live: bool = False) -> dict:
    return {
        "id": id,
        "webpage_url": f"https://x/{id}",
        "title": f"t-{id}",
        "duration": duration,
        "license": license,
        "uploader": "up",
        "view_count": 7,
        "is_live": live,
    }


def fake(entries=None, info=None, calls=None):
    """Build a ydl_factory returning canned results; downloads write a stub file."""

    class FakeYDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def extract_info(self, url, download=True):
            if calls is not None:
                calls.append((url, download))
            if url.startswith("ytsearch"):
                return {"entries": entries}
            if not download:
                return info
            path = Path(self.opts["outtmpl"] % {"id": info["id"], "ext": "mp4"})
            path.write_bytes(b"0")
            return {**info, "requested_downloads": [{"filepath": str(path)}]}

    return FakeYDL


def yaml_load(proj: Path) -> dict:
    return YAML().load((proj / "project.yaml").read_text(encoding="utf-8"))


@pytest.fixture
def proj(tmp_path):
    return make(tmp_path)


def test_classify():
    assert classify_license({"license": CC}) == "creativeCommon"
    assert classify_license({"license": "creative commons"}) == "creativeCommon"
    assert classify_license({"license": None}) == "standard" and classify_license({}) == "standard"
    assert classify_license(None) == "user-owned"


def test_search_filters_and_orders():
    entries = [entry("live", live=True), entry("long", duration=601), entry("std"), entry("cc", CC)]
    calls = []
    c = search("detective asks who", n=2, ydl_factory=fake(entries=entries, calls=calls))
    assert [x.license for x in c] == ["creativeCommon", "standard"]
    assert c[0] == Candidate("https://x/cc", "t-cc", 60, "creativeCommon", "up", 7)
    assert calls == [("ytsearch4:detective asks who", False)]


def test_search_returns_at_most_n():
    c = search("q", n=1, ydl_factory=fake(entries=[entry("a"), entry("b", CC), entry("c", CC)]))
    assert [x.url for x in c] == ["https://x/b"]


def test_search_ignores_failed_entries(monkeypatch):
    seen = []

    def factory(opts):
        seen.append(opts)
        return fake(entries=[None, entry("a", CC), None])(opts)

    c = search("q", n=3, ydl_factory=factory)
    assert seen[0]["ignoreerrors"] is True
    assert [x.url for x in c] == ["https://x/a"]


class FailingYDL:
    def __init__(self, opts):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def extract_info(self, url, download=True):
        raise DownloadError("Sign in to confirm you are not a bot")


def test_search_wraps_download_errors(monkeypatch):
    monkeypatch.setattr(source_mod, "with_retries", lambda fn: fn())
    with pytest.raises(SourceError, match="not a bot"):
        search("q", ydl_factory=FailingYDL)


def test_fetch_wraps_download_errors(proj, monkeypatch):
    monkeypatch.setattr(source_mod, "with_retries", lambda fn: fn())
    with pytest.raises(SourceError, match="https://x/v.*not a bot"):
        fetch(proj, "https://x/v", ydl_factory=FailingYDL)
    assert not (proj / "source").exists()


def test_fetch_refuses_without_rights(proj):
    with pytest.raises(RightsError, match="--i-have-rights"):
        fetch(proj, "https://x/v", ydl_factory=fake(info=entry("v")))
    assert not (proj / "source").exists()


def test_fetch_url_cc_needs_no_flag(proj):
    out = fetch(proj, "https://x/v", ydl_factory=fake(info=entry("v", CC)))
    assert out == proj / "source/v.mp4" and out.exists()
    src = yaml_load(proj)["source"]
    assert (src["file"], src["origin"], src["license"], src["rights_confirmed"]) == (
        "source/v.mp4",
        "https://x/v",
        "creativeCommon",
        False,
    )
    meta = json.loads((proj / "source/metadata.json").read_text())
    assert meta["license"] == "creativeCommon" and meta["uploader"] == "up" and meta["title"] == "t-v"
    assert meta["origin"] == "https://x/v" and meta["fetched_at"]


def test_fetch_url_standard_with_rights(proj):
    fetch(proj, "https://x/v", i_have_rights=True, ydl_factory=fake(info=entry("v")))
    src = yaml_load(proj)["source"]
    assert src["license"] == "standard" and src["rights_confirmed"] is True


def test_fetch_local_with_rights(proj, tmp_path):
    f = tmp_path / "clip.mp4"
    f.write_bytes(b"0")
    out = fetch(proj, str(f), i_have_rights=True)
    meta = json.loads((proj / "source/metadata.json").read_text())
    assert out == proj / "source/clip.mp4" and out.exists() and meta["license"] == "user-owned"
    assert yaml_load(proj)["source"]["rights_confirmed"] is True


def test_fetch_local_refuses_without_rights(proj, tmp_path):
    f = tmp_path / "clip.mp4"
    f.write_bytes(b"0")
    with pytest.raises(RightsError, match="user-owned"):
        fetch(proj, str(f))
    assert not (proj / "source").exists()


def test_cli_search_prints_json(monkeypatch):
    cands = [Candidate("https://x/a", "A", 5.0, "standard", None, None)]
    monkeypatch.setattr("plot_twist_ads.source.search", lambda need, n: cands)
    r = CliRunner().invoke(app, ["search", "need", "-n", "1"])
    assert r.exit_code == 0 and json.loads(r.stdout) == [
        {"url": "https://x/a", "title": "A", "duration": 5.0, "license": "standard", "uploader": None, "views": None}
    ]


def test_cli_fetch_rights_error_exits_2(proj, tmp_path):
    f = tmp_path / "clip.mp4"
    f.write_bytes(b"0")
    r = CliRunner().invoke(app, ["-p", str(proj), "fetch", str(f)])
    assert r.exit_code == 2 and "--i-have-rights" in r.output
    r = CliRunner().invoke(app, ["-p", str(proj), "fetch", str(f), "--i-have-rights"])
    assert r.exit_code == 0 and (proj / "source/clip.mp4").exists()


def test_fetch_url_with_relative_project_dir(proj, monkeypatch):
    """Real yt-dlp reports an absolute `filepath`, so a relative project dir must still work."""
    monkeypatch.chdir(proj.parent)
    rel = Path(proj.name)
    base = fake(info=entry("v", CC))

    class AbsYDL(base):
        def extract_info(self, url, download=True):
            result = super().extract_info(url, download)
            if download:
                result["requested_downloads"][0]["filepath"] = str((proj / "source/v.mp4").resolve())
            return result

        def __init__(self, opts):
            super().__init__({**opts, "outtmpl": str(proj.resolve() / "source/%(id)s.%(ext)s")})

    out = fetch(rel, "https://x/v", ydl_factory=AbsYDL)
    assert out == proj.resolve() / "source/v.mp4"
    assert yaml_load(proj)["source"]["file"] == "source/v.mp4"


URL = "https://youtube.com/watch?v=v&list=RDv"


def test_fetch_asks_yt_dlp_for_one_video(proj):
    seen = []
    base = fake(info=entry("v", CC))

    class RecordingYDL(base):
        def __init__(self, opts):
            super().__init__(opts)
            seen.append(opts)

    fetch(proj, URL, i_have_rights=True, ydl_factory=RecordingYDL)
    assert len(seen) == 2 and all(o.get("noplaylist") is True for o in seen)


def test_fetch_rejects_playlist(proj):
    playlist = {"_type": "playlist", "id": "PL1", "entries": []}
    with pytest.raises(SourceError, match="is a playlist; pass a single video URL"):
        fetch(proj, "https://youtube.com/playlist?list=PL1", i_have_rights=True, ydl_factory=fake(info=playlist))
    assert not (proj / "source" / "metadata.json").exists()


def test_fetch_fails_when_download_left_no_file(proj):
    base = fake(info=entry("v", CC))

    class NoFileYDL(base):
        def extract_info(self, url, download=True):
            return entry("v", CC)  # no `requested_downloads`, nothing written

    with pytest.raises(SourceError, match="produced no file"):
        fetch(proj, URL, i_have_rights=True, ydl_factory=NoFileYDL)
    assert not (proj / "source" / "metadata.json").exists()
    assert yaml_load(proj)["source"].get("file") in (None, "")


def test_fetch_without_project_yaml_does_nothing(tmp_path):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"0")

    def never(opts):
        pytest.fail("yt-dlp must not run")

    with pytest.raises(ProjectError, match="run `plot-twist-ads init"):
        fetch(tmp_path / "noproj", "https://youtube.com/watch?v=x", ydl_factory=never)
    with pytest.raises(ProjectError, match="run `plot-twist-ads init"):
        fetch(tmp_path / "noproj", str(clip), i_have_rights=True)
    assert not (tmp_path / "noproj" / "source").exists()


def test_fetch_project_without_source_mapping(tmp_path):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"0")
    proj = tmp_path / "p"
    proj.mkdir()
    (proj / "project.yaml").write_text("version: 1\n")
    with pytest.raises(ProjectError, match="no `source:` mapping"):
        fetch(proj, str(clip), i_have_rights=True)
    assert not (proj / "source").exists()


def test_cli_fetch_without_project_exits_2(tmp_path):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"0")
    r = CliRunner().invoke(app, ["-p", str(tmp_path / "noproj"), "fetch", str(clip), "--i-have-rights"])
    assert r.exit_code == 2 and r.output.startswith("error:")


def test_fetch_records_rights_in_metadata(proj):
    fetch(proj, URL, i_have_rights=True, ydl_factory=fake(info=entry("v")))
    assert json.loads((proj / "source/metadata.json").read_text())["rights_confirmed"] is True
