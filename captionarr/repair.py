"""Settles doubtful places in a transcript by a choice between given candidates. Nothing here writes text of its own.

A *doubt* is a range of heard words with one or more things it could be instead. A chooser gets the smallest context
that can settle it and answers with one of them, or keeps what was heard. Any other answer keeps it too. A translation
may help to choose, but nothing can come from it: it says what was meant, and not what this dub says.

The heard words never change. A decision is kept with everything the chooser was shown. All of it is private: it stays
in the database and never appears in an error or in a printed object.
"""

from __future__ import annotations

import json
import time
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass, field
from typing import Protocol

from . import recognition
from .recognition import Word
from .store import Store, StoreError, _writing

SOURCES = ("glossary", "hearing")  # what a candidate can come from; a translation is not among them
AROUND = 12  # words on each side at most, and never past the end of the sentence
LINES = 2  # translated lines at most
ENDS = (".", "!", "?", "…")
CLOSERS = "\"'”’)]"


@dataclass(frozen=True)
class Candidate:
    text: str = field(repr=False)
    source: str  # one of SOURCES


@dataclass(frozen=True)
class Doubt:
    """Words ``first`` to ``last`` of a transcript, both included, and why they are doubted."""

    first: int
    last: int
    reason: str = field(repr=False)
    candidates: tuple[Candidate, ...]


@dataclass(frozen=True)
class Line:
    """A line of a translated subtitle, with times from the start of the picture."""

    start: float
    end: float
    text: str = field(repr=False)


@dataclass(frozen=True)
class Question:
    """All that a chooser is shown."""

    before: str = field(repr=False)
    heard: str = field(repr=False)
    after: str = field(repr=False)
    reason: str = field(repr=False)
    candidates: tuple[Candidate, ...]
    translation: tuple[str, ...] = field(repr=False)  # of the same moment, to compare the meaning only


@dataclass(frozen=True)
class Answer:
    choice: int | None  # the place of a candidate, or None to keep what was heard
    why: str = field(repr=False)


class Unavailable(Exception):
    """A chooser cannot answer now. What was heard is kept, and the same question can be asked again later."""


class Chooser(Protocol):
    name: str  # everything that decides its answers: the program, the model and the version of its instructions

    def choose(self, question: Question) -> Answer: ...


@dataclass(frozen=True)
class Reading:
    """Words ``first`` to ``last`` are to be read as ``text``."""

    first: int
    last: int
    text: str = field(repr=False)


def _ends(word: Word) -> bool:
    return word.text.strip().rstrip(CLOSERS).endswith(ENDS)


def _text(words: Sequence[Word]) -> str:
    """As it is shown, so split words are whole."""
    pairs = zip(words, recognition.joined(words), strict=True)
    return " ".join("".join(w.text if joins else " " + w.text for w, joins in pairs).split())


def _question(words: Sequence[Word], doubt: Doubt, lines: Sequence[Line]) -> Question:
    a, z = doubt.first, doubt.last
    while a > max(0, doubt.first - AROUND) and not _ends(words[a - 1]):
        a -= 1
    while z < min(len(words) - 1, doubt.last + AROUND) and not _ends(words[z]):
        z += 1
    timed = [w for w in words[doubt.first : doubt.last + 1] if w.start is not None]
    meant = [x for x in lines if timed and x.start < timed[-1].end and x.end > timed[0].start]
    heard = _text(words[doubt.first : doubt.last + 1])
    options = tuple(c for c in dict.fromkeys(doubt.candidates) if _fitted(heard, c.text) != heard)
    return Question(
        _text(words[a : doubt.first]), heard, _text(words[doubt.last + 1 : z + 1]),
        doubt.reason, options, tuple(x.text for x in meant[:LINES]),
    )  # fmt: skip


def _inside(text: str) -> tuple[str, str, str]:
    """The marks before the words, the words, and the marks after them. An accent belongs to its letter."""
    inner = [n for n, c in enumerate(text) if c.isalnum() or unicodedata.category(c).startswith("M")]
    return (text[: inner[0]], text[inner[0] : inner[-1] + 1], text[inner[-1] + 1 :]) if inner else (text, "", "")


