import importlib
import re
import shutil
from dataclasses import dataclass

from . import env, media
from .errors import DubError, PtaError, ToolError

REQUIRED = frozenset({"ffmpeg", "chrome", "device"})


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str
    hint: str


def _ffmpeg() -> Check:
    hint = "install ffmpeg >= 6 (macOS: brew install ffmpeg; Ubuntu: apt install ffmpeg)"
    if not shutil.which("ffmpeg"):
        return Check("ffmpeg", False, "not found on PATH", hint)
    try:
        first = media.run(["ffmpeg", "-version"]).splitlines()[0]
    except PtaError as e:
        return Check("ffmpeg", False, str(e), hint)
    m = re.search(r"version (\S+)", first)
    detail = f"ffmpeg {m.group(1)}" if m else first
    v = re.match(r"n?(\d+)", m.group(1)) if m else None
    if not v:  # git builds report `N-12345-g...`; assume recent
        return Check("ffmpeg", True, detail, "")
    ok = int(v.group(1)) >= 6
    return Check("ffmpeg", ok, detail, "" if ok else hint)


def _chrome() -> Check:
    hint = "install Google Chrome, or run `uv run playwright install chrome`"
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome")
            version = browser.version
            browser.close()
    except Exception as e:
        return Check("chrome", False, str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__, hint)
    return Check("chrome", True, f"Chrome {version}", "")


def _device() -> Check:
    return Check("device", True, env.device(), "")


def _stems() -> Check:
    try:
        importlib.import_module("audio_separator")
    except Exception as e:
        return Check("stems", False, f"audio_separator not importable ({type(e).__name__})", f"optional, needed for dubbing: {env.STEMS_INSTALL}")
    return Check("stems", True, "audio_separator importable", "")


def _tts() -> Check:
    hint = "optional: run `plot-twist-ads doctor --install-tts`"
    try:
        py = env.tts_python()
    except DubError:
        return Check("tts", False, "TTS interpreter not found", hint)
    try:
        media.run([str(py), "-c", "import chatterbox"])
    except ToolError:
        return Check("tts", False, f"chatterbox not importable via {py}", hint)
    return Check("tts", True, f"chatterbox importable via {py}", "")


def run_checks() -> list[Check]:
    return [_ffmpeg(), _chrome(), _device(), _stems(), _tts()]
