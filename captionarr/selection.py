"""Which audio stream of a video gets subtitles, and why. It only reads: nothing is chosen for good here.

Every stream gets a class from what the file says about it. The English dubs that remain are grouped by the verdicts of
the store: one spoken dub is one output, however many mixes the file holds. The order of the streams and the one marked
as default never decide; players and release groups set them for other reasons. What is not known becomes a question.
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass

from .observe import Audio, Observation
from .store import Store, StoreError

COMMENTARY = re.compile(r"(?:\b|_)(?:commentar(?:y|ies)|comments)(?:\b|_)", re.IGNORECASE)
DESCRIPTIVE = re.compile(r"\b(?:audio descriptions?|descriptive|described video|dvs)\b", re.IGNORECASE)
NO_SPEECH = re.compile(r"\b(?:isolated (?:score|music)|music only|music (?:and|&) effects|m&e)\b", re.IGNORECASE)
ENGLISH, JAPANESE = (re.compile(rf"\b{word}\b", re.IGNORECASE) for word in ("english", "japanese"))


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


def classify(audio: Audio) -> tuple[str, str]:
    """The class of one stream and a fixed word for the reason."""
    spoken = audio.language
    if audio.comment:
        return "commentary", "marked"
    if COMMENTARY.search(audio.title):
        return "commentary", "title"
    if audio.descriptive:
        return "descriptive", "marked"
    if DESCRIPTIVE.search(audio.title):
        return "descriptive", "title"
    if NO_SPEECH.search(audio.title):
        return "unclear", "title_no_speech"
    english, japanese = bool(ENGLISH.search(audio.title)), bool(JAPANESE.search(audio.title))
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


def select(store: Store, source: int, seen: Observation) -> Selection:
    """The outputs for a recorded source, or the question that comes first.

    ``seen`` holds the titles and marks, which are not stored. They were read together with the sound, so those of a file
    that has replaced this source are refused instead of landing on the wrong stream."""
    with store.reading():
        if not store.is_source(source, seen):
            raise StoreError("what was seen is not this source")
        streams = tuple(Stream(a.position, *classify(a), a.default) for a in seen.audio)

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
