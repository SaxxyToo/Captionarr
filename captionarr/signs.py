"""Signs and lyrics of a translated subtitle, as plain text at the top of the picture. Decision 0009 has the rules.

:func:`read` says which lines of a translated track are signs or lyrics. :func:`place` finds a place for each, and
:func:`ass` writes them beside the dialogue, whose cues it never changes. Whatever is not shown as it was is counted.
:func:`keep` stores what was read, so that the same file can be made and checked again without the video.

The top holds ``ROWS`` rows and dialogue two lines at the bottom, so the two can never meet. Subtitle text is private:
it never appears in an error or in a printed object.
"""

from __future__ import annotations

import bisect
import difflib
import hashlib
import json
import re
import textwrap
import time
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal

from . import breaks, render
from .captions import _seconds, _words
from .store import Store, StoreError, _writing

VERSION = 2  # of :func:`place` and :func:`ass`. Another one makes every finished file with signs again
ROWS, WIDTH = 4, 42
LEAST = 100  # hundredths of a second that a shortened line must keep
JOIN = 10  # copies of a line at most this far apart are one: typesetting repeats a line for its shadow or each frame
PIECES = 6  # more texts of one style at the same moment are the letters or syllables of a typeset line
SUNG = 0.5  # of the words of a lyric are in the dialogue at that moment, so it is there already
AROUND = 100  # hundredths of a second

SIGN = frozenset("sign signs title titles ts typeset typesetting onscreen note notes eyecatch".split())
SONG = frozenset("song songs lyric lyrics karaoke kara opening ending insert singing OP ED".split())
ORIGINAL = frozenset("romaji romanji kanji kana furigana japanese jp jpn".split())
PARTS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")
COMMANDS = re.compile(r"(?<!\\)\{([^}]*)\}")  # a brace behind a backslash is text
DRAWING = re.compile(r"\\p[1-9]")
PLACED = re.compile(r"\\(?:pos|move)\s*\(")
SYLLABLES = re.compile(r"\\[kK][fo]?\d")
AT_TOP = re.compile(r"\\(?:an[789]|a[567](?!\d))")
LATIN = re.compile(r"[A-Za-z\u00c0-\u024f]")


@dataclass(frozen=True)
class Line:
    kind: str  # "sign" or "lyric"
    start: int  # hundredths of a second after the start of the picture
    end: int
    text: str = field(repr=False)


@dataclass(frozen=True)
class Found:
    """``left`` counts the lines that were not taken over, by reason. ``dialogue`` counts those with no mark at all.
    They are taken for dialogue of the translation, and a sign that nothing marks is among them. ``others`` are the
    doubtful and the dialogue lines themselves, for a test that looks for missed signs. They are not stored."""

    lines: tuple[Line, ...]
    left: dict[str, int]
    dialogue: int = 0
    others: tuple[Line, ...] = field(default=(), repr=False)  # of the kinds "doubtful" and "dialogue"


@dataclass(frozen=True)
class Top:
    kind: str
    start: int
    end: int
    lines: tuple[str, ...] = field(repr=False)
    row: int  # of its first line, from the top


@dataclass(frozen=True)
class Change:
    line: int  # its number among the lines that were given
    what: str  # "moved", "shortened" or "left_out"
    reason: str


def _named(style: str) -> set[str]:
    """The words of a style's name. ``OP`` and ``ED`` count only in capitals, because Ed is also somebody's name."""
    return {part if part in ("OP", "ED") else part.lower() for part in PARTS.findall(style)}


def _text(raw: str) -> str:
    """What a player shows of an event. It takes back what ``render._plain`` did to braces and backslashes."""
    text = re.sub(r"\\[Nnh]", " ", COMMANDS.sub("", raw))
    return text.replace("\\{", "{").replace("\\}", "}").replace("\\\u2060", "\\")


