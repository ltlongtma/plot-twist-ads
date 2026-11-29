"""Installed Google Chrome driven by Playwright: stills and frame-exact CSS animation capture."""

import subprocess
from collections.abc import Sequence
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import Page, sync_playwright

from ..errors import RenderError

DEFAULT_FONTS = ("Montserrat",)

_MISSING_FONTS = """async ([families, ms]) => {
  await Promise.race([document.fonts.ready, new Promise(done => setTimeout(done, ms))]);
  await Promise.all(Array.from(document.images, img => img.decode().catch(() => {})));
  const loaded = new Set();
  for (const f of document.fonts) if (f.status === 'loaded') loaded.add(f.family.replace(/^["']|["']$/g, ''));
  return families.filter(f => !loaded.has(f));
}"""
_PAUSE_ANIMATIONS = "() => { window.__a = document.getAnimations(); window.__a.forEach(a => a.pause()); }"
_SEEK_ANIMATIONS = "t => window.__a.forEach(a => { a.currentTime = t; })"


class Chrome:
    """Context manager owning one browser; pages are opened per capture.

    `timeout` (seconds) bounds how long a page may take to settle and its fonts to load."""

    def __init__(self, timeout: float = 30.0) -> None:
        self.timeout = timeout

    def __enter__(self) -> "Chrome":
        self._pw = sync_playwright().start()
        try:
            self._browser = self._pw.chromium.launch(channel="chrome")
        except PlaywrightError as e:
            self._pw.stop()
            raise RenderError(f"could not start Google Chrome; run `plot-twist-ads doctor` ({e})") from e
        return self

    def __exit__(self, *exc) -> None:
        self._browser.close()
        self._pw.stop()

    def open(self, html: str, width: int, height: int, fonts: Sequence[str] = DEFAULT_FONTS) -> Page:
        """Load `html` at the given viewport, wait for fonts, and fail if any of `fonts` is not loaded."""
        page = self._browser.new_page(viewport={"width": width, "height": height})
        try:
            settled = True
            try:
                page.set_content(html, wait_until="networkidle", timeout=self.timeout * 1000)
            except PlaywrightTimeout:
                settled = False  # a stalled request (e.g. Google Fonts); the font check below says which family is missing
            missing = page.evaluate(_MISSING_FONTS, [list(fonts), self.timeout * 1000])
            if missing:
                raise RenderError(f"font '{missing[0]}' did not load")
            if not settled:
                raise RenderError(f"page did not finish loading within {self.timeout:g} s")
        except BaseException:
            page.close()
            raise
        return page

    def still(
        self,
        html: str,
        out: Path,
        width: int = 1080,
        height: int = 1920,
        transparent: bool = False,
        fonts: Sequence[str] = DEFAULT_FONTS,
    ) -> Path:
        out.parent.mkdir(parents=True, exist_ok=True)
        page = self.open(html, width, height, fonts)
        try:
            page.screenshot(path=str(out), omit_background=transparent)
        finally:
            page.close()
        return out

    def screenshot(self, url: str, out: Path, width: int = 1080, height: int = 1920, full_page: bool = False) -> Path:
        """Load `url` (best-effort wait for network idle) and save a PNG; `full_page` captures the whole scroll height."""
        out.parent.mkdir(parents=True, exist_ok=True)
        page = self._browser.new_page(viewport={"width": width, "height": height})
        try:
            page.goto(url, wait_until="load", timeout=self.timeout * 1000)
            try:
                page.wait_for_load_state("networkidle", timeout=min(self.timeout, 5.0) * 1000)
            except PlaywrightTimeout:
                pass  # pages with polling or analytics never go idle; the loaded page is good enough
            page.screenshot(path=str(out), full_page=full_page)
        except PlaywrightError as e:
            raise RenderError(f"could not capture {url}: {str(e).splitlines()[0]}") from e
        finally:
            page.close()
        return out

    def film(
        self,
        html: str,
        out: Path,
        duration: float,
        width: int = 1080,
        height: int = 1920,
        fps: int = 30,
        fonts: Sequence[str] = DEFAULT_FONTS,
    ) -> Path:
        """Render every CSS animation frame by frame (paused, seeked to f/fps) into an h264 mp4."""
        out.parent.mkdir(parents=True, exist_ok=True)
        page = self.open(html, width, height, fonts)
        enc = subprocess.Popen(
            ["ffmpeg", "-v", "error", "-y", "-f", "image2pipe", "-framerate", str(fps), "-c:v", "mjpeg", "-i", "-",
             "-c:v", "libx264", "-crf", "16", "-preset", "fast", "-pix_fmt", "yuv420p", str(out)],
            stdin=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )  # fmt: skip
        try:
            page.evaluate(_PAUSE_ANIMATIONS)
            for f in range(round(duration * fps)):
                page.evaluate(_SEEK_ANIMATIONS, f * 1000 / fps)
                enc.stdin.write(page.screenshot(type="jpeg", quality=95))
            enc.stdin.close()
        except BrokenPipeError:
            pass  # ffmpeg exited early; its stderr below says why
        finally:
            page.close()
            if enc.poll() is None and not enc.stdin.closed:
                enc.stdin.close()
        err = enc.stderr.read().decode(errors="replace").strip()
        if enc.wait() != 0:
            raise RenderError(f"ffmpeg failed while encoding {out.name}:\n{err}")
        return out
