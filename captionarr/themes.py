"""Colour themes for the web interface, in the format of Omarchy: a TOML file with colours and nothing else.

A theme gives a background, a foreground, an accent and the sixteen colours of a terminal. The colours of the page are
worked out from them here. Whatever has to be read is moved until its contrast is enough, so a theme cannot make a page
unreadable. Nothing but colours is taken from a file, so it cannot bring a style, a script or an address either.
"""

from __future__ import annotations

import colorsys
import pathlib
import re
import tomllib
from dataclasses import dataclass, field
from functools import cache

FOLDER = pathlib.Path(__file__).with_name("palettes")
LARGEST = 64 * 1024  # bytes
NEEDED = ("background", "foreground", "accent", *(f"color{n}" for n in range(16)))
READ, SEEN = 4.5, 3.0  # contrast that AA asks for: of text, and of the edge of something that can be used
DARK, LIGHT = "tokyo-night", "catppuccin-latte"  # until somebody chooses


class NotATheme(ValueError):
    """The file cannot be used. The message can be shown and quotes nothing from it."""


@dataclass(frozen=True)
class Theme:
    id: str
    name: str
    mode: str  # "dark" or "light", by its background
    creator: str
    project: str
    licence: str
    colors: dict = field(repr=False)  # of the page, as from :func:`page`


def read(data: bytes) -> dict:
    """The colours in such a file."""
    if len(data) > LARGEST:
        raise NotATheme("the file is too large for a theme")
    try:
        found = tomllib.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        raise NotATheme("the file is not TOML") from None
    found.pop("mode", None)  # Omarchy allows it. The background says the same and is always right
    if not all(isinstance(v, str) and re.fullmatch("#[0-9a-fA-F]{6}", v) for v in found.values()):
        raise NotATheme("a theme holds colours like #1a1b26 and nothing else")
    if missing := [name for name in NEEDED if name not in found]:
        raise NotATheme(f"colours are missing: {', '.join(missing)}")
    return {name: found[name].lower() for name in NEEDED}


def load(path) -> dict:
    """The colours in this file. Not more of it is read than a theme may have."""
    with open(path, "rb") as file:
        return read(file.read(LARGEST + 1))


def _parts(color: str) -> tuple[float, ...]:
    return tuple(int(color[n : n + 2], 16) / 255 for n in (1, 3, 5))


def _light(color: str) -> float:
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in _parts(color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    """From 1, the same, to 21, black and white, as WCAG counts it."""
    low, high = sorted((_light(a), _light(b)))
    return (high + 0.05) / (low + 0.05)


def mix(a: str, b: str, share: float) -> str:
    """``share`` of ``b`` in ``a``."""
    return "#" + "".join(f"{round(255 * (x + (y - x) * share)):02x}" for x, y in zip(_parts(a), _parts(b), strict=True))


def _readable(color: str, on: tuple[str, ...], least: float) -> str:
    """The first colour from this one towards white or black that stands out enough from all of these."""
    def enough(c):
        return min(contrast(c, x) for x in on) >= least

    towards = max("#ffffff", "#000000", key=lambda end: min(contrast(end, x) for x in on))
    return next((c for n in range(101) if enough(c := mix(color, towards, n / 100))), towards)


def _nearest(colors: dict, hue: float, taken=()) -> str:
    """The colour of the theme for this hue. Themes disagree about the numbers: one has orange where a terminal has
    green, and one has no red at all. Among those that look alike, the most vivid one is taken."""
    def rank(color):
        parts = _parts(color)
        vivid = max(parts) - min(parts)
        off = abs(colorsys.rgb_to_hls(*parts)[0] * 360 - hue)
        return (min(off, 360 - off) // 20 if vivid >= 0.1 else 9), -vivid  # grey looks like nothing

    found = dict.fromkeys(colors[f"color{n}"] for n in (*range(1, 7), *range(9, 15)))
    return min([c for c in found if c not in taken] or found, key=rank)


def page(colors: dict) -> dict:
    """The colours of the page. Text is read on ``raised`` too, which is the hardest of the three surfaces."""
    back, front = colors["background"], colors["foreground"]
    surfaces = back, panel, raised = back, mix(back, front, 0.05), mix(back, front, 0.11)

    def text(color):
        return _readable(color, surfaces, READ)

    fill, bad = colors["accent"], _nearest(colors, 0)
    warn = _nearest(colors, 45, (bad,))
    return {
        "back": back,
        "panel": panel,
        "raised": raised,
        "line": mix(back, front, 0.2),
        "edge": _readable(mix(back, front, 0.4), surfaces, SEEN),
        "text": text(front),
        "soft": text(mix(back, front, 0.6)),
        "accent": text(fill),
        "fill": fill,
        "on-fill": _readable(max(back, front, key=lambda c: contrast(c, fill)), (fill,), READ),
        "good": text(_nearest(colors, 120, (bad, warn))),
        "warn": text(warn),
        "bad": text(bad),
    }


@cache
def built_in() -> tuple[Theme, ...]:
    found = []
    for one in tomllib.loads((FOLDER / "index.toml").read_text(encoding="utf-8"))["theme"]:
        colors = page(load(FOLDER / f"{one['id']}.toml"))
        mode = "light" if _light(colors["back"]) > _light(colors["text"]) else "dark"
        found.append(Theme(one["id"], one["name"], mode, one["creator"], one["project"], one["licence"], colors))
    return tuple(found)


def css() -> str:
    """Every theme as a block of variables. Without a choice the system decides between the two usual ones."""
    blocks = {
        t.id: f"color-scheme:{t.mode};" + "".join(f"--{name}:{color};" for name, color in t.colors.items())
        for t in built_in()
    }
    usual = f":root{{{blocks[DARK]}}}\n@media (prefers-color-scheme:light){{:root{{{blocks[LIGHT]}}}}}\n"
    return usual + "".join(f'[data-theme="{name}"]{{{block}}}\n' for name, block in blocks.items())