def read(ass: str, start: float = 0.0) -> Found:
    """The signs and lyrics of one translated track, as FFmpeg writes it. ``start`` is when the picture starts.

    A style named for songs, a music note or marked syllables mean a lyric, whatever else the style is named. After that
    a style named for signs or an exact place means a sign, but a place says nothing if the track places at least half
    of its texts. A line that is only at the top can be dialogue, so it is counted as ``doubtful`` and not shown."""
    left: Counter[str] = Counter()
    rows, others = [], []
    for entry in ass.splitlines():
        fields = entry.removeprefix("Dialogue:").split(",", 9)
        if not entry.startswith("Dialogue:") or len(fields) < 10:
            continue
        said = " ".join(COMMANDS.findall(fields[9]))
        if DRAWING.search(said):
            left["drawing"] += 1
            continue
        shown = _text(fields[9])
        sung = "♪" in shown or "♫" in shown or bool(SYLLABLES.search(said))
        text = " ".join(re.sub("[♪♫]", "", shown).split())
        text = re.sub(r"[\x00-\x1f\x7f]", "", text)  # the check before publishing refuses a file that holds one
        a, b = (round((_seconds(clock) - start) * 100) for clock in fields[1:3])
        if text and a < b:
            rows.append((fields[3].strip(), said, sung, text, a, b))
    # Some conversions place every line. Then a place says nothing.
    exact = {text for _, said, _, text, *_ in rows if PLACED.search(said)}
    told = len(exact) * 2 < len({row[3] for row in rows})
    copies = defaultdict(list)
    for style, said, sung, text, a, b in rows:
        named, placed = _named(style), bool(PLACED.search(said))  # its own place, and not that of an equal text
        if named & SONG or sung:
            kind = "lyric"
        elif named & SIGN or (told and placed):
            kind = "sign"
        else:
            doubtful = placed or AT_TOP.search(said)
            left["doubtful"] += bool(doubtful)
            others.append(Line("doubtful" if doubtful else "dialogue", a, b, text))
            continue
        if named & ORIGINAL or (any(map(str.isalpha, text)) and not LATIN.search(text)):
            left["original_language"] += 1
            continue
        copies[kind, style, text].append((a, b))
    styles, lines = defaultdict(list), []
    for (kind, style, text), times in copies.items():
        whole = []
        for a, b in sorted(times):
            if whole and a <= whole[-1][1]:
                whole[-1][1] = max(whole[-1][1], b)
            else:
                whole.append([a, b])
        styles[style] += [Line(kind, a, b, text) for a, b in whole]
    for group in styles.values():
        starts, ends = sorted(x.start for x in group), sorted(x.end for x in group)
        for line in group:
            middle = (line.start + line.end) // 2
            if bisect.bisect_right(starts, middle) - bisect.bisect_right(ends, middle) > PIECES:
                left["pieces"] += 1
            else:
                lines.append(line)
    # Two styles can hold the same text, one for its outline.
    lines.sort(key=lambda x: (x.kind, x.text, x.start, x.end))
    out: list[Line] = []
    for line in lines:
        last = out[-1] if out else None
        if last and (last.kind, last.text) == (line.kind, line.text) and line.start <= last.end + JOIN:
            out[-1] = replace(last, end=max(last.end, line.end))
        else:
            out.append(line)
    lines = tuple(sorted(out, key=lambda x: (x.start, x.end, x.kind, x.text)))
    return Found(lines, dict(+left), sum(x.kind == "dialogue" for x in others), tuple(others))


def choose(tracks: Mapping[int, str], start: float = 0.0) -> tuple[int, Found] | None:
    """The one of these translated tracks with the most signs and lyrics, and the first of equals. Never a mixture:
    two translations word the same sign differently, and it would be shown twice."""
    found = [(n, read(ass, start)) for n, ass in sorted(tracks.items())]
    return max(found, key=lambda x: len(x[1].lines), default=None)


def keep(store: Store, source: int, stream: int, found: Found) -> int:
    """Stores what was read from a subtitle stream of this source. The same answer is stored once."""
    lines = json.dumps([[x.kind, x.start, x.end, x.text] for x in found.lines], ensure_ascii=False)
    key = source, stream, lines, json.dumps({**found.left, "dialogue": found.dialogue}, sort_keys=True)
    with _writing(store.db):
        row = store._one(
            "SELECT id FROM sign_set WHERE source = ? AND stream = ? AND lines = ? AND not_taken = ?", *key
        )
        return row["id"] if row else store._add(
            "INSERT INTO sign_set (source, stream, lines, not_taken, created) VALUES (?, ?, ?, ?, ?)", *key, time.time()
        )  # fmt: skip


def kept(store: Store, number: int, source: int) -> tuple[Line, ...]:
    """The lines of one stored answer. It has to be from this very source, because another cut has other times."""
    row = store._one("SELECT lines FROM sign_set WHERE id = ? AND source = ?", number, source)
    if not row:
        raise StoreError("this source has no such signs")
    return tuple(Line(*x) for x in json.loads(row["lines"]))


def revision(lines: Sequence[Line]) -> str:
    """What these lines add to the name of ``render.revision``. Without any the file is the same, and so is its name."""
    if not lines:
        return ""
    text = json.dumps([[x.kind, x.start, x.end, x.text] for x in lines])
    return f"+top-{VERSION}-" + hashlib.sha256(text.encode()).hexdigest()[:16]


