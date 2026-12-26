"""What the web interface may know about the store: jobs, library and review. It only reads.

These classes are the contract of ``/api/v1``, and every field in them is there on purpose. A path, a worker's name,
a stream of words or the text of an error is never among them. The only words from an episode are those of a place that
a person has to look at. A title and these words come from files, so whoever shows them treats them as plain text.
"""

from __future__ import annotations

import json
import pathlib
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field

from . import exports, render

# The changes that alter a state. The others say that a worker is alive or name a destination, so they stay here.
CHANGES = (
    "enqueued", "claimed", "completed", "failed", "cancelled", "superseded", "paused", "resumed", "lease_expired",
)  # fmt: skip
FAR = 1000  # more numbers behind than this and it is cheaper to read everything again
MOST = 200  # rows in one answer


@dataclass(frozen=True)
class Job:
    id: int
    item: int
    recording: int
    action: str
    state: str  # as in captionarr/jobs.py
    attempt: int
    created: float
    updated: float
    reason: str | None  # why it failed, as one fixed word


@dataclass(frozen=True)
class Jobs:
    last_event: int  # ask for the changes after this one
    more: bool
    jobs: tuple[Job, ...]  # newest first


@dataclass(frozen=True)
class Item:
    id: int
    work: str | None = field(repr=False)
    season: int | None
    episode: str | None = field(repr=False)
    state: str  # "working", "attention", "waiting" or "idle"
    subtitle: bool  # one was written and verified. This does not say that the file is still there
    open: int  # places to look at


@dataclass(frozen=True)
class Library:
    last_event: int
    more: bool
    items: tuple[Item, ...]


@dataclass(frozen=True)
class Place:
    """Words of the subtitle that nobody could settle, or that stay on screen for too long."""

    item: int
    recording: int
    kind: str  # "doubt" or "long_word"
    first: int  # word numbers, both included
    last: int
    start: float | None  # seconds from the start of the picture
    end: float | None
    before: str = field(repr=False)
    heard: str = field(repr=False)
    after: str = field(repr=False)
    candidates: tuple[str, ...] = field(repr=False)


@dataclass(frozen=True)
class Review:
    last_event: int
    more: bool
    held: tuple[Job, ...]  # work that failed and was not asked for again
    places: tuple[Place, ...]


@dataclass(frozen=True)
class Change:
    id: int  # rises with every change
    at: float
    kind: str  # one of CHANGES
    job: Job  # as it is now, which can be newer than this change


def ask(folder, question, *values):
    """The answer of one of the functions below, about one moment. This connection cannot write or make a store."""
    path = pathlib.Path(folder).resolve() / "state.db"
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, isolation_level=None, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        return question(db, *values)


def newest(db) -> int:
    return db.execute("SELECT coalesce(max(id), 0) FROM job_event").fetchone()[0]


def _reason(evidence) -> str | None:
    """A worker may give anything as its reason. Only one plain word goes out."""
    try:
        found = json.loads(evidence) if evidence else None
    except ValueError:
        return "other"
    reason = found.get("reason") if isinstance(found, dict) else None
    if reason is None:
        return None
    return reason if isinstance(reason, str) and re.fullmatch(r"[A-Za-z_]{1,40}", reason) else "other"


def _job(row) -> Job:
    return Job(
        *(row[k] for k in ("id", "item", "recording", "action", "state", "attempt", "created", "updated")),
        _reason(row["evidence"]) if row["state"] == "failed" else None,
    )


def jobs(db, before: int | None = None, limit: int = MOST) -> Jobs:
    rows = db.execute(
        "SELECT * FROM job WHERE ? IS NULL OR id < ? ORDER BY id DESC LIMIT ?", (before, before, limit + 1)
    ).fetchall()
    return Jobs(newest(db), len(rows) > limit, tuple(map(_job, rows[:limit])))


def _latest(db) -> list:
    """The last job of each kind of work on each recording. Older ones no longer say how things stand."""
    return db.execute(
        "SELECT * FROM job WHERE id IN (SELECT max(id) FROM job GROUP BY item, recording, action) ORDER BY id DESC"
    ).fetchall()


