import shutil
import sys

from typer.testing import CliRunner

from plot_twist_ads import cli, doctor, env
from plot_twist_ads.doctor import Check, run_checks


def test_doctor_missing_ffmpeg(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda n: None)
    c = {c.name: c for c in run_checks()}["ffmpeg"]
    assert not c.ok and "ffmpeg" in c.hint


def test_missing_tts_interpreter_is_a_failing_check(monkeypatch, tmp_path):
    monkeypatch.setenv("PTA_TTS_PYTHON", str(tmp_path / "nope"))
    c = {c.name: c for c in run_checks()}["tts"]
    assert not c.ok and "doctor --install-tts" in c.hint


def test_stems_hint_matches_the_dub_error(monkeypatch):
    monkeypatch.setitem(sys.modules, "audio_separator", None)
    c = doctor._stems()
    assert not c.ok and env.STEMS_INSTALL in c.hint and "plot-twist-ads[stems] @ git+" in c.hint


def _checks(**ok):
    return [Check(n, ok.get(n, True), "d", "h") for n in ("ffmpeg", "chrome", "device", "stems", "tts")]


def test_cli_exit_1_only_when_required_check_fails(monkeypatch):
    runner = CliRunner()
    monkeypatch.setattr(doctor, "run_checks", lambda: _checks(stems=False, tts=False))
    r = runner.invoke(cli.app, ["doctor"])
    assert r.exit_code == 0 and len(r.output.strip().splitlines()) == 5
    assert "✗ stems" in r.output and "✓ ffmpeg" in r.output

    monkeypatch.setattr(doctor, "run_checks", lambda: _checks(chrome=False))
    r = runner.invoke(cli.app, ["doctor"])
    assert r.exit_code == 1 and "✗ chrome: d — h" in r.output


def test_cli_install_tts_runs_installer_before_checks(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(cli.env, "install_tts", lambda: calls.append("install") or tmp_path)
    monkeypatch.setattr(doctor, "run_checks", lambda: calls.append("checks") or _checks())
    r = CliRunner().invoke(cli.app, ["doctor", "--install-tts"])
    assert r.exit_code == 0 and calls == ["install", "checks"]


def test_cli_prints_pta_errors_and_exits_2(monkeypatch):
    from plot_twist_ads.errors import DubError

    def boom():
        raise DubError("no tts")

    monkeypatch.setattr(cli.env, "install_tts", boom)
    r = CliRunner().invoke(cli.app, ["doctor", "--install-tts"])
    assert r.exit_code == 2 and "error: no tts" in r.output
