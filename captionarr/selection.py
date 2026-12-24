"""Which audio stream of a video gets subtitles, and why. It only reads: nothing is chosen for good here.

Every stream gets a class from what the file says about it. The English dubs that remain are grouped by the verdicts of
the store: one spoken dub is one output, however many mixes the file holds. The order of the streams and the one marked
as default never decide; players and release groups set them for other reasons. What is not known becomes a question.
"""

from __future__ import annotations

import itertools
import json
import os
import re
import subprocess
from dataclasses import dataclass

from .languages import language
from .observe import Unusable
from .store import Store, StoreError

COMMENTARY = re.compile(r"\bcommentar(?:y|ies)\b", re.IGNORECASE)
DESCRIPTIVE = re.compile(r"\b(?:audio descriptions?|descriptive|described video|dvs)\b", re.IGNORECASE)
NO_SPEECH = re.compile(r"\b(?:isolated (?:score|music)|music only|music (?:and|&) effects|m&e)\b", re.IGNORECASE)
ENGLISH, JAPANESE = (re.compile(rf"\b{word}\b", re.IGNORECASE) for word in ("english", "japanese"))


@dataclass(frozen=True)
class Label:
    """What the file says about one audio stream. None of it identifies the sound."""

    position: int
    title: str = ""
    default: bool = False
    comment: bool = False
    descriptive: bool = False


@dataclass(frozen=True)
class Stream:
    position: int
    kind: str  # "dub", "commentary", "descriptive", "other_language" or "unclear"
    reason: str
    default: bool  # shown, never used


@dataclass(frozen=True)
class Output:
    """One subtitle to make. ``positions`` are the mixes of one spoken dub in this file."""

    performance: int
    positions: tuple[int, ...]
    suffix: str


@dataclass(frozen=True)
class Selection:
    """``question`` is None, or the reason why a person has to choose first. Then there are no outputs."""

    streams: tuple[Stream, ...]
    outputs: tuple[Output, ...]
    question: str | None = None
    unsure: tuple[tuple[int, int], ...] = ()  # pairs of streams that need a verdict


def labels(video) -> tuple[Label, ...]:
    """Raises :class:`Unusable` for a file that cannot be read. Titles stay with the caller and are never stored."""
    show = "stream=index:stream_tags=title:stream_disposition=default,comment,visual_impaired,descriptions"
    args = ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", show, "-of", "json"]
    done = subprocess.run(
        [*args, os.path.abspath(video)], capture_output=True, stdin=subprocess.DEVNULL, check=False
    )
    if done.returncode:
        raise Unusable("unreadable", "FFprobe cannot read this file")
    found = []
    for n, stream in enumerate(json.loads(done.stdout).get("streams", [])):
        marks = stream.get("disposition", {})
        found.append(
            Label(
                n,
                str(stream.get("tags", {}).get("title") or ""),
                bool(marks.get("default")),
                bool(marks.get("comment")),
                bool(marks.get("visual_impaired") or marks.get("descriptions")),
            )
        )
    return tuple(found)


def classify(spoken: str | None, label: Label) -> tuple[str, str]:
    """The class of one stream and a fixed word for the reason. ``spoken`` is the language in its stored form."""
    if label.comment:
        return "commentary", "marked"
    if COMMENTARY.search(label.title):
        return "commentary", "title"
    if label.descriptive:
        return "descriptive", "marked"
    if DESCRIPTIVE.search(label.title):
        return "descriptive", "title"
    if NO_SPEECH.search(label.title):
        return "unclear", "title_no_speech"
    english, japanese = bool(ENGLISH.search(label.title)), bool(JAPANESE.search(label.title))
    if spoken is None:
        return "unclear", "no_language"
    if (spoken == "eng" and japanese and not english) or (spoken != "eng" and english and not japanese):
        return "unclear", "title_and_language_differ"
    return ("dub", "language") if spoken == "eng" else ("other_language", "language")


def _outputs(store: Store, source: int, positions) -> tuple[Output, ...]:
    recordings = store.recordings(source)
    groups: dict[int, list[int]] = {}
    for n in positions:
        groups.setdefault(store.performance(recordings[n]), []).append(n)
    # The dub known first has the plain name in this file, wherever it stands. The others are named by their number.
    return tuple(
        Output(dub, tuple(groups[dub]), ".eng" if n == 0 else f".dub-{dub}.eng") for n, dub in enumerate(sorted(groups))
    )


def select(store: Store, source: int, found: tuple[Label, ...]) -> Selection:
    """The outputs for a recorded source whose streams are labelled ``found``, or the question that comes first."""
    with store.reading():
        tracks = store.languages(source)
        if [label.position for label in found] != list(range(len(tracks))):
            raise StoreError("the labels do not belong to this source")
        streams = tuple(
            Stream(label.position, *classify(spoken, label), label.default)
            for spoken, label in zip(tracks, found, strict=True)
        )

        def answer(outputs=(), question=None, unsure=()):
            return Selection(streams, tuple(outputs), question, tuple(unsure))

        if not streams:
            return answer(question="no_audio")
        chosen = store.chosen(source)
        if chosen:  # a person's choice wins over every class
            return answer(_outputs(store, source, chosen))
        dubs = [s.position for s in streams if s.kind == "dub"]
        if store.has_choice(source):
            return answer(question="chosen_dub_missing")
        if not dubs:
            unclear = any(s.kind == "unclear" for s in streams)
            return answer(question="audio_unclear" if unclear else "no_english_audio")
        recordings = store.recordings(source)
        unsure = [
            (a, b) for a, b in itertools.combinations(dubs, 2) if store.compare(recordings[a], recordings[b]) == "unknown"
        ]
        if unsure:
            return answer(question="performance_unknown", unsure=unsure)
        return answer(_outputs(store, source, dubs))
