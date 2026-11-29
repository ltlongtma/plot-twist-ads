"""Frame geometry: where the movie band, hook and subtitles sit in the 1080x1920 canvas."""

from dataclasses import dataclass

WIDTH = 1080
HEIGHT = 1920
MOVIE_Y = 550
HOOK_Y = 250
SUBS_H = 260
SUBS_GAP = 52


@dataclass(kw_only=True)
class Geometry:
    crop: tuple[int, int, int, int]  # x, y, w, h in source pixels
    movie_h: int  # height of the crop once scaled to 1080 wide
    movie_y: int = MOVIE_Y
    hook_y: int = HOOK_Y
    subs_y: int
    subs_h: int = SUBS_H


def geometry(box: tuple[int, int, int, int], cap_h: int = 900) -> Geometry:
    """Scale `box` (x, y, w, h) to 1080 wide; a taller result is center-cropped to aspect 1080:`cap_h`."""
    x, y, w, h = box
    movie_h = round(h * WIDTH / w)
    crop = box
    if movie_h > cap_h:
        crop_h = round(w * cap_h / WIDTH)
        crop = (x, y + (h - crop_h) // 2, w, crop_h)
        movie_h = cap_h
    return Geometry(crop=crop, movie_h=movie_h, subs_y=MOVIE_Y + movie_h + SUBS_GAP)
