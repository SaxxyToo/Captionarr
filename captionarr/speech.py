"""Hears one audio stream piece by piece, and goes on where it stopped.

The sound is decoded once, cut at quiet places and given to a recogniser. The words of a piece are kept before the next
one starts. A run that was interrupted continues at the first missing piece, if the sound, the model and every setting
are the same. The finished words are those of a run that never stopped.

Words are private: they are kept in the database and never appear in an error or in a printed object.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import pathlib
import re
import subprocess
import tempfile
import time
from array import array
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from operator import mul
from typing import Protocol

from . import recognition
from .observe import Observation, Unusable, state
from .recognition import Chunk, Request, Word
from .store import Store, StoreError, _writing

RATE = 16000  # samples a second, 16 bits each
PIECE, LOOK = 300, 60  # seconds: a piece is cut at the quietest place of its last LOOK seconds
QUIET = 0.5  # seconds that have to be quiet together
GAP = 0.25  # seconds the decoded sound may differ from the length of the stream
STEP = RATE // 100  # samples in a level
FAINT = 10  # times weaker than the loudest 50 ms of the word, which is 10 dB, counts as quiet before it
SHORTEST = 10  # levels. A quiet beginning under 100 ms is left alone


@dataclass(frozen=True)
class Passage:
    """What a recogniser says about a stretch it decoded in one go. Evidence only: nothing acts on it yet.

    ``words`` are the numbers of the first word and the one after the last. A recogniser leaves them out, because they
    are the words since the passage before. There can be none."""

    start: float
    end: float
    no_speech: float  # how likely it is that nobody speaks here, from 0 to 1
    compression: float  # how well the text can be compressed; repetition gives a high number
    logprob: float  # the average for each token, so 0 is certain
    temperature: float | None  # above 0 it was not content with its first answer and tried again by chance
    words: tuple[int, int] | None = None


@dataclass(frozen=True)
class Limits:
    """The limits at which a recogniser tries again or leaves something out, as it used them for one piece.

    Evidence only, and no part of the request: a limit that Captionarr chose itself would belong in its settings."""

    values: dict[str, float | None]
    source: str  # who chose them, for example the defaults of a version


@dataclass(frozen=True)
class Treatment:
    """How the sound is prepared before it is heard. An unset part means today's treatment: the centre for six
    channels or more, all channels mixed otherwise.

    ``channel="all"`` is FFmpeg's default downmix of every channel into one (one of several possible mixes).
    ``loudness`` is the target integrated loudness in LUFS; when set, one constant gain for the whole track brings
    it to the target, capped so the measured true peak stays at least 1 dB below full scale. No limiter is used."""

    channel: str | None = None
    loudness: float | None = None

    def channel_name(self, channels: int) -> str:
        if self.channel is None:
            return "centre" if channels >= 6 else "all"
        if self.channel not in ("all", "centre"):
            raise StoreError("unknown channel treatment")
        if self.channel == "centre" and channels < 6:
            raise StoreError("this stream has no centre channel")
        return self.channel


class Recognizer(Protocol):
    """Hears samples of 16 bits, one channel, 16,000 a second. Times of its words count from the first sample."""

    def request(self) -> Request:
        """Everything that decides the answer. What this module does with the sound is added to it."""

    def hear(self, samples: bytes) -> Iterable[Word | Passage | Limits]:
        """The words, and after those of a passage how sure it was of them, if it can say. Its limits at most once."""


@dataclass(frozen=True)
class Piece:
    first: int
    last: int
    samples: bytes = field(repr=False)

    @property
    def sound(self) -> str:
        return hashlib.sha256(self.samples).hexdigest()


def _decode(video, seen: Observation, position: int, folder: str, channel: str, loudness: float | None = None) -> bytes:
    """The stream from its own start. A gap becomes silence, or every time after it would be wrong."""
    video, track = os.path.abspath(video), seen.audio[position]
    path = os.path.join(folder, "sound.raw")
    # Encoders put samples in front that a decoder skips. The first one that is left has to keep its place too.
    chain = "pan=mono|c0=FC," if channel == "centre" else ""
    chain += f"aresample={RATE}:async=1:first_pts={round(track.start * RATE)}"
    args = ["ffmpeg", "-v", "error", "-nostdin", "-xerror", "-copyts", "-i", video]
    args += ["-map", f"0:a:{position}", "-af", chain]
    try:
        before = state(video)
        done = subprocess.run(
            [*args, "-ac", "1", "-f", "s16le", path], capture_output=True, stdin=subprocess.DEVNULL, check=False
        )
        if before != seen.state or state(video) != before:
            raise Unusable("changed", "the file is not the one that was observed")
        if done.returncode:
            raise Unusable("unreadable", "FFmpeg cannot decode this audio stream")
        samples = pathlib.Path(path).read_bytes()
        if loudness is not None:
            samples = _loudened(samples, path, loudness)
    except OSError as error:
        raise Unusable("unreadable", "the sound cannot be decoded") from error
    if abs(len(samples) / 2 / RATE - (track.end - track.start)) > GAP:
        raise Unusable("unreadable", "the decoded sound is not as long as the stream")
    return samples


PEAK_CEILING = -1.0  # dB; a positive gain must leave the measured peak below this
MEASURED = re.compile(r"Integrated loudness:\s*\n\s*I:\s*(-?[\d.]+) LUFS")
PEAKED = re.compile(r"True peak:\s*\n\s*Peak:\s*(-?[\d.]+) dBFS")


def _loudened(samples: bytes, path: str, target: float) -> bytes:
    """One constant gain for the whole track to ``target`` LUFS, capped below full scale; no limiter."""
    done = subprocess.run(
        ["ffmpeg", "-v", "info", "-nostats", "-nostdin", "-f", "s16le", "-ar", str(RATE), "-ac", "1", "-i", path,
         "-af", "ebur128=peak=true", "-f", "null", "-"],
        capture_output=True, stdin=subprocess.DEVNULL, check=False, text=True,
    )  # fmt: skip
    level, peak = MEASURED.search(done.stderr), PEAKED.search(done.stderr)
    if done.returncode or not level or not peak:
        raise Unusable("unreadable", "the loudness of the sound cannot be measured")
    gain = min(target - float(level[1]), PEAK_CEILING - float(peak[1]))
    if abs(gain) < 0.01:
        return samples
    factor = 10 ** (gain / 20)
    values = array("h", samples)
    return array("h", (max(-32768, min(32767, round(x * factor))) for x in values)).tobytes()


def _cuts(samples: bytes) -> list[tuple[int, int]]:
    """Where the pieces begin and end. The same sound is always cut in the same way."""
    whole, step, bounds, at = len(samples) // 2, int(RATE * QUIET / 5), [], 0
    while whole - at > PIECE * RATE:
        begin = at + (PIECE - LOOK) * RATE
        look = array("h", samples[2 * begin : 2 * (at + PIECE * RATE)])
        loud = [sum(map(mul, part, part)) for part in (look[n : n + step] for n in range(0, len(look), step))]
        quietest = min(range(len(loud) - 4), key=lambda n: sum(loud[n : n + 5]))
        cut = begin + quietest * step + step * 5 // 2
        bounds.append((at, cut))
        at = cut
    return [*bounds, (at, whole)] if whole > at else bounds


def _pieces(samples: bytes, spans, offset: float) -> list[Piece]:
    if spans is None:
        bounds = _cuts(samples)
    else:
        whole = len(samples) // 2
        bounds = [tuple(min(whole, max(0, round((t - offset) * RATE))) for t in span) for span in spans]
        if any(a >= b for a, b in bounds):
            raise StoreError("a window has no sound in it")  # or it would count as a place where nobody speaks
    return [Piece(a, b, samples[2 * a : 2 * b]) for a, b in bounds]


def _asked(recognizer: Recognizer, seen: Observation, position: int, spans, treatment: Treatment | None) -> Request:
    """The request with everything that is done to the sound, so that a change of any of it is another question."""
    asked = recognizer.request()
    if asked.preprocessing is None or asked.settings is None:
        return asked
    channel = (treatment or Treatment()).channel_name(seen.audio[position].channels)
    cut = {"seconds": PIECE, "look": LOOK, "quiet": QUIET} if spans is None else {"spans": [list(s) for s in spans]}
    sound, settings = {"rate": RATE, "channel": channel, "gaps": "silence"}, {"pieces": cut}
    if treatment is not None and treatment.loudness is not None:
        target = treatment.loudness
        if isinstance(target, bool) or not isinstance(target, (int, float)) or not math.isfinite(target):
            raise StoreError("the loudness target must be a finite number")
        sound["loudness"] = {"target": float(target), "peak": PEAK_CEILING}
    reserved = sound.keys() | {"loudness"}  # loudness gets its key only when a treatment asks for it
    if reserved & asked.preprocessing.keys() or settings.keys() & asked.settings.keys():
        raise StoreError("a recogniser may not name what is done to the sound")  # one of the two would be lost
    return replace(asked, preprocessing={**asked.preprocessing, **sound}, settings={**asked.settings, **settings})


def _kept(store: Store, run: int) -> dict[int, tuple[int, int, str]]:
    rows = store._all("SELECT n, first, last, sound FROM piece WHERE run = ?", run)
    return {r["n"]: (r["first"], r["last"], r["sound"]) for r in rows}


def _started(store: Store, source: int, position: int, asked: Request, pieces: list[Piece]) -> int | None:
    """The newest run that asked the same of the same sound and holds only pieces like these."""
    identity = recognition._identity(
        recognition._track(store, source, position)["fingerprint"], recognition._checked(asked)
    )
    rows = store._all(
        "SELECT id, source, position FROM run WHERE identity = ? ORDER BY id DESC",
        identity,
    )
    now = {n: (p.first, p.last, p.sound) for n, p in enumerate(pieces)}
    for r in rows:
        fits = store.fits(r["source"], r["position"], source, position) == "same"
        if fits and _kept(store, r["id"]).items() <= now.items():
            return r["id"]
    return None


def _words(piece: Piece, heard: Iterable[Word | Passage | Limits]) -> tuple[list[list], list[list] | None, dict | None]:
    """What a recogniser returned, as it is kept. An answer that cannot be right is refused before it is written."""
    out, passages, limits, length = [], [], None, (piece.last - piece.first) / RATE
    for w in heard:
        if isinstance(w, Limits):
            if limits is not None or not all(v is None or recognition._number(v) for v in w.values.values()):
                raise StoreError("the recogniser returned impossible limits")
            limits = {"source": w.source, "values": w.values}
            continue
        if isinstance(w, Passage):
            passages.append([*_signals(w, length), len(out)])
            continue
        times = (w.start, w.end)
        if not isinstance(w.text, str) or not w.text.strip():
            raise StoreError("the recogniser returned an empty word")
        if any("\ud800" <= c <= "\udfff" for c in w.text):
            raise StoreError("the recogniser returned a word that cannot be stored")
        if times != (None, None):
            if not all(recognition._number(t) for t in times) or not 0 <= w.start <= w.end:
                raise StoreError("the recogniser returned impossible times")
            if w.start > length:
                raise StoreError("the recogniser returned a word after the end of the sound")
            times = (float(w.start), min(float(w.end), length))
        if w.confidence is not None and not (recognition._number(w.confidence) and 0 <= w.confidence <= 1):
            raise StoreError("the recogniser returned an impossible confidence")
        out.append([w.text, *times, w.confidence])
    return out, passages or None, limits


def _silence(piece: Piece, words: list[list]) -> list[float]:
    """How long each word is quiet before it is heard, in seconds. A recogniser often starts a word in the pause."""
    samples = array("h", piece.samples)
    parts = (samples[n : n + STEP] for n in range(0, len(samples) - STEP + 1, STEP))
    levels = [sum(map(mul, part, part)) / STEP for part in parts]
    out = []
    for _, start, end, _ in words:
        own = [] if start is None else levels[round(start * 100) : round(end * 100)]
        loudest = max((sum(own[n : n + 5]) / 5 for n in range(len(own) - 4)), default=0.0)
        quiet = next((n for n, v in enumerate(own) if (v + 1) * FAINT > loudest + 1), 0)
        out.append(quiet / 100 if quiet >= SHORTEST else 0.0)
    return out


def _signals(p: Passage, length: float) -> list[float | None]:
    values = [p.start, p.end, p.no_speech, p.compression, p.logprob]
    if not all(map(recognition._number, values)) or not (p.temperature is None or recognition._number(p.temperature)):
        raise StoreError("the recogniser returned an impossible signal")
    if not (0 <= p.start <= p.end and p.start <= length and 0 <= p.no_speech <= 1):
        raise StoreError("the recogniser returned an impossible signal")
    return [float(p.start), min(float(p.end), length), *map(float, values[2:]), p.temperature]


def _keep(store: Store, run: int, n: int, piece: Piece, words: list[list], signals=None, limits=None) -> None:
    silence = _silence(piece, words)  # takes a moment, so not while others wait to write
    with _writing(store.db):
        if n not in _kept(store, run):  # a worker that took over may have been faster
            store._add(
                "INSERT INTO piece (run, n, first, last, sound, words, signals, limits, silence, created)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                *(run, n, piece.first, piece.last, piece.sound, json.dumps(words, ensure_ascii=False)),
                *(None if said is None else json.dumps(said) for said in (signals, limits, silence)),
                time.time(),
            )


def _finish(store: Store, run: int, pieces: list[Piece]) -> int:
    words = []
    for r in store._all("SELECT n, first, words FROM piece WHERE run = ? ORDER BY n", run):
        shift = r["first"] / RATE
        for text, start, end, confidence in json.loads(r["words"]):
            times = (None, None) if start is None else (start + shift, end + shift)
            words.append(Word(text, *times, confidence, r["n"]))
    try:
        return recognition.finish(store, run, words, [Chunk(p.first / RATE, p.last / RATE) for p in pieces])
    except recognition.Finished:  # another worker was faster, with the same pieces
        return store._one("SELECT id FROM transcript WHERE run = ?", run)["id"]


def passages_of(store: Store, transcript: int) -> list[Passage]:
    """How sure the recogniser was, in order, with times from the start of the picture as in ``words_of``.

    A word in none of them is one that it said nothing about, for example because an older version heard it. Sound in
    none of them is not known to be silent either: faster-whisper leaves out a passage without text and says nothing."""
    run, out, before = recognition._run_of(store, transcript), [], 0
    for r in store._all("SELECT first, words, signals FROM piece WHERE run = ? ORDER BY n", run["id"]):
        shift, at = r["first"] / RATE + run["offset"], 0
        for start, end, *signals, last in json.loads(r["signals"] or "[]"):
            out.append(Passage(start + shift, end + shift, *signals, (before + at, before + last)))
            at = last
        before += len(json.loads(r["words"]))
    return out


def limits_of(store: Store, transcript: int) -> list[Limits | None]:
    """The limits that were in force, piece by piece. ``None`` where it is not known, as in older speech."""
    rows = store._all(
        "SELECT limits FROM piece WHERE run = ? ORDER BY n", recognition._run_of(store, transcript)["id"]
    )
    return [None if r["limits"] is None else Limits(**json.loads(r["limits"])) for r in rows]


def silence_of(store: Store, transcript: int) -> list[float | None]:
    """How long each word of ``words_of`` is quiet at its beginning. ``None`` where it is not known, as in older speech."""
    out, run = [], recognition._run_of(store, transcript)["id"]
    for r in store._all("SELECT words, silence FROM piece WHERE run = ? ORDER BY n", run):
        out += [None] * len(json.loads(r["words"])) if r["silence"] is None else json.loads(r["silence"])
    words = store._one("SELECT words FROM transcript WHERE id = ?", transcript)["words"]
    return out if len(out) == words else [None] * words  # words that were not heard here have no pieces


def _question(store: Store, source: int, position: int, seen: Observation, recognizer: Recognizer, spans, treatment):
    """The windows as they are kept, and the request."""
    if not store.is_source(source, seen):
        raise StoreError("what was seen is not this source")
    if not 0 <= position < len(seen.audio):
        raise StoreError("there is no such audio stream")
    if spans is not None:
        spans = [(float(a), float(b)) for a, b in spans]
        times = [t for span in spans for t in span]
        if times != sorted(times):
            raise StoreError("windows have to follow each other")
    return spans, _asked(recognizer, seen, position, spans, treatment)


def known(store: Store, source: int, position: int, seen: Observation, recognizer: Recognizer, *, treatment: Treatment | None = None) -> int | None:
    """The transcript that :func:`transcribe` would return for the whole stream without listening, or ``None``."""
    _, asked = _question(store, source, position, seen, recognizer, None, treatment)
    return next(iter(recognition.reusable(store, source, position, asked)), None)


def transcribe(
    store: Store,
    source: int,
    position: int,
    video,
    seen: Observation,
    recognizer: Recognizer,
    *,
    spans: Iterable[tuple[float, float]] | None = None,
    treatment: Treatment | None = None,
    go_on: Callable[[], object] = lambda: None,
    fresh: bool = False,
) -> int:
    """The transcript of one audio stream, from the store if the same was asked before.

    ``spans`` limits it to some windows, in seconds from the start of the picture. One that is partly outside the sound
    is cut to it, and one that is wholly outside is refused.

    ``treatment`` changes what is done to the sound before it is heard; unset it keeps today's treatment, and a
    treatment is part of the request, so asking another one is another question.

    ``go_on`` is called before every piece and before the transcript is written. It stops the work by raising, for
    example when :func:`jobs.renew` finds that the claim was lost, paused or cancelled. What was heard until then is
    kept. ``fresh`` starts from nothing."""
    spans, asked = _question(store, source, position, seen, recognizer, spans, treatment)
    if not fresh and (heard := recognition.reusable(store, source, position, asked)):
        return heard[0]
    go_on()
    channel = (treatment or Treatment()).channel_name(seen.audio[position].channels)
    loudness = None if treatment is None else treatment.loudness
    with tempfile.TemporaryDirectory(prefix="captionarr-") as folder:
        samples = _decode(video, seen, position, folder, channel, loudness)
    pieces = _pieces(samples, spans, seen.audio[position].start - seen.picture.start)
    run = None if fresh else _started(store, source, position, asked, pieces)
    if run is None:
        run = recognition.begin(store, source, position, asked)
    for n, piece in enumerate(pieces):
        if n in _kept(store, run):
            continue
        go_on()
        _keep(store, run, n, piece, *_words(piece, recognizer.hear(piece.samples)))
    go_on()
    return _finish(store, run, pieces)
