"""Which episode or film a file is, from the names of its folders and what a ``.nfo`` file says. It never guesses.

It reads what Sonarr, Radarr, Jellyfin and Plex write, and numbering without seasons. Whatever fits in no way, or in
two, is ``None``: a question for a person. Names and ``.nfo`` files are private and come from anywhere, so no message
holds one of them.
"""

from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

VIDEOS = (".mkv", ".mp4", ".m4v", ".avi", ".mov", ".ts", ".m2ts", ".webm", ".ogm", ".wmv")
LARGEST = 1 << 20  # bytes of a .nfo file

SEASON = re.compile(r"(?:season|series|staffel|saison)[ ._-]*(\d{1,4})|s(\d{1,4})", re.IGNORECASE)
SPECIALS = re.compile(r"specials?", re.IGNORECASE)
ID = re.compile(r"[\[{](tvdb|tmdb|imdb|anidb|anilist|mal)(?:id)?[-=]([A-Za-z0-9]+)[\]}]", re.IGNORECASE)
YEAR = re.compile(r"\((19\d\d|20\d\d)\)")
TAGS = re.compile(r"\[[^\]]*\]|\{[^}]*\}|\((?!(?:19|20)\d\d\))[^)]*\)")  # everything in brackets but a year

NUMBERED = re.compile(
    r"(?<![a-z0-9])s(\d{1,4})[ ._-]?((?:e\d{1,4}(?:-(?=e)|-?(?=e\d)|-\d{1,4}(?![\dp]))?)+)(?!\d)", re.IGNORECASE
)
CROSSED = re.compile(r"(?<![a-z0-9])(\d{1,2})x(\d{2,4})(?![a-z0-9])", re.IGNORECASE)
EXTRA_EPISODE = re.compile(r"(?<![a-z0-9])(ova|oad|ona|special|sp)[ ._-]*(\d{1,3})(?:v\d)?(?![a-z0-9])", re.IGNORECASE)
THROUGH = re.compile(
    r"(?:\s-\s(?:ep?(?:isode)?[ .]?)?|(?<![a-z0-9])(?:ep|episode|e)[ .]?)(\d{1,4})(?:v\d)?(?=\s-\s|\s*$)", re.IGNORECASE
)

# What Jellyfin and Plex keep beside an episode or a film and never show as one.
EXTRA_FOLDERS = {
    "extras", "extra", "trailers", "trailer", "samples", "sample", "featurettes", "behind the scenes", "deleted scenes",
    "interviews", "scenes", "shorts", "clips", "other", "theme-music", "backdrops", "bonus", "nc", "ncop", "nced",
}  # fmt: skip
EXTRA_NAME = re.compile(
    r"[-_](?:trailer|sample|featurette|behindthescenes|deleted|deletedscene|interview|scene|short|clip|extra)\d*$"
    r"|[-. _]{2,}(?:sample|trailer)$|\.(?:sample|trailer)$|^(?:sample|trailer)$|^sample-"
    r"|(?<![a-z0-9])(?:nc(?:op|ed)|creditless)[ ._-]?\d*(?![a-z])",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Name:
    """``season`` is None for a film and for numbering without seasons, and 0 for specials."""

    show: str = field(repr=False)
    year: int | None
    season: int | None
    episode: str
    ids: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Told:
    """What a ``.nfo`` file says. ``kind`` is "anime", "animation", "other" or None if it does not say."""

    kind: str | None = None
    ids: tuple[tuple[str, str], ...] = ()


def is_extra(parts) -> bool:
    *folders, file = parts
    return any(f.casefold() in EXTRA_FOLDERS for f in folders[1:]) or bool(EXTRA_NAME.search(os.path.splitext(file)[0]))


def _title(text: str) -> tuple[str, int | None]:
    """The words of a folder's name without its marks, and the year if it ends with one."""
    text = ID.sub(" ", text)
    years = YEAR.findall(text)
    return " ".join(YEAR.sub(" ", TAGS.sub(" ", text)).split()).strip(" -"), int(years[-1]) if years else None


def _plain(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold()))


