"""What a speech recogniser was given, and the words it heard. Neither ever changes once written.

A *run* is written before the call, with the inputs as they are really sent. Its *transcript* is written after the
call, whole or not at all, so a run without one was interrupted. Running again makes another transcript, even when every
word is the same. The database itself refuses to change or delete these rows.

The *identity* of a run covers the sound, the model and every input. Two runs with one identity were asked the same
question. If any input is not known, there is no identity, and such a run matches nothing, not even its own like.

Prompts and words are private. They are kept in the database and never appear in an error or in a printed object.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from dataclasses import asdict, dataclass, field, fields

from .store import Store, StoreError, _near, _writing


@dataclass(frozen=True)
class Request:
    """The inputs of one run as dispatched, not the defaults of the show. ``None`` means not known.

    Say "none" with an empty value: ``prompt=""`` is a run without a prompt."""

    engine: str | None  # the program and its version
    model: str | None
    revision: str | None  # which files of that model
    language: str | None  # as asked for; "" lets the model decide
    prompt: str | None = field(repr=False)
    preprocessing: dict | None  # how the sound was prepared: channels, loudness, isolation
    settings: dict | None  # everything else the model was told, with how chunks are cut


@dataclass(frozen=True)
class Chunk:
    start: float
    end: float


@dataclass(frozen=True)
class Word:
    """Times are when it is spoken, never when it is shown. ``None`` means the recogniser gave none."""

    text: str = field(repr=False)
    start: float | None
    end: float | None
    confidence: float | None = None
    chunk: int | None = None


def _json(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _checked(request: Request) -> dict:
    values = asdict(request)
    for name, value in values.items():
        kind = dict if name in ("preprocessing", "settings") else str
        if value is not None and not isinstance(value, kind):
            raise StoreError(f"the {name} of a request has the wrong form")
        if value == "" and name in ("engine", "model", "revision"):
            raise StoreError(f"the {name} of a request is empty; say None if it is not known")
    try:
        _json(values).encode()
    except (TypeError, ValueError):
        raise StoreError("a request holds something that cannot be stored") from None
    return values


def _track(store: Store, source: int, position: int):
    row = store._one(
        "SELECT t.offset, t.marks, t.recording, r.fingerprint FROM track t JOIN recording r ON r.id = t.recording"
        " WHERE t.source = ? AND t.position = ?",
        *(source, position),
    )
    if not row:
        raise StoreError("this source has no such audio stream")
    return row


def _identity(fingerprint: str, values: dict) -> str | None:
    if None in values.values():
        return None
    return hashlib.sha256(_json({"sound": fingerprint, **values}).encode()).hexdigest()


def begin(store: Store, source: int, position: int, request: Request) -> int:
    """Notes what is about to be sent, and returns the run. Call it before the recogniser."""
    values = _checked(request)
    with _writing(store.db):
        track = _track(store, source, position)
        return store._add(
            "INSERT INTO run (source, position, offset, request, identity, created) VALUES (?, ?, ?, ?, ?, ?)",
            *(source, position, track["offset"], _json(values), _identity(track["fingerprint"], values), time.time()),
        )


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _span(start, end) -> bool:
    return _number(start) and _number(end) and start <= end


def finish(store: Store, run: int, words: list[Word], chunks: list[Chunk] | None = None) -> int:
    """Keeps what was heard, and returns the transcript. ``chunks`` is ``None`` when nobody knows where they were cut.

    All times are seconds from the start of the audio stream, as a recogniser reports them."""
    if not all(_span(c.start, c.end) for c in chunks or ()):
        raise StoreError("a chunk has impossible times")
    for w in words:
        if not isinstance(w.text, str) or not w.text.strip():
            raise StoreError("a word is empty")
        if (w.start, w.end) != (None, None) and not _span(w.start, w.end):
            raise StoreError("a word has impossible times")
        if w.confidence is not None and not (_number(w.confidence) and 0 <= w.confidence <= 1):
            raise StoreError("a confidence is not between 0 and 1")
        if w.chunk is not None and not (type(w.chunk) is int and 0 <= w.chunk < len(chunks or ())):
            raise StoreError("a word names a chunk that was not given")
    try:
        "".join(w.text for w in words).encode()
    except UnicodeEncodeError:
        raise StoreError("a word holds something that cannot be stored") from None
    with _writing(store.db):
        if not store._one("SELECT 1 FROM run WHERE id = ?", run):
            raise StoreError("there is no such run")
        if store._one("SELECT 1 FROM transcript WHERE run = ?", run):
            raise StoreError("this run already has its words; begin another one")
        transcript = store._add(
            "INSERT INTO transcript (run, chunks, words, created) VALUES (?, ?, ?, ?)",
            *(run, None if chunks is None else len(chunks), len(words), time.time()),
        )
        store.db.executemany(
            'INSERT INTO chunk (transcript, n, start, "end") VALUES (?, ?, ?, ?)',
            [(transcript, n, c.start, c.end) for n, c in enumerate(chunks or ())],
        )
        store.db.executemany(
            'INSERT INTO word (transcript, n, text, start, "end", confidence, chunk) VALUES (?, ?, ?, ?, ?, ?, ?)',
            [(transcript, n, w.text, w.start, w.end, w.confidence, w.chunk) for n, w in enumerate(words)],
        )
        return transcript


def _run_of(store: Store, transcript: int):
    row = store._one("SELECT r.*, t.chunks FROM run r JOIN transcript t ON t.run = r.id WHERE t.id = ?", transcript)
    if not row:
        raise StoreError("there is no such transcript")
    return row


def request_of(store: Store, transcript: int) -> Request:
    values = json.loads(_run_of(store, transcript)["request"])
    return Request(**{f.name: values.get(f.name) for f in fields(Request)})


def words_of(store: Store, transcript: int) -> list[Word]:
    """The words as heard, in order; the place in this list is a word's number in its transcript.

    Times count from the start of the picture, so they fit the video however its audio is offset."""
    shift = _run_of(store, transcript)["offset"]
    return [
        Word(
            r["text"], *(None if t is None else t + shift for t in (r["start"], r["end"])), r["confidence"], r["chunk"]
        )
        for r in store._all("SELECT * FROM word WHERE transcript = ? ORDER BY n", transcript)
    ]


def chunks_of(store: Store, transcript: int) -> list[Chunk] | None:
    """Where the audio was cut, from the start of the picture, or ``None`` if that is not known."""
    run = _run_of(store, transcript)
    if run["chunks"] is None:
        return None
    rows = store._all("SELECT * FROM chunk WHERE transcript = ? ORDER BY n", transcript)
    return [Chunk(r["start"] + run["offset"], r["end"] + run["offset"]) for r in rows]


def reusable(store: Store, source: int, position: int, request: Request) -> list[int]:
    """Transcripts whose words and times fit this audio stream and that were asked the same thing, newest first.

    The same recording in another file counts only if it also plays at the same times: a gap would shift the words."""
    here = _track(store, source, position)
    identity = _identity(here["fingerprint"], _checked(request))
    if identity is None:
        return []
    rows = store._all(
        "SELECT t.id, r.offset, k.marks FROM transcript t JOIN run r ON r.id = t.run"
        " JOIN track k ON k.source = r.source AND k.position = r.position"
        " WHERE r.identity = ? AND k.recording = ? ORDER BY t.id DESC",
        *(identity, here["recording"]),
    )
    return [
        r["id"]
        for r in rows
        if _near([r["offset"] * 1000], [here["offset"] * 1000])
        and _near(json.loads(r["marks"]), json.loads(here["marks"]))
    ]