def _state(states) -> str:
    for name, those in (("working", {"claimed"}), ("attention", {"failed"}), ("waiting", {"queued", "paused"})):
        if states & those:
            return name
    return "idle"


def library(db, after: int = 0, limit: int = MOST) -> Library:
    rows = db.execute("SELECT * FROM item WHERE id > ? ORDER BY id LIMIT ?", (after, limit + 1)).fetchall()
    latest = _latest(db)
    states, open_ = {}, {}
    for row in latest:
        states.setdefault(row["item"], set()).add(row["state"])
    for place in _places(db, latest):
        open_[place.item] = open_.get(place.item, 0) + 1
    done = {
        row["item"]
        for row in db.execute(
            "SELECT DISTINCT p.item FROM delivery d JOIN publication p ON p.id = d.publication"
            " WHERE d.state = 'verified'"
        )
    }
    return Library(
        newest(db),
        len(rows) > limit,
        tuple(
            Item(r["id"], r["work"], r["season"], r["episode"], _state(states.get(r["id"], set())), r["id"] in done,
                 open_.get(r["id"], 0))
            for r in rows[:limit]
        ),
    )  # fmt: skip


def _places(db, latest):
    """What is open in the text that each recording was last worked on with, as ``validation.check`` counts it."""
    seen = set()
    for job in latest:
        parsed = exports._parse(job["desired_revision"])
        if not parsed or job["recording"] in seen or not parsed[2][1].isdecimal():
            continue
        seen.add(job["recording"])
        transcript, decisions = int(parsed[2][1]), [n for n in parsed[2][2].split(",") if n.isdecimal()]
        run = db.execute(
            "SELECT r.offset FROM transcript t JOIN run r ON r.id = t.run WHERE t.id = ?", (transcript,)
        ).fetchone()
        if not run:
            continue
        doubted = set()
        for n in decisions:
            row = db.execute("SELECT * FROM decision WHERE id = ? AND transcript = ?", (n, transcript)).fetchone()
            if row and row["result"] not in ("replaced", "kept"):
                doubted.update(range(row["first"], row["last"] + 1))
                asked = json.loads(row["question"])
                yield _place(db, job, "doubt", transcript, row["first"], row["last"], run["offset"],
                             (asked["before"], asked["heard"], asked["after"]),
                             tuple(c["text"] for c in asked["candidates"]))  # fmt: skip
        for row in db.execute(
            'SELECT n, text FROM word WHERE transcript = ? AND ("end" - start) * 100 > ? ORDER BY n',
            (transcript, render.LONGEST),
        ):
            if row["n"] not in doubted:
                yield _place(db, job, "long_word", transcript, row["n"], row["n"], run["offset"],
                             ("", row["text"].strip(), ""), ())  # fmt: skip


def _place(db, job, kind, transcript, first, last, offset, text, candidates) -> Place:
    start, end = db.execute(
        'SELECT min(start), max("end") FROM word WHERE transcript = ? AND n BETWEEN ? AND ?', (transcript, first, last)
    ).fetchone()
    times = (None, None) if start is None else (start + offset, end + offset)
    return Place(job["item"], job["recording"], kind, first, last, *times, *text, candidates)


def review(db, limit: int = MOST) -> Review:
    latest = _latest(db)
    held = [_job(row) for row in latest if row["state"] == "failed"]
    places = sorted(_places(db, latest), key=lambda p: (p.item, p.recording, p.first))
    more = len(held) > limit or len(places) > limit
    return Review(newest(db), more, tuple(held[:limit]), tuple(places[:limit]))


def changes(db, after: int, limit: int = MOST) -> tuple[Change, ...] | None:
    """The changes after this number, oldest first. ``None`` means: read everything again.

    That happens when the number is from the future, as after a restored backup, or too far back."""
    last = newest(db)
    if not 0 <= after <= last or last - after > FAR:
        return None
    rows = db.execute(
        "SELECT e.id AS event, e.at, e.kind, j.* FROM job_event e JOIN job j ON j.id = e.job "
        f"WHERE e.id > ? AND e.kind IN ({','.join('?' * len(CHANGES))}) ORDER BY e.id LIMIT ?",
        (after, *CHANGES, limit),
    )
    return tuple(Change(row["event"], row["at"], row["kind"], _job(row)) for row in rows)