def _fitted(heard: str, text: str) -> str:
    """The candidate between the marks that stood around the heard words. They belong to the sentence."""
    head, words, tail = _inside(heard)
    if not words:
        return text
    return ("" if text.startswith(head) else head) + text + ("" if text.endswith(tail) else tail)


def _storable(text: str) -> bool:
    return not any("\ud800" <= c <= "\udfff" for c in text)


def _checked(words: Sequence[Word], doubts: Iterable[Doubt]) -> list[Doubt]:
    doubts, free = sorted(doubts, key=lambda d: d.first), 0
    for d in doubts:
        if not free <= d.first <= d.last < len(words):
            raise StoreError("a doubt is outside the transcript, or two of them overlap")
        for c in d.candidates:
            if c.source not in SOURCES:
                raise StoreError("a candidate comes from the glossary or from another hearing, and from nothing else")
            if not c.text or c.text != " ".join(c.text.split()):
                raise StoreError("a candidate is empty, or is not one plain line")
        free = d.last + 1
    return doubts


def settle(
    store: Store,
    transcript: int,
    doubts: Iterable[Doubt],
    chooser: Chooser | None,
    *,
    translation: Iterable[Line] = (),
    go_on: Callable[[], object] = lambda: None,
) -> list[int]:
    """The decisions on these doubts, in order. One that this chooser already took on the same question is used again.

    A doubt without a real alternative is not a question and has no decision. Without a chooser everything stays as
    heard. ``go_on`` is called before every question and stops the work by raising. Decisions until then are kept."""
    words, lines, out = recognition.words_of(store, transcript), list(translation), []
    for doubt in _checked(words, doubts):
        question = _question(words, doubt, lines)
        if not question.candidates:
            continue
        asked = json.dumps(asdict(question), sort_keys=True, ensure_ascii=False)
        if not _storable(asked):
            raise StoreError("a doubt or a translated line holds something that cannot be stored")
        name = chooser.name if chooser else None
        key = (transcript, doubt.first, doubt.last, asked, name)
        known = _known(store, key)
        if known is None:
            go_on()
            result = _decide(chooser, question)  # may take long, so nothing is locked meanwhile
            with _writing(store.db):
                known = _known(store, key)  # another worker may have been faster, and the first decision counts
                if known is None:
                    known = store._add(
                        "INSERT INTO decision (transcript, first, last, question, chooser, result, text, why, created)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        *(*key, *result, time.time()),
                    )
        out.append(known)
    return out


def _known(store: Store, key: tuple) -> int | None:
    row = store._one(
        "SELECT id FROM decision WHERE transcript = ? AND first = ? AND last = ? AND question = ? AND chooser IS ?"
        " AND result IN ('replaced', 'kept', 'no_chooser')",
        *key,
    )
    return row["id"] if row else None


def _decide(chooser: Chooser | None, question: Question) -> tuple[str, str, str]:
    if chooser is None:
        return "no_chooser", question.heard, "nobody was there to choose"
    try:
        answer = chooser.choose(question)
    except Unavailable:
        return "unavailable", question.heard, "the chooser could not answer"
    choice, why = getattr(answer, "choice", ""), getattr(answer, "why", None)
    if not isinstance(why, str) or not _storable(why) or not (choice is None or type(choice) is int):
        return "refused", question.heard, "the answer had another form"
    if choice is None:
        return "kept", question.heard, why
    if not 0 <= choice < len(question.candidates):
        return "refused", question.heard, "the answer was not among the candidates"
    return "replaced", _fitted(question.heard, question.candidates[choice].text), why


def readings(store: Store, transcript: int, decisions: Iterable[int]) -> list[Reading]:
    """Where the text differs from what was heard, in order. The times are still those of the heard words."""
    out = []
    for n in decisions:
        row = store._one("SELECT * FROM decision WHERE id = ? AND transcript = ?", n, transcript)
        if not row:
            raise StoreError("this transcript has no such decision")
        if row["result"] == "replaced":
            out.append(Reading(row["first"], row["last"], row["text"]))
    out.sort(key=lambda r: r.first)
    if any(a.last >= b.first for a, b in zip(out, out[1:], strict=False)):
        raise StoreError("two decisions are about the same words")
    return out
