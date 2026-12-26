"""Shows what Captionarr would make of the names in a library, before it opens a single video.

    python3 -B tools/preview_library.py --anime /media/anime --mixed /media/films --names preview.txt

It lists the folders and looks at names, sizes and dates. No video and no subtitle is opened, nothing in the folders
changes, and nothing is sent anywhere. ``.nfo`` files are read only with ``--nfo``.

What it prints holds no names, so it can be shown to others. Names that were not understood appear as shapes, in which
every word is "a" and every number is "0". ``--names`` writes the shows and episodes as they were understood into a file
for the owner alone, to be compared with what is really there.
"""

from __future__ import annotations

import argparse
import collections
import os
import pathlib
import re
import sys
import tempfile
import time
import unicodedata

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from captionarr import library, naming  # noqa: E402
from captionarr.store import Store, StoreError  # noqa: E402

SHAPES = 25
CLEAR = "clear"  # nothing stands in the way of reading it
WORDS = {
    CLEAR: "understood, would be read next",
    "extra": "left out: extras, trailers and samples",
    "not_anime": "left out: the .nfo file names other genres",
    "is_it_anime": "asks whether the show is anime",
    "which_episode": "asks which episode it is",
    "which_show": "asks which show it is, because the numbers contradict each other",
}


def shape(path: str) -> str:
    """The form of a name without its words and numbers. What cannot be shown, such as a broken letter, is "?"."""
    kinds = ((c, unicodedata.category(c)[0]) for c in unicodedata.normalize("NFD", path))
    path = "".join("?" if kind == "C" else c for c, kind in kinds if kind != "M")  # an accent is no sign of its own
    return re.sub(r"[^\W\d_]+(?:['’][^\W\d_]+)*", "a", re.sub(r"\d+", "0", path))


def understood(folders, nfo: bool) -> dict:
    """Notes the folders in a store that is thrown away at once, as the first sweep of an installation would."""
    told = naming.told if nfo else lambda path: naming.Told()
    with tempfile.TemporaryDirectory() as state, Store(state) as store:
        for folder, kind in folders:
            library.add(store, folder, kind)
        started = time.monotonic()
        swept = library.sweep(store, 0.0, told)
        took = time.monotonic() - started
        # The sweep was at 0, so by now every file has settled and none is told to be still copying.
        why = {f.path: f.reason for f in library.files(store, library.SETTLED)}
        rows = store.db.execute(
            "SELECT f.path, f.show, f.season, f.episode, s.title, s.year, r.path AS top FROM file f"
            " JOIN root r ON r.id = f.root LEFT JOIN show s ON s.id = f.show ORDER BY f.path"
        ).fetchall()
        videos = []
        for row in rows:
            path = os.fsdecode(row["path"])
            reason = why[path]
            videos.append(
                {**dict(row), "path": path, "below": os.path.relpath(path, os.fsdecode(row["top"])),
                 "reason": CLEAR if reason == "not_read" else reason}
            )  # fmt: skip
        return {"videos": videos, "took": took, "away": len(swept.away), "closed": swept.closed}


def _kind(video) -> str:
    if video["season"] is None:
        return "films" if video["episode"] == "Film" else "episodes without a season"
    if not video["episode"][0].isdigit():
        return "OVAs, ONAs and specials by name"
    return "specials" if video["season"] == 0 else "episodes"


def _places(videos) -> dict:
    places = collections.defaultdict(list)
    for video in videos:
        if video["show"]:
            places[video["show"], video["season"], video["episode"]].append(video)
    return places