def _season(folder: str) -> int | None:
    if SPECIALS.fullmatch(folder.strip()):
        return 0
    found = SEASON.fullmatch(_title(folder)[0])
    return int(found[1] or found[2]) if found else None


def _episode(stem: str) -> tuple[int | None, str] | None:
    """The season, if the name has one, and the episode. ``None`` if nothing is there, or more than one thing."""
    found = {(int(s), _span(re.findall(r"\d+", e))) for s, e in NUMBERED.findall(stem)}
    found = found or {(int(s), str(int(e))) for s, e in CROSSED.findall(stem)}
    bare = " ".join(TAGS.sub(" ", stem).replace("_", " ").split())
    found = found or {(0, f"{k.upper().replace('OAD', 'OVA')} {int(n)}") for k, n in EXTRA_EPISODE.findall(bare)}
    found = found or {(None, str(int(n))) for n in THROUGH.findall(bare)}
    return found.pop() if len(found) == 1 else None


def _span(numbers: list[str]) -> str:
    first, last = int(numbers[0]), int(numbers[-1])
    return str(first) if first == last else f"{first}-{last}"


def read(parts) -> Name | None:
    """``parts`` are the names from below the library folder down to the file."""
    try:
        "".join(parts).encode()
    except UnicodeEncodeError:  # a name in an unknown encoding
        return None
    *folders, file = parts
    stem, season = os.path.splitext(file)[0], None
    around = list(folders)
    while around and (_season(around[-1]) is not None or NUMBERED.search(around[-1])):
        found = _season(around.pop())
        if season is not None and found is not None:
            return None
        season = found if season is None else season
    if not around:  # a file that lies loose says nothing about its show but by its own name
        return None
    title, year = _title(around[-1])
    if not title:
        return None
    ids = tuple(sorted({(p.lower(), v.lower()) for p, v in ID.findall(around[-1])}))
    found = _episode(stem)
    if found:
        named, episode = found
        if named == 0 and not episode[0].isdigit():  # "OVA 1" of the second season is not that of the first
            named = season or 0
        if named is not None and season is not None and named != season:
            return None
        return Name(title, year, season if named is None else named, episode, ids)
    if season is None and year is not None and _is_film(stem, title):
        return Name(title, year, None, "Film", ids)
    return None


def _is_film(stem: str, title: str) -> bool:
    """The file has the title of its folder, and after it nothing but a year, marks or a version."""
    name, rest = _plain(title), re.split(r"\s-\s|[(\[{]", stem, maxsplit=1)[0]
    return _plain(rest) == name or _plain(stem.split("(")[0]) == name


def told(path) -> Told:
    """What the ``.nfo`` file of a show or a film says. One that cannot be read says nothing."""
    try:
        with open(path, "rb") as file:
            data = file.read(LARGEST + 1)
        if len(data) > LARGEST or b"<!DOCTYPE" in data or b"<!ENTITY" in data:
            return Told()
        root = ET.fromstring(data)
    except (OSError, ET.ParseError, ValueError, LookupError):
        return Told()
    ids = {
        (kind, value)
        for one in root.iter("uniqueid")
        if (kind := str(one.get("type")).lower()) in ("tvdb", "tmdb", "imdb", "anidb", "anilist", "mal")
        and re.fullmatch(r"[a-z0-9]{1,32}", value := (one.text or "").strip().lower())
    }
    words = {(one.text or "").strip().casefold() for tag in ("genre", "tag") for one in root.iter(tag)}
    kind = "anime" if "anime" in words else "animation" if "animation" in words else None
    if kind is None and any((one.text or "").strip() for one in root.iter("genre")):
        kind = "other"
    # Two numbers from one service would be a contradiction, so neither counts.
    once = [p for p, _ in ids]
    return Told(kind, tuple(sorted((p, v) for p, v in ids if once.count(p) == 1)))
