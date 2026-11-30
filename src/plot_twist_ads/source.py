"""Find and fetch the source clip, and enforce the rights rule."""

import json
import shutil
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import yt_dlp
from yt_dlp.utils import DownloadError

from .env import with_retries
from .errors import RightsError, SourceError
from .project import require_source_section, save_source

License = Literal["creativeCommon", "standard", "user-owned"]

MAX_SEARCH_DURATION_S = 600
YDL_FORMAT = "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b"


@dataclass(frozen=True)
class Candidate:
    url: str
    title: str
    duration: float | None
    license: License
    uploader: str | None
    views: int | None


def classify_license(info: dict | None) -> License:
    """`None` means a local file the user supplied; otherwise read yt-dlp's `license` field."""
    if info is None:
        return "user-owned"
    if "creative commons" in (info.get("license") or "").lower():
        return "creativeCommon"
    return "standard"


def _extract(ydl, url: str, download: bool):
    """`ydl.extract_info` with retries; a yt-dlp failure becomes a SourceError."""
    try:
        return with_retries(lambda: ydl.extract_info(url, download=download))
    except DownloadError as e:
        raise SourceError(f"could not read {url}: {e}") from e


def search(need: str, n: int = 5, ydl_factory=yt_dlp.YoutubeDL) -> list[Candidate]:
    """Return up to `n` clips for `need`: no live streams, none over 10 min, Creative Commons first."""
    opts = {"quiet": True, "no_warnings": True, "skip_download": True, "ignoreerrors": True}  # one bad result must not abort the search
    with ydl_factory(opts) as ydl:
        result = _extract(ydl, f"ytsearch{2 * n}:{need}", download=False)
    candidates = [
        Candidate(
            url=e.get("webpage_url") or e["url"],
            title=e.get("title") or "",
            duration=e.get("duration"),
            license=classify_license(e),
            uploader=e.get("uploader"),
            views=e.get("view_count"),
        )
        for e in (result or {}).get("entries") or []
        if e and not e.get("is_live") and (e.get("duration") or 0) <= MAX_SEARCH_DURATION_S
    ]
    candidates.sort(key=lambda c: c.license != "creativeCommon")  # stable: keeps search order within a group
    return candidates[:n]


def fetch(dir: Path, target: str, i_have_rights: bool = False, ydl_factory=yt_dlp.YoutubeDL) -> Path:
    """Copy a local file or download a URL into `<dir>/source/` and record it in project.yaml."""
    dir = dir.resolve()  # yt-dlp reports absolute download paths
    require_source_section(dir)  # fail before any copy or download
    local = Path(target).expanduser()
    is_local = local.is_file()
    out_dir = dir / "source"
    ydl_opts = {
        "format": YDL_FORMAT,
        "outtmpl": str(out_dir / "%(id)s.%(ext)s"),
        "merge_output_format": "mp4",
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,  # a `&list=` URL means the one video, not the playlist
    }

    if is_local:
        license_: License = classify_license(None)
    else:
        with ydl_factory({**ydl_opts, "skip_download": True}) as ydl:
            probe = _extract(ydl, target, download=False)
        if probe.get("_type") == "playlist":
            raise SourceError(f"{target} is a playlist; pass a single video URL")
        license_ = classify_license(probe)
    if license_ != "creativeCommon" and not i_have_rights:
        raise RightsError(
            f"license '{license_}' needs --i-have-rights after the user confirms they may use this clip"
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    if is_local:
        file = out_dir / local.name
        if local.resolve() != file.resolve():
            shutil.copy2(local, file)
        origin, uploader, title = str(local.resolve()), None, local.stem
    else:
        with ydl_factory(ydl_opts) as ydl:
            info = _extract(ydl, target, download=True)
        downloads = info.get("requested_downloads")
        file = Path(downloads[0]["filepath"]) if downloads else out_dir / f"{info['id']}.mp4"
        if not file.is_file():
            raise SourceError(f"download of {target} produced no file at {file}")
        origin, uploader, title = target, info.get("uploader"), info.get("title")

    meta = {
        "origin": origin,
        "license": license_,
        "rights_confirmed": i_have_rights,
        "uploader": uploader,
        "title": title,
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    (out_dir / "metadata.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    save_source(
        dir,
        file=file.relative_to(dir).as_posix(),
        origin=origin,
        license=license_,
        rights_confirmed=i_have_rights,
    )
    return file


def candidates_json(candidates: list[Candidate]) -> str:
    return json.dumps([asdict(c) for c in candidates], indent=2, ensure_ascii=False)
