"""Finds the videos of the operator's folders and says for each why it gets a subtitle, waits, is left out or asks.

    add      a folder to look through: only anime, or mixed
    sweep    lists the folders. Cheap, and it finds what no event told
    arrived  the same for one file, when somebody says that it is there
    look     reads one video to its end: which episode it is, which dub, and whether it has official captions
    choose   what a person answers, for a show or for one episode
    files    every video with its state and the reason, worked out from what is noted

Nothing is ever changed in a media folder, and nothing here starts work. A name never decides that a show of a mixed
folder is anime, and a folder that is not there never means that its videos are gone.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import stat
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from . import captions, naming, selection
from .observe import Unusable, observe
from .store import Store, StoreError, _writing

SETTLED = 60.0  # seconds for which a file has to look the same. The clock of a network drive is not asked
KINDS = ("anime", "mixed")
# "belongs": it is wanted here. "on": also if it has official captions. "off": leave it out. "open" takes it back.
ANSWERS = ("belongs", "on", "off", "open")
OFFICIAL = ("official_captions", "captions_beside", "captions_doubtful")
SKIPPED_FOLDERS = ("@eadir", "#recycle", "$recycle.bin", "lost+found", "system volume information")
WAITS_FOR = ("incomplete_video",)  # may still become whole


@dataclass(frozen=True)
class File:
    """``state`` is "ready", "waiting", "skipped", "asks" or "held", and ``reason`` a fixed word."""

    path: str = field(repr=False)
    show: int | None
    item: int | None
    state: str
    reason: str


@dataclass(frozen=True)
class Swept:
    videos: int
    away: tuple[int, ...]  # library folders that are not there now. Nothing about them was changed
    closed: int = 0  # folders within the others that cannot be read


@dataclass(frozen=True)
class _Found:
    path: bytes
    root: int
    size: int
    changed: int
    beside: str
    extra: bool
    name: naming.Name | None
    told: naming.Told


# --- folders --------------------------------------------------------------------------------------------------------


def add(store: Store, folder, kind: str) -> int:
    if kind not in KINDS:
        raise StoreError("a library folder is anime or mixed")
    path = os.path.realpath(folder)
    if not os.path.isdir(path):
        raise StoreError("there is no such folder")
    with _writing(store.db):
        for row in store.db.execute("SELECT id, path FROM root"):
            other = os.fsdecode(row["path"])
            if os.path.commonpath([other, path]) in (other, path):
                raise StoreError("this folder is a library folder already, or one lies within the other")
        return store.db.execute(
            "INSERT INTO root (path, kind, created) VALUES (?, ?, ?)", (os.fsencode(path), kind, time.time())
        ).lastrowid


def _files_below(top: str) -> tuple[dict[str, list[os.DirEntry]], list[str]]:
    """The entries of every folder, and the folders that could not be read. Links to folders are not followed."""
    found, failed, todo = {}, [], [top]
    while todo:
        folder = todo.pop()
        try:
            with os.scandir(folder) as entries:
                here = sorted(entries, key=lambda e: e.name)
            below = [e for e in here if e.is_dir(follow_symlinks=False)]
        except OSError:
            failed.append(folder)
            continue
        found[folder] = [e for e in here if e not in below]
        todo += [e.path for e in below if e.name.casefold() not in SKIPPED_FOLDERS and e.name[0] != "."]
    return found, failed


def _told(top: str, path: str, known: dict, read) -> naming.Told:
    """What the nearest ``.nfo`` file of the show or film says, up to the library folder."""
    stem = os.path.splitext(path)[0] + ".nfo"
    folder, places = os.path.dirname(path), [stem]
    while len(folder) > len(top):
        places += [os.path.join(folder, "tvshow.nfo"), os.path.join(folder, "movie.nfo")]
        folder = os.path.dirname(folder)
    said = []
    for place in places:
        if place not in known:
            known[place] = read(place)
        said.append(known[place])
    # The file of an episode has numbers of its own, which are not those of the show.
    shows = said[1:]
    film = said[0] if not any(s != naming.Told() for s in shows) else naming.Told()
    kind = next((s.kind for s in [*shows, film] if s.kind), None)
    return naming.Told(kind, next((s.ids for s in shows if s.ids), ()))


def _gather(root, entries, known: dict, ours: set[bytes], told=naming.told) -> list[_Found]:
    top, found = os.fsdecode(root["path"]), []
    texts = captions.TEXT_FILES + captions.PICTURE_FILES
    for entry in entries:
        if os.path.splitext(entry.name)[1].lower() not in naming.VIDEOS or entry.name[0] == ".":
            continue
        try:
            seen = entry.stat()
            if not stat.S_ISREG(seen.st_mode):
                continue
            stem = os.path.splitext(entry.name)[0]
            beside = [
                (e.name, s.st_size, s.st_mtime_ns)
                for e in entries
                if e.name.startswith(stem + ".") and os.path.splitext(e.name)[1].lower() in texts
                if os.fsencode(e.path) not in ours
                for s in [e.stat()]
            ]
        except OSError:  # it went away just now, so the next sweep sees
            continue
        parts = os.path.relpath(entry.path, top).split(os.sep)
        digest = hashlib.sha256(repr(beside).encode("utf-8", "surrogateescape")).hexdigest() if beside else ""
        found.append(
            _Found(
                *(os.fsencode(entry.path), root["id"], seen.st_size, seen.st_mtime_ns, digest),
                *(naming.is_extra(parts), naming.read(parts), _told(top, entry.path, known, told)),
            )
        )
    return found


def _ours(store: Store) -> set[bytes]:
    """Where Captionarr itself put a subtitle. One of those beside a video is nothing new about it."""
    return {os.fsencode(row["destination"]) for row in store.db.execute("SELECT DISTINCT destination FROM delivery")}


def sweep(store: Store, now: float | None = None, told=naming.told) -> Swept:
    """Notes every video of every library folder, and which ones are gone. All that is slow comes before writing.

    ``told`` reads a ``.nfo`` file, which is all that a sweep ever opens."""
    now, away, total, closed = time.time() if now is None else now, [], 0, 0
    for root in store.db.execute("SELECT * FROM root ORDER BY id").fetchall():
        top, known = os.fsdecode(root["path"]), {}
        folders, failed = _files_below(top)
        noted = {row["path"] for row in store.db.execute("SELECT path FROM file WHERE root = ?", (root["id"],))}
        if top in failed or (noted and not _filled(top)):
            away.append(root["id"])
            continue
        ours = _ours(store)
        found = [f for entries in folders.values() for f in _gather(root, entries, known, ours, told)]
        lost = [
            path
            for path in noted - {f.path for f in found}
            if not any(os.fsdecode(path).startswith(folder + os.sep) for folder in failed) and _left(store, path)
        ]
        shows = {}  # every show is looked for once
        with _writing(store.db):
            for one in found:
                _note(store, one, now, shows)
            for path in lost:
                store.db.execute("DELETE FROM file WHERE path = ?", (path,))
        for path in lost:
            store.gone(os.fsdecode(path))
        if lost:  # a file that disagreed with one of them is read once more
            with _writing(store.db):
                sql = "UPDATE file SET item = NULL, state = NULL, reason = NULL WHERE reason = 'other_episode'"
                store.db.execute(sql)
        total += len(found)
        closed += len(failed)
    return Swept(total, tuple(away), closed)


def arrived(store: Store, path, now: float | None = None) -> bool:
    """Notes one video that somebody told about. False if it is not in a library folder, or no video. Being told twice
    changes nothing, and not being told is made up for by :func:`sweep`."""
    path = os.path.join(os.path.realpath(os.path.dirname(os.path.abspath(path))), os.path.basename(path))
    for root in store.db.execute("SELECT * FROM root").fetchall():
        top = os.fsdecode(root["path"])
        parts = os.path.relpath(path, top).split(os.sep)
        if parts[0] == os.pardir or any(p[0] == "." or p.casefold() in SKIPPED_FOLDERS for p in parts[:-1]):
            continue
        try:
            with os.scandir(os.path.dirname(path)) as entries:
                here = [e for e in entries if not e.is_dir(follow_symlinks=False)]
        except OSError:
            return False
        found = [f for f in _gather(root, here, {}, _ours(store)) if f.path == os.fsencode(path)]
        with _writing(store.db):
            for one in found:
                _note(store, one, time.time() if now is None else now, {})
        return bool(found)
    return False


def _left(store: Store, path: bytes) -> bool:
    """Whether the file is gone, and not only the drive it was on. Outside the library folders nobody can tell."""
    if os.path.lexists(path):
        return False
    for row in store.db.execute("SELECT path FROM root").fetchall():
        if path.startswith(row["path"] + b"/"):
            return _filled(os.fsdecode(row["path"]))
    return False


def _filled(top: str) -> bool:
    """Whether anything is in a library folder. An unmounted drive leaves an empty one, or one with a hidden mark."""
    with contextlib.suppress(OSError), os.scandir(top) as entries:
        return any(e.name[0] != "." and e.name.casefold() not in SKIPPED_FOLDERS for e in entries)
    return False


def _show(store: Store, found: _Found, now: float) -> int | None:
    """The show with one of these numbers, or else with this name and year. ``None`` if that would be two shows."""
    db, name, ids = store.db, found.name, dict(found.told.ids) | dict(found.name.ids)
    if len(dict(name.ids)) != len(name.ids):  # two numbers of one service
        return None
    if any(dict(found.told.ids).get(p, v) != v for p, v in found.name.ids):  # the folder says one, the file another
        return None
    known = {
        row["show"]
        for pair in ids.items()
        for row in db.execute("SELECT show FROM show_id WHERE provider = ? AND value = ?", pair)
    }
    if not known:
        for row in db.execute("SELECT id, title FROM show WHERE year IS ?", (name.year,)).fetchall():
            theirs = dict(db.execute("SELECT provider, value FROM show_id WHERE show = ?", (row["id"],)).fetchall())
            if row["title"].casefold() == name.show.casefold() and all(theirs.get(p, v) == v for p, v in ids.items()):
                known.add(row["id"])
    if len(known) > 1:
        return None
    if known:
        show = known.pop()
        theirs = dict(db.execute("SELECT provider, value FROM show_id WHERE show = ?", (show,)).fetchall())
        if any(theirs.get(p, v) != v for p, v in ids.items()):  # it has another number of this service
            return None
    else:
        sql = "INSERT INTO show (title, year, created) VALUES (?, ?, ?)"
        show = db.execute(sql, (name.show, name.year, now)).lastrowid
    for pair in ids.items():
        db.execute("INSERT OR IGNORE INTO show_id (provider, value, show) VALUES (?, ?, ?)", (*pair, show))
    return show


def _note(store: Store, one: _Found, now: float, shows: dict) -> None:
    show = None
    if not one.extra and one.name:
        key = (one.name.show, one.name.year, one.name.ids, one.told.ids)
        if key not in shows:
            shows[key] = _show(store, one, now)
        show = shows[key]
    season, episode = (one.name.season, one.name.episode) if show else (None, None)
    row = store.db.execute("SELECT * FROM file WHERE path = ?", (one.path,)).fetchone()
    same = row and (row["size"], row["changed"]) == (one.size, one.changed)
    # What was read stays only as long as the video, its name and the subtitles beside it do.
    kept = same and (row["beside"], row["show"], row["season"], row["episode"]) == (one.beside, show, season, episode)
    unclear = "extra" if one.extra else "which_episode" if one.name is None else "which_show" if show is None else None
    store.db.execute(
        "INSERT OR REPLACE INTO file (path, root, size, changed, beside, since, unclear, show, season, episode, kind,"
        " item, state, reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            *(one.path, one.root, one.size, one.changed, one.beside, row["since"] if same else now, unclear),
            *(show, season, episode, one.told.kind),
            *((row["item"], row["state"], row["reason"]) if kept else (None, None, None)),
        ),
    )


# --- what a person answers ------------------------------------------------------------------------------------------


def choose(store: Store, answer: str, by: str, *, show: int | None = None, item: int | None = None) -> None:
    """The newest answer counts. One for an episode wins over that of its show, which also covers later episodes."""
    if answer not in ANSWERS or not by or (show is None) == (item is None):
        raise StoreError("an answer is for one show or one episode, and says who gave it")
    with _writing(store.db):
        table, number = ("show", show) if item is None else ("item", item)
        if not store.db.execute(f"SELECT 1 FROM {table} WHERE id = ?", (number,)).fetchone():
            raise StoreError(f"there is no such {table}")
        _answer(store, answer, by, show, item)


def _answer(store, answer, by, show, item) -> None:
    sql = "INSERT INTO wanted (show, item, answer, given_by, created) VALUES (?, ?, ?, ?, ?)"
    store.db.execute(sql, (show, item, answer, by, time.time()))


def _answers(store: Store, of: str) -> dict[int, str]:
    rows = store.db.execute(f"SELECT {of}, answer FROM wanted WHERE {of} IS NOT NULL ORDER BY id")
    newest = {number: answer for number, answer in rows}
    return {number: answer for number, answer in newest.items() if answer != "open"}


# --- why ------------------------------------------------------------------------------------------------------------


def _why(row, root_kind: str, answer: str | None, now: float) -> tuple[str, str]:
    """The state of a file and the reason, from what is noted. The first thing that decides wins."""
    if row["unclear"]:
        return ("skipped", "extra") if row["unclear"] == "extra" else ("asks", row["unclear"])
    if answer == "off":
        return "skipped", "chosen"
    if answer is None and root_kind == "mixed" and row["kind"] != "anime":
        return ("skipped", "not_anime") if row["kind"] == "other" else ("asks", "is_it_anime")
    if now - row["since"] < SETTLED:
        return "waiting", "still_copying"
    if row["state"] is None:
        return "waiting", "not_read"
    if answer == "on" and row["reason"] in OFFICIAL:
        return "ready", "chosen"
    return row["state"], row["reason"]


def files(store: Store, now: float | None = None) -> tuple[File, ...]:
    """Every video of the library folders. Only looks at what is noted."""
    now = time.time() if now is None else now
    with store.reading():
        shows, items = _answers(store, "show"), _answers(store, "item")
        rows = store.db.execute(
            "SELECT f.*, r.kind AS root_kind, coalesce(f.item, i.id) AS known FROM file f JOIN root r ON r.id = f.root"
            " LEFT JOIN item i ON i.show = f.show AND i.season IS f.season AND i.episode = f.episode ORDER BY f.path"
        ).fetchall()
        return tuple(
            File(os.fsdecode(row["path"]), row["show"], row["known"],
                 *_why(row, row["root_kind"], items.get(row["known"], shows.get(row["show"])), now))
            for row in rows
        )  # fmt: skip


# --- one video ------------------------------------------------------------------------------------------------------

# Words heard in these spans of one audio stream, or None if nobody can listen.
Hear = Callable[..., "list | None"]


def look(store: Store, path, hear: Hear | None = None, now: float | None = None, again: bool = False) -> File:
    """Reads one video that waits to be read, or ``again`` one that was. Every other one is left as it is.

    ``hear(source, position, path, seen, spans)`` is only called if there is a text to compare with."""
    path = os.path.abspath(path)
    before = _file(store, path, now)
    place = os.fsencode(path)
    row = store.db.execute("SELECT * FROM file WHERE path = ?", (place,)).fetchone()
    was_read = again and row["state"] is not None and (before.state, before.reason) == (row["state"], row["reason"])
    if before.reason != "not_read" and not was_read:
        return before
    item = None
    try:
        seen = observe(path)
        if (seen.state[2], seen.state[3]) != (row["size"], row["changed"]):
            raise Unusable("incomplete_video", "this is not the file that was noted")
        item, state, reason = _identify(store, path, row, seen)
        if state is None:
            source = store.record(path, seen, item).source
            state, reason = _judge(store, path, source, seen, hear)
    except Unusable as no:
        if not os.path.lexists(path):  # it says nothing about the video if the drive goes away
            return before
        state, reason = ("waiting" if no.reason in WAITS_FOR else "held"), no.reason
    with _writing(store.db):  # if the file was noted anew in the meantime, this answer is about an old one
        store.db.execute(
            "UPDATE file SET item = ?, state = ?, reason = ? WHERE path = ? AND size = ? AND changed = ? AND beside = ?"
            " AND show = ? AND season IS ? AND episode = ?",
            (item, state, reason, place, *(row[k] for k in ("size", "changed", "beside", "show", "season", "episode"))),
        )
    return _file(store, path, now)


def _file(store: Store, path: str, now: float | None) -> File:
    found = next((f for f in files(store, now) if f.path == path), None)
    if found is None:
        raise StoreError("this video is not noted in a library folder")
    return found


def _identify(store: Store, path: str, row, seen) -> tuple[int | None, str | None, str | None]:
    """The item, or the question that comes first. The picture decides over the name, unless the old file is gone:
    then the video was renamed, and the item takes the new name with it."""
    db, named = store.db, (row["show"], row["season"], row["episode"])
    with _writing(db):
        title = db.execute("SELECT title FROM show WHERE id = ?", (row["show"],)).fetchone()["title"]
        sql = "SELECT id FROM item WHERE show = ? AND season IS ? AND episode = ?"
        wanted = db.execute(sql, named).fetchone()
        cut = db.execute("SELECT item FROM cut WHERE fingerprint = ?", (seen.picture.fingerprint,)).fetchone()
        if cut is None:
            if wanted is None:
                sql = "INSERT INTO item (show, season, episode, work, created) VALUES (?, ?, ?, ?, ?)"
                return db.execute(sql, (*named, title, time.time())).lastrowid, None, None
            return wanted["id"], None, None
        if wanted and wanted["id"] == cut["item"]:
            return cut["item"], None, None
        elsewhere = [p for p in map(os.fsencode, store.places(cut["item"])) if p != os.fsencode(path)]
        old = db.execute("SELECT show FROM item WHERE id = ?", (cut["item"],)).fetchone()["show"]
        if wanted or (old is not None and not all(_left(store, p) for p in elsewhere)):
            return None, "asks", "other_episode"
        if old not in (None, row["show"]):
            _take_along(store, old, row["show"])
        sql = "UPDATE item SET show = ?, season = ?, episode = ?, work = ? WHERE id = ?"
        db.execute(sql, (*named, title, cut["item"]))
        return cut["item"], None, None


def _take_along(store: Store, old: int, new: int) -> None:
    """A show that was renamed keeps its answer. The new name is that of a renamed show if nothing is known of it."""
    sql = "SELECT 1 FROM item WHERE show = ? UNION SELECT 1 FROM wanted WHERE show = ?"
    if not store.db.execute(sql, (new, new)).fetchone() and (answer := _answers(store, "show").get(old)):
        _answer(store, answer, "renamed", new, None)


def _judge(store: Store, path: str, source: int, seen, hear: Hear | None) -> tuple[str, str]:
    chosen = selection.select(store, source, seen)
    if chosen.question:
        return "skipped" if chosen.question in ("no_audio", "no_english_audio") else "asks", chosen.question
    tracks = captions.inside(path, seen.picture.start) + captions.beside(store, path)
    spans, heard = captions.windows(seen.picture.end - seen.picture.start), None
    if hear and any(t.words and not t.generated for t in tracks):
        heard = hear(source, chosen.outputs[0].positions[0], path, seen, spans)
    found = captions.judge(heard, tracks, spans)
    return {"process": "ready", "skip": "skipped", "ask": "asks"}[found.action], found.reason
