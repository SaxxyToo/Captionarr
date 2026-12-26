"""What was done with the login and with sharing, in ``record.db`` beside ``state.db``. See decision 0014.

A line is written before the thing is done, and its result afterwards. A line without a result means that the program
ended in between, so nobody knows. Lines are only ever added. They hold no password, code, session or title. Whoever may
write the file can still change it: it helps the owner to look back and proves nothing against them.
"""

from __future__ import annotations

import contextlib
import pathlib
import sqlite3
import time
from dataclasses import dataclass

from .private import AccessError, Refused, opened

NAME = "record.db"
WHAT = ("set_up", "sign_in", "prove", "sign_out", "sign_out_everywhere", "reset", "allow", "forbid", "send")
MOST = 200  # lines in one answer
SELDOM = 60  # seconds between two lines about something that anybody can cause without end

STEPS = (
    (
        "CREATE TABLE line (id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, what TEXT NOT NULL, who TEXT,"
        " about TEXT)",
        "CREATE TABLE result (line INTEGER PRIMARY KEY REFERENCES line (id), at REAL NOT NULL, result TEXT NOT NULL)",
        *(
            f"CREATE TRIGGER {table}_{verb.lower()} BEFORE {verb} ON {table}"
            " BEGIN SELECT RAISE(ABORT, 'the record is only added to'); END"
            for table in ("line", "result")
            for verb in ("UPDATE", "DELETE")
        ),
    ),
)


@dataclass(frozen=True)
class Line:
    id: int
    at: float
    what: str  # one of WHAT
    who: str | None  # a short name of the session, which cannot be used to sign in
    about: str | None  # for sharing: with whom and for what
    result: str | None  # "done", "refused", "failed", or None if nobody knows


@dataclass(frozen=True)
class Lines:
    more: bool
    lines: tuple[Line, ...]  # newest first


class Record:
    def __init__(self, folder, clock=time.time):
        self.path = pathlib.Path(folder) / NAME
        self.clock = clock

    def _begin(self, db, what, who, about) -> int:
        if what not in WHAT:
            raise ValueError("the record does not know this")
        return db.execute(
            "INSERT INTO line (at, what, who, about) VALUES (?, ?, ?, ?)", (self.clock(), what, who, about)
        ).lastrowid

    def _end(self, db, line: int, result: str) -> None:
        db.execute("INSERT INTO result VALUES (?, ?, ?)", (line, self.clock(), result))

    @contextlib.contextmanager
    def doing(self, what: str, who: str | None = None, about: str | None = None):
        """Around the thing itself. If the line cannot be written, the thing is not done."""
        with opened(self.path, STEPS, write=True) as db:
            line = self._begin(db, what, who, about)
        result = "failed"
        try:
            yield
            result = "done"
        except Refused:
            result = "refused"
            raise
        finally:
            # It is done or not by now. Without the result the line says that nobody knows, which is true.
            with contextlib.suppress(sqlite3.Error, OSError, AccessError), opened(self.path, STEPS, write=True) as db:
                self._end(db, line, result)

    def refused(self, what: str) -> None:
        """Something was refused that anybody may try without end. One line a minute, so nobody can fill the disk."""
        with opened(self.path, STEPS, write=True) as db:
            last = db.execute("SELECT at FROM line WHERE what = ? ORDER BY id DESC LIMIT 1", (what,)).fetchone()
            if last is None or not 0 <= self.clock() - last[0] < SELDOM:
                self._end(db, self._begin(db, what, None, None), "refused")

    def read(self, before: int | None = None, limit: int = MOST, what: str | None = None) -> Lines:
        with opened(self.path, STEPS) as db:
            rows = db.execute(
                "SELECT l.id, l.at, l.what, l.who, l.about, r.result FROM line l LEFT JOIN result r ON r.line = l.id"
                " WHERE (?1 IS NULL OR l.id < ?1) AND (?2 IS NULL OR l.what = ?2) ORDER BY l.id DESC LIMIT ?3",
                (before, what, limit + 1),
            ).fetchall()
        return Lines(len(rows) > limit, tuple(Line(*row) for row in rows[:limit]))
