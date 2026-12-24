"""The state folder: ``state.db``, and beside it ``assets/`` for large files that never change.

Holds what an episode is, as four things that change independently:

    item        the work and episode a person means
    cut         one picture of that item
    recording   one audio stream, as it sounds in any file that carries it
    sighting    where a source (one cut with its audio streams) was seen, and until when

A *performance* is a group of recordings that a verdict says are the same spoken dub. It is worked out when asked for
and not stored, so a wrong verdict can be taken back without rewriting anything that refers to a recording.
"""

from __future__ import annotations

import contextlib
import json
import os
import pathlib
import sqlite3
import time
from dataclasses import dataclass

from .migrations import MIGRATIONS
from .observe import Observation

NEAR = 100  # milliseconds; containers round times differently
MIX_END = 1000  # milliseconds; two mixes of one dub may fade out differently
ANSWERS = ("same", "other", "unknown")


class StoreError(Exception):
    pass


class Conflict(StoreError):
    """Two pieces of evidence disagree. Nothing was written; a person has to decide."""


@dataclass(frozen=True)
class Seen:
    item: int
    cut: int
    source: int
    change: str  # "new", "unchanged", "replaced", "another_place"


def _near(a, b) -> bool:
    return len(a) == len(b) and all(abs(x - y) <= NEAR for x, y in zip(a, b, strict=True))


def version(db) -> int:
    return db.execute("PRAGMA user_version").fetchone()[0]


