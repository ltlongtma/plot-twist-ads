import os
import platform
import shutil
import time
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

from . import media
from .errors import DubError

T = TypeVar("T")

CACHE_DIR = Path.home() / ".cache" / "plot-twist-ads"
DEFAULT_TTS_VENV = CACHE_DIR / "tts-venv"
MODELS_DIR = CACHE_DIR / "models"
REPO_URL = "https://github.com/ltlongtma/plot-twist-ads"
INSTALL = f'uv tool install "git+{REPO_URL}"'
_STEMS_SPEC = f'"plot-twist-ads[stems] @ git+{REPO_URL}"'
STEMS_INSTALL = f"uv tool install {_STEMS_SPEC} (or pip install {_STEMS_SPEC} in a venv)"


def device() -> str:
    """`mps` if available, else `cuda`, else `cpu`. Uses torch when importable; the core has no torch."""
    try:
        import torch
    except ImportError:
        if platform.system() == "Darwin" and platform.machine() == "arm64":
            return "mps"
        return "cuda" if shutil.which("nvidia-smi") else "cpu"
    if torch.backends.mps.is_available():
        return "mps"
    return "cuda" if torch.cuda.is_available() else "cpu"


def _venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def tts_python() -> Path:
    py = Path(os.environ.get("PTA_TTS_PYTHON") or _venv_python(DEFAULT_TTS_VENV))
    if not py.is_file():
        raise DubError(f"TTS interpreter {py} not found; run `plot-twist-ads doctor --install-tts`")
    return py


def install_tts(dest: Path = DEFAULT_TTS_VENV) -> Path:
    """Create the isolated Chatterbox venv (Python 3.11) and return its interpreter."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    py = _venv_python(dest)
    if not py.is_file():
        media.run(["uv", "venv", "--python", "3.11", str(dest)])
    media.run(["uv", "pip", "install", "--python", str(py), "chatterbox-tts==0.1.7", "setuptools<81"])
    return py


def with_retries(fn: Callable[[], T], attempts: int = 3, base_delay: float = 2.0, sleep=time.sleep) -> T:
    """Call `fn`; on any exception wait base_delay, 2*base_delay, ... between attempts, then re-raise."""
    for i in range(attempts):
        try:
            return fn()
        except Exception:
            if i == attempts - 1:
                raise
            sleep(base_delay * 2**i)
    raise ValueError("attempts must be >= 1")
