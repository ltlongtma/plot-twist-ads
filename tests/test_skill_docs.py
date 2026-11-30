"""The agent skill documents the real CLI and the real template parameters."""

import re
from pathlib import Path

import pytest
from ruamel.yaml import YAML

from plot_twist_ads import cli, env
from plot_twist_ads.templates import load_registry

ROOT = Path(__file__).parents[1]
SKILL = ROOT / "skill"
REGISTRY = load_registry()


def _read(*parts: str) -> str:
    return SKILL.joinpath(*parts).read_text(encoding="utf-8")


def _section(text: str, name: str) -> str:
    """Body of the `## <name>` section, up to the next `## ` heading."""
    m = re.search(rf"^## {re.escape(name)}\s*$(.*?)(?=^## |\Z)", text, re.DOTALL | re.MULTILINE)
    assert m, f"templates.md has no '## {name}' section"
    return m.group(1)


def _commands() -> list[str]:
    return [c.name or c.callback.__name__ for c in cli.app.registered_commands]


def test_registry_is_not_empty():
    assert REGISTRY, "no scene templates found; the docs test would pass vacuously"


@pytest.mark.parametrize("name", sorted(REGISTRY))
def test_every_template_section_lists_all_fields(name):
    body = _section(_read("references", "templates.md"), name)
    spec = REGISTRY[name]
    for field in spec.fields:
        assert f"`{field}`" in body, f"template '{name}': field '{field}' is not documented"


@pytest.mark.parametrize("name", sorted(REGISTRY))
def test_every_template_example_is_valid(name):
    body = _section(_read("references", "templates.md"), name)
    blocks = re.findall(r"```yaml\n(.*?)```", body, re.DOTALL)
    assert blocks, f"template '{name}' has no yaml example"
    spec = REGISTRY[name]
    for block in blocks:
        (scene,) = YAML(typ="safe").load(block)
        assert scene["template"] == name
        params = scene["params"]
        assert set(params) <= set(spec.fields), f"unknown params in '{name}' example"
        assert spec.required <= set(params), f"'{name}' example misses required params"


def test_templates_doc_covers_media_and_screenshot_scenes():
    text = _read("references", "templates.md")
    assert "media:" in text and "screenshot:" in text


def test_skill_names_every_cli_command():
    skill = _read("SKILL.md")
    commands = _commands()
    assert {"init", "search", "fetch", "analyze", "dub", "render", "build", "doctor"} <= set(commands)
    for cmd in commands:
        assert f"plot-twist-ads -p my-promo {cmd}" in skill or f"plot-twist-ads {cmd}" in skill, f"SKILL.md has no `plot-twist-ads {cmd}` command"


def test_skill_frontmatter():
    head = re.match(r"---\n(.*?)\n---\n", _read("SKILL.md"), re.DOTALL)
    assert head, "SKILL.md needs frontmatter"
    meta = YAML(typ="safe").load(head.group(1))
    assert meta["name"] == "plot-twist-ads"
    assert meta["description"].startswith("Use when making a plot-twist promo video")


def test_skill_rights_rule_and_fix_loop():
    skill = _read("SKILL.md")
    assert re.search(r"never run `fetch --i-have-rights`", skill, re.IGNORECASE)
    assert "at most 3" in skill
    for warning in ("overflows by", "misheard", "pitch off by", "has no voiced audio"):
        assert warning in skill, f"fix loop does not cover '{warning}'"


def test_legal_reference_points():
    legal = _read("references", "legal.md")
    for needle in ("end-card", "credit", "consent", "Perth", "internal", "public"):
        assert needle in legal, f"legal.md does not mention '{needle}'"


def test_script_writing_reference_points():
    guide = _read("references", "script-writing.md")
    for needle in ("2.5", "voice: keep", "acronym"):
        assert needle in guide, f"script-writing.md does not mention '{needle}'"


def test_skill_and_readme_dubbing_prerequisites_and_mix():
    skill = _read("SKILL.md")
    assert "plot-twist-ads[stems]" in skill and "doctor --install-tts" in skill
    readme = (SKILL.parent / "README.md").read_text(encoding="utf-8")
    assert re.search(r"^plot-twist-ads -p my-promo render --mix work/mix\.wav", readme, re.MULTILINE)


def test_skill_forbids_hand_editing_rights():
    assert "Never edit `source.license` or `source.rights_confirmed` by hand" in _read("SKILL.md")


BARE = re.compile(r"""install\s+(['"]?)plot-twist-ads(\[stems\])?\1(?!\s*@)(?=[\s`'".,)]|$)""")


def test_docs_install_from_github():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert env.INSTALL in readme and 'uv tool install "plot-twist-ads[stems] @ git+' in readme
    assert 'uv tool install "plot-twist-ads[stems] @ git+' in _read("SKILL.md")


def test_no_doc_installs_the_bare_pypi_name():
    for path in [ROOT / "README.md", *SKILL.rglob("*.md"), *(ROOT / "examples").rglob("*.md")]:
        assert not BARE.search(path.read_text(encoding="utf-8")), path
    assert not BARE.search(env.STEMS_INSTALL)
