"""Does an episode already have captions of the chosen dub? Decision 0006 has the rule. This only reads.

A title proves nothing, so every English text track is compared with words recognized in short windows of the dub: the
same words, in the same order, at the same time. A title can only rule a track out, when a subtitle generator wrote it.

The limits come from 65 development episodes with 217 text tracks (#69). They are not proven on other shows yet.
Subtitle text is private: it never appears in an error or in a printed object.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import pathlib
import re
import subprocess
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass, field

from .languages import language
from .observe import Unusable
from .recognition import Word
from .store import Store

WINDOWS, SECONDS = 12, 30.0
RUN = 4  # words in a row. Translations share many single words and names with a dub, but few runs
NEAR = 3.0  # seconds between a word as heard and as shown
FAR = 15.0  # captions for another cut are found up to here
ENOUGH = 15  # heard words that make a window count
IN_ALL = 100  # heard words that all windows together need
DIFFERENT, SAME = 0.74, 0.80  # translations reach 0.73

MARKS = ("captionarr", "dubtitles")  # what subtitle generators call their work
TEXT = ("ass", "ssa", "subrip", "srt", "webvtt", "mov_text", "text")
TEXT_FILES, PICTURE_FILES = (".ass", ".srt", ".ssa", ".vtt"), (".idx", ".sup")
WORD = re.compile(r"[^\W_]+(?:'[^\W_]+)*")
HIDDEN = re.compile(r"\{[^}]*\}|\[[^\]]*\]|\([^)]*\)|\\[Nnh]")
DRAWING = re.compile(r"\{[^}]*\\p[1-9][^}]*\}")


@dataclass(frozen=True)
class Track:
    """``words`` are pairs of a time and a word. ``None`` means that this track cannot be compared."""

    place: str  # "inside" the video or "beside" it
    number: int  # among the subtitle streams of the video, or among the files beside it
    words: tuple[tuple[float, str], ...] | None = field(repr=False)
    generated: bool = False  # by Captionarr or another generator, so it is never official


@dataclass(frozen=True)
class Verdict:
    track: Track
    result: str  # "same", "different", "doubtful" or "generated"
    reason: str
    share: float | None = None  # of the words, in the middle window


@dataclass(frozen=True)
class Decision:
    action: str  # "process", "skip" or "ask"
    reason: str
    verdicts: tuple[Verdict, ...] = ()


def windows(seconds: float) -> tuple[tuple[float, float], ...]:
    """Where to listen, from the start of the picture. A short video is heard whole."""
    if seconds <= WINDOWS * SECONDS:
        return ((0.0, seconds),) if seconds > 0 else ()
    step = seconds / WINDOWS
    return tuple(((n + 0.5) * step - SECONDS / 2, (n + 0.5) * step + SECONDS / 2) for n in range(WINDOWS))


def _words(text: str) -> list[str]:
    return WORD.findall(text.casefold().replace("’", "'"))


def _seconds(clock: str) -> float:
    h, m, s = clock.strip().split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def _shown(ass: str, start: float = 0.0) -> tuple[tuple[float, str], ...]:
    """Every word of a subtitle as FFmpeg writes it, at its share of the time its line is shown."""
    out = []
    for line in ass.splitlines():
        fields = line.removeprefix("Dialogue:").split(",", 9)
        if not line.startswith("Dialogue:") or len(fields) < 10 or DRAWING.search(fields[9]):
            continue
        a, b, found = _seconds(fields[1]) - start, _seconds(fields[2]) - start, _words(HIDDEN.sub(" ", fields[9]))
        out += [(a + (b - a) * (n + 0.5) / len(found), word) for n, word in enumerate(found)]
    return tuple(sorted(out, key=lambda w: w[0]))


def _texts(video: str, streams: list[int]) -> dict[int, str]:
    """The named subtitle streams as ASS text, in one pass over the file. Empty if FFmpeg cannot read one of them."""
    if not streams:
        return {}
    with tempfile.TemporaryDirectory() as folder:
        paths = {n: os.path.join(folder, f"{n}.ass") for n in streams}
        args = ["ffmpeg", "-v", "error", "-nostdin", "-xerror", "-copyts", "-i", f"file:{video}"]
        for n, path in paths.items():
            args += ["-map", f"0:s:{n}", "-f", "ass", path]
        done = subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL, check=False)
        if done.returncode:
            return {}
        try:
            return {n: pathlib.Path(path).read_text(encoding="utf-8") for n, path in paths.items()}
        except (OSError, UnicodeDecodeError):
            return {}


def _streams(path: str) -> list[dict] | None:
    show = "stream=codec_name:stream_tags=language,title"
    args = ["ffprobe", "-v", "error", "-select_streams", "s", "-show_entries", show, "-of", "json", f"file:{path}"]
    done = subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL, check=False)
    return None if done.returncode else json.loads(done.stdout).get("streams", [])


def inside(video, start: float = 0.0) -> tuple[Track, ...]:
    """The subtitle streams that are English or do not say. ``start`` is when the picture starts, as observed.

    Raises :class:`Unusable` for a video that cannot be read."""
    video, wanted, marked = os.path.abspath(video), [], set()
    streams = _streams(video)
    if streams is None:
        raise Unusable("unreadable", "FFprobe cannot read this file")
    for n, stream in enumerate(streams):
        tags = stream.get("tags", {})
        if language(tags.get("language")) in ("eng", None):
            wanted.append(n)
            if str(tags.get("title") or "").strip().casefold() in MARKS:
                marked.add(n)
    texts = _texts(video, [n for n in wanted if n not in marked and streams[n].get("codec_name") in TEXT])
    return tuple(Track("inside", n, _shown(texts[n], start) if n in texts else None, n in marked) for n in wanted)


def translated(video, verdicts: Iterable[Verdict]) -> dict[int, str]:
    """The English text tracks inside the video that are not this dub, as FFmpeg writes them, by their number.

    A track without a language is not among them, because it can be in any. Raises :class:`Unusable` if one that was
    compared before cannot be read now, so that it is never taken for a video without a translation."""
    video = os.path.abspath(video)
    others = [v.track for v in verdicts if v.result == "different" and v.track.words]
    wanted = [track.number for track in others if track.place == "inside"]
    if wanted:
        streams = _streams(video)
        if streams is None or max(wanted) >= len(streams):
            raise Unusable("unreadable", "the subtitle tracks cannot be read again")
        wanted = [n for n in wanted if language(streams[n].get("tags", {}).get("language")) == "eng"]
    texts = _texts(video, wanted)
    if len(texts) != len(wanted):
        raise Unusable("unreadable", "the subtitle tracks cannot be read again")
    return texts


def beside(store: Store, video) -> tuple[Track, ...]:
    """The subtitle files that a player would offer with this video, unless their name gives another language."""
    folder, name = os.path.split(os.path.abspath(video))
    stem = os.path.splitext(name)[0]
    ours = {d for row in store.db.execute("SELECT intended_digest, installed_digest FROM delivery") for d in row}
    found = []
    for other in sorted(os.listdir(folder)):
        base, kind = os.path.splitext(other)
        path = os.path.join(folder, other)
        if kind.lower() not in TEXT_FILES + PICTURE_FILES or not (base == stem or base.startswith(stem + ".")):
            continue
        parts = [part.casefold() for part in base[len(stem) :].split(".") if part]
        spoken = {language(part) for part in parts} - {None}
        if (spoken and "eng" not in spoken) or not os.path.isfile(path):
            continue
        number, text = len(found), None
        try:
            with open(path, "rb") as file:
                generated = hashlib.file_digest(file, "sha256").hexdigest() in ours
        except OSError:
            generated = False
        generated = generated or any(part in MARKS for part in parts)
        if not generated and kind.lower() in TEXT_FILES:
            text = _texts(path, [0]).get(0)
        found.append(Track("beside", number, None if text is None else _shown(text), generated))
    return tuple(found)


def _share(heard, shown, spans, timed: bool) -> tuple[float, float] | None:
    """The words that both have, as a share of the heard ones, and the smaller of that and the share of the shown ones.
    Each is the middle value over the windows, so the two may come from different ones. ``None`` if too little speech
    was heard."""
    of_heard, of_both, words, wide = [], [], 0, NEAR if timed else FAR
    for a, b in spans:
        mine = [w for w in heard if a <= w[0] < b]
        theirs = [w for w in shown if a - wide <= w[0] < b + wide]
        if len(mine) < ENOUGH:
            continue
        blocks = difflib.SequenceMatcher(None, [w for _, w in mine], [w for _, w in theirs], autojunk=False)
        both = sum(
            abs(mine[m.a + n][0] - theirs[m.b + n][0]) <= wide
            for m in blocks.get_matching_blocks()
            if m.size >= RUN
            for n in range(m.size)
        )
        words += len(mine)
        of_heard.append(both / len(mine))
        of_both.append(min(of_heard[-1], both / max(1, sum(a <= t < b for t, _ in theirs))))
    if words < IN_ALL or len(of_both) < len(spans) / 2:
        return None
    middle = len(of_both) // 2
    return sorted(of_heard)[middle], sorted(of_both)[middle]


def compare(heard: Iterable[Word] | None, track: Track, spans) -> Verdict:
    """``heard`` are the words recognized in ``spans``, or ``None`` if nobody could listen."""
    if track.generated:
        return Verdict(track, "generated", "generated")
    if track.words is None:
        return Verdict(track, "doubtful", "not_comparable")
    if not track.words:
        return Verdict(track, "different", "empty")
    if heard is None:
        return Verdict(track, "doubtful", "not_heard")
    said = [
        ((w.start + w.end) / 2, word) for w in heard if None not in (w.start, w.end) for word in _words(w.text)
    ]
    found = _share(said, track.words, spans, timed=True)
    if found is None:
        return Verdict(track, "doubtful", "too_little_speech")
    of_heard, share = found
    if share >= SAME:
        return Verdict(track, "same", "words", share)
    if _share(said, track.words, spans, timed=False)[1] >= SAME:
        return Verdict(track, "doubtful", "other_times", share)
    if share > DIFFERENT:
        return Verdict(track, "doubtful", "close", share)
    if of_heard > DIFFERENT:  # what was heard is there, but the recognizer missed much of what is shown
        return Verdict(track, "doubtful", "heard_less", share)
    return Verdict(track, "different", "words", share)


def judge(heard: Iterable[Word] | None, tracks: Iterable[Track], spans, choice: bool | None = None) -> Decision:
    """What to do with the episode. ``choice`` is the user's: on, off, or ``None`` if nobody chose."""
    if choice is not None:
        return Decision("process" if choice else "skip", "chosen")
    heard = None if heard is None else list(heard)
    verdicts = tuple(compare(heard, track, spans) for track in tracks)
    if any(v.result == "same" and v.track.place == "inside" for v in verdicts):
        return Decision("skip", "official_captions", verdicts)
    if any(v.result == "same" for v in verdicts):
        return Decision("ask", "captions_beside", verdicts)
    if any(v.result == "doubtful" for v in verdicts):
        return Decision("ask", "captions_doubtful", verdicts)
    return Decision("process", "no_captions", verdicts)