@contextlib.contextmanager
def _writing(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        db.execute("ROLLBACK")
        raise
    db.execute("COMMIT")


def _connect(path) -> sqlite3.Connection:
    db = sqlite3.connect(path, isolation_level=None, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("PRAGMA synchronous = FULL")
    return db


def _back_up(db, folder: pathlib.Path) -> pathlib.Path:
    """A complete copy of the database, on disk under its final name only once it is whole."""
    name = f"before-change-from-{version(db)}-{time.time_ns()}.db"
    part = folder / (name + ".partial")
    copy = sqlite3.connect(part)
    try:
        db.backup(copy)
        if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise StoreError("the copy of the database is damaged, so nothing was changed")
    finally:
        copy.close()
    with open(part, "rb+") as f:
        os.fsync(f.fileno())
    os.replace(part, folder / name)
    return folder / name


def migrate(db, folder: pathlib.Path, target: int | None = None, migrations=MIGRATIONS) -> None:
    """Moves the database to ``target``, up or down, one whole step at a time.

    A step and its version number land together or not at all. A database that holds anything is copied first."""
    target = len(migrations) if target is None else target
    if not 0 <= target <= len(migrations):
        raise StoreError("there is no such version of the database")
    if version(db) > len(migrations):
        raise StoreError("a newer Captionarr wrote this database; nothing was changed")
    if version(db) not in (0, target):
        _back_up(db, folder)
    while (now := version(db)) != target:
        up = now < target
        after = now + 1 if up else now - 1
        with _writing(db):
            if version(db) != now:  # another process was first
                continue
            for statement in migrations[min(now, after)][0 if up else 1]:
                db.execute(statement)
            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise StoreError("the change would leave a record without its parent")
            db.execute(f"PRAGMA user_version = {after}")


class Store:
    def __init__(self, folder):
        self.folder = pathlib.Path(folder).resolve()
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / "assets").mkdir(exist_ok=True)
        self.db = _connect(self.folder / "state.db")
        try:
            migrate(self.db, self.folder)
            self.db.execute("PRAGMA journal_mode = WAL")
        except BaseException:
            self.db.close()
            raise

    def close(self) -> None:
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _all(self, sql: str, *values) -> list:
        return self.db.execute(sql, values).fetchall()

    def _one(self, sql: str, *values):
        return self.db.execute(sql, values).fetchone()

    def _add(self, sql: str, *values) -> int:
        return self.db.execute(sql, values).lastrowid

    @contextlib.contextmanager
    def reading(self):
        """Several questions about one moment, during which this connection cannot write."""
        self.db.execute("PRAGMA query_only = ON")
        try:
            self.db.execute("BEGIN")
            try:
                yield
            finally:
                self.db.execute("ROLLBACK")
        finally:
            self.db.execute("PRAGMA query_only = OFF")

    # --- items ------------------------------------------------------------------------------------------------------

    def add_item(self, work=None, season=None, episode=None, external: dict | None = None) -> int:
        """The item with one of these external IDs, or a new one. IDs that belong to two items are a conflict."""
        external = external or {}
        with _writing(self.db):
            known = {
                row["item"]
                for pair in external.items()
                for row in self._all("SELECT item FROM external_id WHERE provider = ? AND value = ?", *pair)
            }
            if len(known) > 1:
                raise Conflict("these external IDs belong to different items")
            sql = "INSERT INTO item (work, season, episode, created) VALUES (?, ?, ?, ?)"
            item = known.pop() if known else self._add(sql, work, season, episode, time.time())
            for provider, value in external.items():
                self._add(
                    "INSERT OR IGNORE INTO external_id (provider, value, item) VALUES (?, ?, ?)", provider, value, item
                )
                if not self._one(
                    "SELECT 1 FROM external_id WHERE provider = ? AND value = ? AND item = ?", provider, value, item
                ):
                    raise Conflict("this item already has another ID from that provider")
            return item

    # --- files ------------------------------------------------------------------------------------------------------

    def _tracks(self, source: int) -> list:
        return self._all(
            "SELECT t.*, r.fingerprint FROM track t JOIN recording r ON r.id = t.recording"
            " WHERE t.source = ? ORDER BY t.position",
            source,
        )

    def _source(self, cut: int, seen: Observation) -> int | None:
        """The source of this cut with exactly these audio streams, in this order and at these times."""
        rows = self._all("SELECT id FROM source WHERE cut = ? ORDER BY id", cut)
        return next((row["id"] for row in rows if self._carries(row["id"], seen)), None)

    def _carries(self, source: int, seen: Observation) -> bool:
        old = self._tracks(source)
        return len(old) == len(seen.audio) and all(
            a["fingerprint"] == b.fingerprint
            and a["language"] == b.language
            and _near([a["offset"] * 1000], [(b.start - seen.picture.start) * 1000])
            and _near(json.loads(a["marks"]), b.marks)
            for a, b in zip(old, seen.audio, strict=True)
        )

    def is_source(self, source: int, seen: Observation) -> bool:
        """Whether ``seen`` is this recorded source: the same picture, and the same audio streams in the same order."""
        cut = self._one("SELECT fingerprint, marks FROM cut WHERE id = ?", self.cut_of(source))
        picture = cut["fingerprint"] == seen.picture.fingerprint and _near(json.loads(cut["marks"]), seen.picture.marks)
        return picture and self._carries(source, seen)

    def record(self, path, seen: Observation, item: int | None = None) -> Seen:
        """Notes that ``path`` holds this video now.

        What was seen decides, and the path only fills a gap: a known picture keeps its item wherever it is, and an
        unknown one belongs to ``item``, or to whatever was at this path before, or else to a new item."""
        place, now = os.fsencode(os.path.abspath(path)), time.time()
        with _writing(self.db):
            here = self._one(
                "SELECT s.id, s.source, c.item FROM sighting s JOIN source o ON o.id = s.source"
                " JOIN cut c ON c.id = o.cut WHERE s.path = ? AND s.until IS NULL",
                place,
            )
            if item is not None and not self._one("SELECT 1 FROM item WHERE id = ?", item):
                raise StoreError("there is no such item")
            picture = seen.picture.fingerprint
            cuts = self._all("SELECT id, item, marks FROM cut WHERE fingerprint = ? ORDER BY id", picture)
            if cuts:  # one picture never belongs to two items
                if item not in (None, cuts[0]["item"]):
                    raise Conflict("this picture already belongs to another item")
                item = cuts[0]["item"]
            elif item is None:
                item = here["item"] if here else self._add("INSERT INTO item (created) VALUES (?)", now)

            cut = next((c["id"] for c in cuts if _near(json.loads(c["marks"]), seen.picture.marks)), None)
            if cut is None:
                cut = self._add(
                    "INSERT INTO cut (item, fingerprint, marks, created) VALUES (?, ?, ?, ?)",
                    *(item, picture, json.dumps(seen.picture.marks), now),
                )
            source = known = self._source(cut, seen)
            if source is None:
                source = self._add("INSERT INTO source (cut, created) VALUES (?, ?)", cut, now)
                for a in seen.audio:
                    self._add(
                        "INSERT INTO track (source, position, recording, language, offset, marks)"
                        " VALUES (?, ?, ?, ?, ?, ?)",
                        *(source, a.position, self._recording(item, a, now), a.language),
                        *(a.start - seen.picture.start, json.dumps(a.marks)),
                    )

            if here and here["source"] == source:
                return Seen(item, cut, source, "unchanged")
            if here:
                self.db.execute("UPDATE sighting SET until = ? WHERE id = ?", (now, here["id"]))
            change = "replaced" if here else "new" if known is None else "another_place"
            self._add("INSERT INTO sighting (path, source, since) VALUES (?, ?, ?)", place, source, now)
            return Seen(item, cut, source, change)

    def _recording(self, item: int, audio, now: float) -> int:
        old = self._one("SELECT id FROM recording WHERE item = ? AND fingerprint = ?", item, audio.fingerprint)
        sql = "INSERT INTO recording (item, fingerprint, channels, created) VALUES (?, ?, ?, ?)"
        return old["id"] if old else self._add(sql, item, audio.fingerprint, audio.channels, now)

    def gone(self, path) -> None:
        """Notes that nothing is at ``path`` any more. The history stays."""
        place = os.fsencode(os.path.abspath(path))
        with _writing(self.db):
            self.db.execute("UPDATE sighting SET until = ? WHERE path = ? AND until IS NULL", (time.time(), place))

    def places(self, item: int, past: bool = False) -> list[str]:
        """Where this item is now or, with ``past``, everywhere it was ever seen."""
        rows = self._all(
            "SELECT DISTINCT s.path FROM sighting s JOIN source o ON o.id = s.source JOIN cut c ON c.id = o.cut"
            " WHERE c.item = ? AND (s.until IS NULL OR ?) ORDER BY s.path",
            *(item, past),
        )
        return [os.fsdecode(r["path"]) for r in rows]

    # --- performances -----------------------------------------------------------------------------------------------

    def recordings(self, source: int) -> list[int]:
        """The recording in each audio stream of a source, by position."""
        return [t["recording"] for t in self._tracks(source)]

    def cut_of(self, source: int) -> int:
        row = self._one("SELECT cut FROM source WHERE id = ?", source)
        if not row:
            raise StoreError("there is no such source")
        return row["cut"]

    def fits(self, source: int, position: int, other_source: int, other_position: int) -> str:
        """Whether words heard in one audio stream, and their times, hold for another: ``same``, ``other`` or
        ``unknown``.

        The same dub is not enough: a gap in the sound or another start moves the times. ``unknown`` only ever means that
        the dubs have no verdict yet, so an answer always ends the question."""
        a, b = self._track(source, position), self._track(other_source, other_position)
        start = _near([a["offset"] * 1000], [b["offset"] * 1000])
        mine, theirs = json.loads(a["marks"]), json.loads(b["marks"])
        if a["recording"] == b["recording"]:  # also under a picture that was encoded again
            return "same" if start and _near(mine, theirs) else "other"
        if self.cut_of(source) != self.cut_of(other_source):
            return "other"
        performance = self.compare(a["recording"], b["recording"])
        if performance != "same":
            return performance
        # Another mix has other packets, so only its start and end can be compared.
        return "same" if start and abs(mine[-1] - theirs[-1]) <= MIX_END else "other"

    def _track(self, source: int, position: int):
        row = self._one("SELECT * FROM track WHERE source = ? AND position = ?", source, position)
        if not row:
            raise StoreError("there is no such audio stream")
        return row

    def _verdicts(self, item: int) -> dict[tuple[int, int], str]:
        """The newest answer for every pair that has one."""
        rows = self._all(
            "SELECT v.a, v.b, v.answer FROM verdict v JOIN recording r ON r.id = v.a WHERE r.item = ? ORDER BY v.id",
            item,
        )
        return {(r["a"], r["b"]): r["answer"] for r in rows}

    @staticmethod
    def _group(start: int, verdicts: dict) -> set[int]:
        group, todo = {start}, [start]
        while todo:
            at = todo.pop()
            for pair, answer in verdicts.items():
                if answer == "same" and at in pair:
                    todo += set(pair) - group
                    group |= set(pair)
        return group

    def _item_of(self, recording: int) -> int:
        row = self._one("SELECT item FROM recording WHERE id = ?", recording)
        if not row:
            raise StoreError("there is no such recording")
        return row["item"]

    def performance(self, recording: int) -> int:
        """One number for the spoken dub: its oldest recording. Keep the recording, and ask again when comparing."""
        return min(self._group(recording, self._verdicts(self._item_of(recording))))

    def compare(self, a: int, b: int) -> str:
        """``same``, ``other`` or ``unknown``. Two recordings are never taken for one performance without a verdict."""
        item = self._item_of(a)
        if item != self._item_of(b):
            return "other"
        verdicts = self._verdicts(item)
        one, two = self._group(a, verdicts), self._group(b, verdicts)
        if b in one:
            return "same"
        if self._apart(one, two, verdicts):
            return "other"
        mine, theirs = self._languages(one), self._languages(two)
        return "other" if mine and theirs and not mine & theirs else "unknown"

    @staticmethod
    def _apart(one: set, two: set, verdicts: dict) -> bool:
        return any(
            answer == "other" and ((a in one and b in two) or (a in two and b in one))
            for (a, b), answer in verdicts.items()
        )

    def _languages(self, group: set[int]) -> set[str]:
        """Every language a file gave these recordings, or nothing if one of them was ever left without."""
        marks = ",".join("?" * len(group))
        tags = {r["language"] for r in self._all(f"SELECT language FROM track WHERE recording IN ({marks})", *group)}
        return set() if None in tags else tags

    def answer(
        self, a: int, b: int, answer: str, by: str, evidence: str | None = None, *, if_open: bool = False
    ) -> None:
        """Keeps a verdict on two recordings. A newer one replaces it, and ``unknown`` takes it back.

        With ``if_open`` nothing is written if the pair ever got a verdict, or if others decide it by now."""
        if answer not in ANSWERS or not by:
            raise StoreError("a verdict needs an answer and who gave it")
        a, b = sorted((a, b))
        with _writing(self.db):
            item = self._item_of(a)
            if a == b or item != self._item_of(b):
                raise StoreError("a verdict compares two recordings of one item")
            if if_open and (self.answered(a, b) or self.compare(a, b) != "unknown"):
                return
            others = {pair: v for pair, v in self._verdicts(item).items() if pair != (a, b)}
            one, two = self._group(a, others), self._group(b, others)
            if (answer == "same" and self._apart(one, two, others)) or (answer == "other" and b in one):
                raise Conflict("this contradicts an earlier verdict; take that one back first")
            self._add(
                "INSERT INTO verdict (a, b, answer, given_by, evidence, created) VALUES (?, ?, ?, ?, ?, ?)",
                *(a, b, answer, by, evidence, time.time()),
            )

    def answered(self, a: int, b: int) -> bool:
        """Whether anybody ever gave a verdict on exactly these two, also one that was taken back."""
        return self._one("SELECT 1 FROM verdict WHERE a = ? AND b = ?", *sorted((a, b))) is not None

    # --- which dub is wanted ----------------------------------------------------------------------------------------

    def choose(self, item: int, recording: int, by: str) -> None:
        """The dub this item gets subtitles for. It names what is heard, so it outlives a move or a new file."""
        with _writing(self.db):
            if self._item_of(recording) != item:
                raise StoreError("this recording belongs to another item")
            self._add(
                "INSERT INTO choice (item, recording, given_by, created) VALUES (?, ?, ?, ?)",
                *(item, recording, by, time.time()),
            )

    def _choice(self, source: int):
        return self._one(
            "SELECT h.recording FROM choice h JOIN cut c ON c.item = h.item JOIN source s ON s.cut = c.id"
            " WHERE s.id = ? ORDER BY h.id DESC LIMIT 1",
            source,
        )

    def has_choice(self, source: int) -> bool:
        """Whether a dub was chosen for this item, also when this file does not carry it."""
        return self._choice(source) is not None

    def chosen(self, source: int) -> list[int]:
        """Positions of the audio streams that carry the chosen dub. Empty if none does, or if it is not known."""
        row = self._choice(source)
        if not row:
            return []
        return [n for n, r in enumerate(self.recordings(source)) if self.compare(row["recording"], r) == "same"]