def summary(found: dict) -> str:
    """Counts and shapes, and never a name."""
    videos, out = found["videos"], []
    named = [v for v in videos if v["show"]]
    shows = len({v["show"] for v in named})
    out.append(f"{len(videos)} videos in {found['took']:.1f} seconds, {shows} shows and films")
    if found["away"]:
        out.append(f"{found['away']} library folders cannot be read")
    if found["closed"]:
        out.append(f"{found['closed']} folders within them cannot be read, so their videos are missing here")
    out.append("")
    reasons = collections.Counter(v["reason"] for v in videos)
    out += [f"{n:7}  {WORDS[reason]}" for reason, n in reasons.most_common()]
    out.append("")
    out += [f"{n:7}  {kind}" for kind, n in collections.Counter(map(_kind, named)).most_common()]
    twice = sum(len(p) > 1 for p in _places(videos).values())
    if twice:
        out.append(f"{twice:7}  episodes or films with more than one file")
    shapes = collections.Counter(shape(v["below"]) for v in videos if v["reason"] == "which_episode")
    if shapes:
        out += ["", "Names that were not understood, as shapes:"]
        out += [f"{n:7}  {s}" for s, n in shapes.most_common(SHAPES)]
        if len(shapes) > SHAPES:
            out.append(f"         and {len(shapes) - SHAPES} more shapes")
    return "\n".join(out)


def _runs(episodes) -> str:
    """ "1-12, 14, OVA 1", so that a gap is seen at once."""
    numbers, others = sorted({int(e) for e in episodes if e.isdigit()}), sorted(e for e in episodes if not e.isdigit())
    runs = []
    for n in numbers:
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    return ", ".join([str(a) if a == b else f"{a} to {b}" for a, b in runs] + others)


def names(found: dict) -> str:
    """Every show with its episodes as they were understood, and every video that asks or is left out."""
    shows = collections.defaultdict(lambda: collections.defaultdict(set))
    out = ["Private: this file names your library.", ""]
    for video in found["videos"]:
        if video["show"]:
            title = video["title"] + (f" ({video['year']})" if video["year"] else "")
            shows[title.casefold(), title, video["show"]][video["season"]].add(video["episode"])
    for (_, title, _), seasons in sorted(shows.items()):
        out.append(title)
        for season, episodes in sorted(seasons.items(), key=lambda s: (s[0] is None, s[0] or 0)):
            where = "No season" if season is None else "Specials" if season == 0 else f"Season {season}"
            out.append(f"    {where}: {_runs(episodes)}")
    twice = [p for p in _places(found["videos"]).values() if len(p) > 1]
    if twice:
        out += ["", "More than one file for one episode or film:"]
        for videos in twice:
            out += [f"    {v['below']}" for v in videos] + [""]
    for reason, words in WORDS.items():
        paths = [v["below"] for v in found["videos"] if v["reason"] == reason]
        if paths and reason != CLEAR:
            out += ["", f"{words[0].upper()}{words[1:]}:", *(f"    {p}" for p in paths)]
    return "\n".join(out) + "\n"


def _place(path: str, folders) -> str:
    """Where the names go. Asked before the sweep, which can take long."""
    place = os.path.realpath(path)
    if any(os.path.commonpath([os.path.realpath(f), place]) == os.path.realpath(f) for f, _ in folders):
        raise StoreError("the file with the names must not lie in a library folder")
    if os.path.lexists(place):
        raise StoreError("the file for the names exists already")
    if not os.path.isdir(os.path.dirname(place)):
        raise StoreError("there is no folder for the file with the names")
    return place


def _write(place: str, text: str) -> None:
    try:
        with open(os.open(place, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
            file.write(text.encode("utf-8", "backslashreplace"))
    except FileExistsError:
        raise StoreError("the file for the names exists already") from None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--anime", action="append", default=[], metavar="FOLDER", help="holds only anime")
    parser.add_argument("--mixed", action="append", default=[], metavar="FOLDER", help="holds other films or shows too")
    parser.add_argument("--nfo", action="store_true", help="also read the .nfo files beside the shows")
    parser.add_argument("--names", metavar="FILE", help="write what was understood into this new, private file")
    args = parser.parse_args(argv)
    folders = [(f, "anime") for f in args.anime] + [(f, "mixed") for f in args.mixed]
    if not folders:
        parser.error("name at least one folder with --anime or --mixed")
    try:
        place = args.names and _place(args.names, folders)
        found = understood(folders, args.nfo)
        shown = sys.stdout.encoding or "utf-8"  # not every terminal knows every sign
        print(summary(found).encode(shown, "backslashreplace").decode(shown))
        if place:
            _write(place, names(found))
    except (StoreError, OSError) as error:
        print(f"Stopped: {error.strerror if isinstance(error, OSError) else error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
