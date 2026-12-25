"""Turns words into a finished subtitle file: which words share a subtitle, when it shows, and its lines.

One pass groups the words and one pass times them. Every cue keeps the numbers of its words in the transcript, so a
new layout never touches a word or the time it was spoken. Nothing here reads or writes a file, the database or the
network; ``publish`` alone writes subtitles.

Display times are whole hundredths of a second, as ASS stores them, so what is checked is what is shown.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from decimal import Decimal

from . import breaks
from .recognition import INSIDE, Word, joined
from .repair import Reading

VERSION = 2  # raise it when the same words and layout give another file

# In hundredths of a second.
LEAD = 22  # a subtitle may appear this long before its first word when nothing is in the way,
LATE = 12  # and at least this long before it when the previous one is still up
LINGER = 30  # it stays this long after its last word,
SECOND = 100  # for at least a second where there is room,
HOLD = 80  # and up to this long after its last word when it could not be read otherwise
DELAY = 50  # the most a start moves later so that a short one before it can be seen
LONGEST = 700
VISIBLE = 5  # crowded words get at least this
READ = 20  # characters a second
LEFT = 0.08  # seconds of a word that stay when its quiet beginning is skipped


class RenderError(Exception):
    pass


@dataclass(frozen=True)
class Shown:
    """Text to show, the numbers of the words it stands for, and when they were spoken."""

    text: str = field(repr=False)
    start: float
    end: float
    words: tuple[int, ...]
    voice: object = None  # who speaks, if known; only a change matters
    joins: bool = False  # it is the rest of the word before


@dataclass(frozen=True)
class Layout:
    width: int = 42
    single: int = 32  # up to this many characters stay on one line
    fps: float = 24000 / 1001
    skip_silence: bool = True  # a word starts where it is heard, as ``voiced`` says

    def frames(self, count: int) -> int:
        return math.ceil(count * 100 / self.fps - 1e-9)


@dataclass(frozen=True)
class Cue:
    start: int
    end: int
    lines: tuple[str, ...] = field(repr=False)
    words: tuple[int, ...]


def picture_end(duration: float) -> int:
    """Last whole hundredth of the picture, from the difference of two millisecond timestamps."""
    # Discard subtraction noise before truncating. 263.931 - 0.021 is just below 263.91 in binary.
    return int(Decimal(str(round(duration, 6))) * 100)


def revision(layout: Layout = Layout(), *, duration: float | None = None) -> str:
    """The ``render`` stage of ``planner.Stages``."""
    values = asdict(layout)
    # Preserve existing revisions unless the old calculation could have clipped the last cue differently.
    if duration is not None and (limit := picture_end(duration)) != int(duration * 100):
        values["picture_end"] = limit
    if not layout.skip_silence:
        del values["skip_silence"]  # the name from before it existed, for the same file
    text = json.dumps({"version": VERSION, "weights": breaks.WEIGHTS, **values}, sort_keys=True)
    return f"ass-{VERSION}-" + hashlib.sha256(text.encode()).hexdigest()[:16]


def voiced(words: Sequence[Word], silence: Sequence[float | None]) -> list[Word]:
    """The words without the quiet beginning of each, for ``Layout.skip_silence``. The heard times stay in the store.

    A start only ever moves later, never past the next heard start, and the end stays. Words without a time in between
    do not lift that bound. Unknown silence moves nothing."""
    out = []
    following = math.inf
    for word, quiet in reversed(list(zip(words, silence, strict=True))):
        heard = word.start
        if heard is not None and quiet:
            word = replace(word, start=max(heard, min(heard + quiet, word.end - LEFT, following)))
        out.append(word)
        following = following if heard is None else heard
    return out[::-1]


def shown(
    words: Sequence[Word], voices: Mapping[int, object] | None = None, readings: Iterable[Reading] = ()
) -> list[Shown]:
    """The words of a transcript as heard, or as :func:`repair.readings` says. ``voices`` says who speaks, by number.

    Words without a time share out the time between their neighbours. A reading of as many words takes the time of each.
    One of more or fewer words is kept together, over the time of all the heard ones."""
    voices = voices or {}
    if words and all(w.start is None for w in words):
        raise RenderError("no word has a time, so nothing can be placed")
    out: list[Shown] = []
    joins = joined(words)
    i = 0
    while i < len(words):
        z = i
        while z < len(words) and words[z].start is None:
            z += 1
        if z == i:
            z, spans = i + 1, [(words[i].start, words[i].end)]
        else:
            low = out[-1].end if out else words[z].start
            high = max(low, words[z].start) if z < len(words) else low
            sizes = [len(w.text) + 1 for w in words[i:z]]
            edges = [low + (high - low) * sum(sizes[:k]) / sum(sizes) for k in range(len(sizes) + 1)]
            spans = list(itertools.pairwise(edges))
        for n, (start, end) in zip(range(i, z), spans, strict=True):
            out.append(Shown(" ".join(words[n].text.split()), start, end, (n,), voices.get(n), joins[n]))
        i = z
    for one in sorted(readings, key=lambda r: r.first, reverse=True):  # from the end, so earlier places stay right
        heard, parts = out[one.first : one.last + 1], one.text.split()
        if len(parts) == len(heard):
            read = [replace(h, text=part, joins=False) for h, part in zip(heard, parts, strict=True)]
        else:
            numbers = tuple(n for h in heard for n in h.words)
            read = [Shown(one.text, heard[0].start, max(h.end for h in heard), numbers, heard[0].voice)]
        read[0] = replace(read[0], joins=heard[0].joins and read[0].text[:1] in INSIDE)
        out[one.first : one.last + 1] = read
    return out


def _whole(text: Sequence[Shown], width: int) -> list[Shown]:
    """Puts split words together again, up to what one line and one subtitle can hold."""
    out: list[Shown] = []
    for one in text:
        last = out[-1] if out else None
        if last and one.joins and one.voice in (None, last.voice) and len(last.text + one.text) <= width:
            end = max(last.end, one.end)
            if (end - last.start) * 100 <= LONGEST:
                out[-1] = replace(last, text=last.text + one.text, end=end, words=last.words + one.words)
                continue
        out.append(one)
    return out


def _lines(part: Sequence[Shown], layout: Layout) -> tuple[str, ...] | None:
    """Two voices get a line and a dash each; three never share a subtitle."""
    sides: list[list[str]] = [[]]
    voice = None
    for one in part:
        if one.voice is not None and voice not in (None, one.voice):
            sides.append([])
        voice = voice if one.voice is None else one.voice
        sides[-1].append(one.text)
    if len(sides) == 1:
        return breaks.lines(sides[0], layout.width, layout.single)
    both = tuple("- " + " ".join(side) for side in sides)
    return both if len(both) == 2 and max(map(len, both)) <= layout.width else None


def _times(spans: list[tuple[int, int]], sizes: list[int], layout: Layout, end_of_video: int | None):
    """Shows each one from just before its first word until it can be read, in order and never two at once."""
    gap, least, near = layout.frames(2), layout.frames(20), layout.frames(12)
    starts, ends = [], []
    for i, (first, last) in enumerate(spans):
        start = max(0, first - LEAD, ends[-1] + gap if ends else 0)
        end = max(last + LINGER, start + SECOND, min(start + math.ceil(sizes[i] * 100 / READ), last + HOLD))
        end = min(end, start + LONGEST)
        if i + 1 < len(spans):
            following = spans[i + 1][0] - LATE
            room = max(following, min(start + least + gap, following + DELAY)) - gap
            end = min(end, room)
        starts.append(start)
        ends.append(max(end, start + VISIBLE))
    for i in range(len(spans) - 1):
        if gap < starts[i + 1] - ends[i] < near:  # a gap this short only flickers
            ends[i] = max(ends[i], min(starts[i + 1] - gap, starts[i] + LONGEST))
    limit = end_of_video
    for i in reversed(range(len(spans) if limit is not None else 0)):
        if ends[i] <= limit:
            break
        ends[i], starts[i] = limit, min(starts[i], limit - VISIBLE)
        limit = starts[i] - gap
    if starts and starts[0] < 0:
        raise RenderError("the video is too short for its words")
    return list(zip(starts, ends, strict=True))


def cues(text: Sequence[Shown], layout: Layout = Layout(), duration: float | None = None) -> list[Cue]:
    """``duration`` is the length of the video in seconds; nothing is shown after it."""
    text = _whole([one for one in text if one.text], layout.width)
    if not text:
        return []

    def fits(i, j):
        spoken = max(one.end for one in text[i:j]) - text[i].start
        return spoken * 100 <= LONGEST and _lines(text[i:j], layout) is not None

    chosen = breaks.choose(
        [one.text for one in text], [(one.start, one.end) for one in text],
        2 * layout.width + 1, fits,
    )  # fmt: skip
    parts = [text[i:j] for i, j in chosen]
    laid = [_lines(part, layout) or (part[0].text,) for part in parts]
    spans = [(round(p[0].start * 100), round(max(one.end for one in p) * 100)) for p in parts]
    times = _times(spans, [len(" ".join(x)) for x in laid], layout, None if duration is None else picture_end(duration))
    return [
        Cue(start, end, rows, tuple(n for one in part for n in one.words))
        for (start, end), rows, part in zip(times, laid, parts, strict=True)
    ]


HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, \
StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Dialogue,Arial,52,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,2.5,0.8,2,60,60,60,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _clock(t: int) -> str:
    return f"{t // 360000}:{t // 6000 % 60:02}:{t // 100 % 60:02}.{t % 100:02}"


def _plain(line: str) -> str:
    """Words are never commands: a brace would start one, and a backslash could."""
    return line.replace("\\", "\\\u2060").replace("{", "\\{").replace("}", "\\}")


def ass(shown_cues: Sequence[Cue]) -> bytes:
    rows = (
        f"Dialogue: 0,{_clock(c.start)},{_clock(c.end)},Dialogue,,0,0,0,," + r"\N".join(map(_plain, c.lines))
        for c in shown_cues
    )
    return (HEADER + "".join(row + "\n" for row in rows)).encode()