def _laid(text: str) -> tuple[str, ...] | None:
    """Its lines, or ``None`` if the top cannot hold them."""
    if (few := breaks.lines(text.split(), WIDTH, WIDTH)) is not None:
        return few
    many = textwrap.wrap(text, WIDTH, break_long_words=False, break_on_hyphens=False)
    return tuple(many) if len(many) <= ROWS and max(map(len, many)) <= WIDTH else None


def _sung(line: Line, cues: Sequence[render.Cue]) -> bool:
    words = _words(line.text)
    around = [c for c in cues if c.start < line.end + AROUND and c.end > line.start - AROUND]
    near = [w for c in around for w in _words(" ".join(c.lines))]
    blocks = difflib.SequenceMatcher(None, words, near, autojunk=False).get_matching_blocks()
    return bool(words) and sum(b.size for b in blocks) >= SUNG * len(words)


def place(
    lines: Iterable[Line], cues: Sequence[render.Cue], duration: float | None = None
) -> tuple[tuple[Top, ...], tuple[Change, ...]]:
    """Signs first and then lyrics, each as high as there is room for its whole time.

    Where there is none, a line loses time at one end, and it is left out if less than ``LEAST`` would remain. A lyric
    that the dialogue holds already is left out. One line can have several changes. ``duration`` is the
    length of the picture in seconds."""
    # Picture timestamps are in milliseconds. Round their difference to microseconds to discard
    # subtraction noise (263.931 - 0.021), then truncate to whole hundredths in decimal.
    limit = None if duration is None else int(Decimal(str(round(duration, 6))) * 100)
    taken: list[list[tuple[int, int]]] = [[] for _ in range(ROWS)]
    top, changes = [], []
    for n, line in sorted(enumerate(lines), key=lambda x: (x[1].kind != "sign", x[1].start, x[1].end, x[0])):
        start, end = max(0, line.start), line.end if limit is None else min(line.end, limit)
        rows = _laid(line.text)
        if end <= start:
            changes.append(Change(n, "left_out", "outside_the_picture"))
        elif rows is None:
            changes.append(Change(n, "left_out", "too_long"))
        elif line.kind == "lyric" and _sung(line, cues):
            changes.append(Change(n, "left_out", "in_the_dialogue"))
        else:
            best = None
            for row in range(ROWS - len(rows) + 1):
                busy = [s for r in taken[row : row + len(rows)] for s in r if s[0] < end and s[1] > start]
                before = start, min((a for a, _ in busy), default=end)
                after = max((b for _, b in busy), default=start), end
                a, b = max(before, after, key=lambda s: s[1] - s[0])
                if best is None or b - a > best[1] - best[0]:
                    best = a, b, row
            a, b, row = best
            if (a, b) != (start, end) and b - a < LEAST:
                changes.append(Change(n, "left_out", "no_room"))
                continue
            if (start, end) != (line.start, line.end):
                changes.append(Change(n, "shortened", "outside_the_picture"))
            if (a, b) != (start, end):
                changes.append(Change(n, "shortened", "no_room"))
            if row:
                changes.append(Change(n, "moved", "another_line"))
            for r in taken[row : row + len(rows)]:
                r.append((a, b))
            top.append(Top(line.kind, a, b, rows, row))
    return tuple(sorted(top, key=lambda t: (t.start, t.row))), tuple(sorted(changes, key=lambda c: c.line))


PITCH, EDGE = 50, 40  # in the 1080 lines of ``render.HEADER``
STYLES = "".join(
    f"Style: {name},Arial,44,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,{italic},0,0,100,100,0,0,1,2.5,0.8,8,60,60,"
    f"{EDGE},1\n"
    for name, italic in (("Sign", 0), ("Lyric", -1))
)


def ass(cues: Sequence[render.Cue], top: Sequence[Top] = ()) -> bytes:
    """The file of :func:`render.ass`, with the lines at the top on a second layer. Without any it is the same file.

    The events are in order of time, as FFmpeg gives them back from a video. Every row of text is
    an event with its own distance from the edge, so no player has to stack them."""
    data = render.ass(cues)
    if not top:
        return data
    head, events = data.decode().split("\n[Events]\n", 1)
    fields, *dialogue = events.removesuffix("\n").split("\n")
    rows = [(c.start, line) for c, line in zip(cues, dialogue, strict=True)]
    rows += [
        (t.start, f"Dialogue: 1,{render._clock(t.start)},{render._clock(t.end)},{t.kind.capitalize()},,0,0,"
        f"{EDGE + PITCH * (t.row + i)},,{render._plain(line)}")
        for t in top
        for i, line in enumerate(t.lines)
    ]  # fmt: skip
    rows.sort(key=lambda row: row[0])
    return f"{head}{STYLES}\n[Events]\n".encode() + "\n".join([fields, *(x for _, x in rows), ""]).encode()
