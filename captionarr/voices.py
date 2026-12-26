"""Where somebody else starts to speak, as a translated subtitle of the same video tells it.

A translation can say who speaks in three ways: the ``Name`` field of a line, a label (``MIRA:`` or ``[Mira]``) and a
dash before each speaker's line. Names are only compared. They are never shown, stored or printed.

The words of a translation are not those of the dub, so only time joins the two: a sentence as heard belongs to whoever
has the most of its time. A change is told only between two neighbouring sentences whose speakers are both known. A
pause alone never tells one.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from .captions import _seconds
from .recognition import Word
from .repair import _ends
from .signs import COMMANDS, DRAWING, SIGN, SONG, _named

SPEAKERS, SHARE = 3, 0.6  # names in the ``Name`` field count from so many, on at least this share of the lines
FAR = 3.0  # seconds between two sentences. Further apart they never share a subtitle

DASH = re.compile(r"\s*[-‐-―]\s*(?=\S)")
LABEL = re.compile(r"\s*(?:\[([^\]]{2,30})\]|([A-Z][A-Z0-9 .'&-]{1,28}):)(?=\s|$)")
# What a name field or a label holds besides a person
NOBODY = re.compile(
    r"(?:signs?|text|titles?|caption|narrat\w*|notes?|songs?|op|ed|lyrics?|default|main|italics?|top|alt|on.?screen"
    r"|credits?|eyecatch|next|preview|actor|name|dialogue)(?:\b|_|\d)|[\W\d_]+$",
    re.I,
)
SOUND = re.compile(r"(?:s|ing|ed)$|\b(?:music|both|all|crowd|door|bell|phone|laughter)\b", re.I)  # "[door slams]"


@dataclass(frozen=True)
class Said:
    """What one person says in one line. ``who`` is a name, a number for a dashed line, or ``None``."""

    start: float
    end: float
    who: str | int | None = field(repr=False)


def _person(name: str) -> str | None:
    name = " ".join(name.split()).casefold()
    return name if name and not NOBODY.match(name) else None


def read(ass: str, start: float = 0.0) -> tuple[Said, ...]:
    """The dialogue of one translated track, as FFmpeg writes it, cut where a dash or a label starts somebody new.
    ``start`` is when the picture starts."""
    rows = []
    for entry in ass.splitlines():
        fields = entry.removeprefix("Dialogue:").split(",", 9)
        if not entry.startswith("Dialogue:") or len(fields) < 10 or _named(fields[3]) & (SIGN | SONG):
            continue
        if DRAWING.search(" ".join(COMMANDS.findall(fields[9]))):
            continue
        text = [line for line in re.split(r"\\[Nn]", COMMANDS.sub("", fields[9])) if line.strip()]
        if text:
            rows.append((_seconds(fields[1]) - start, _seconds(fields[2]) - start, _person(fields[4]), text))
    named = [who for _, _, who, _ in rows if who]
    use = len(set(named)) >= SPEAKERS and len(named) >= SHARE * len(rows)
    out, dashes = [], 0
    for a, b, name, text in rows:
        parts: list[list] = []  # how many letters, who, whether a dash is before it
        for line in text:
            dash = DASH.match(line)
            line = line[dash.end() :] if dash else line
            label = LABEL.match(line)
            who = _person(label[1] or label[2]) if label else None
            if label and label[1] and SOUND.search(label[1]):
                who = None
            if parts and not dash and who is None:
                parts[-1][0] += len(line)
            else:
                parts.append([len(line), who, bool(dash)])
        if len(parts) > 1 and any(dash for *_, dash in parts[1:]):
            for part in parts:
                dashes += 1
                part[1] = part[1] or dashes
        elif len(parts) == 1 and use:
            parts[0][1] = parts[0][1] or name
        whole, at = sum(size for size, *_ in parts), a
        for size, who, _ in parts:
            out.append(Said(at, at := at + (b - a) * size / whole, who))
    return tuple(sorted(out, key=lambda s: (s.start, s.end)))


def choose(tracks: Iterable[Sequence[Said]]) -> Sequence[Said]:
    """The track that tells the most, and the first of equals. Never a mixture: two tracks name people differently."""
    return max(tracks, key=lambda said: sum(s.who is not None for s in said), default=())


def turns(words: Sequence[Word], said: Sequence[Said]) -> tuple[int, ...]:
    """The numbers of the words with which somebody else starts to speak."""
    sentences, first = [], 0
    for n, word in enumerate(words):
        if _ends(word) or n == len(words) - 1:
            timed = [w for w in words[first : n + 1] if w.start is not None]
            if timed:
                start, end, time = timed[0].start, max(w.end for w in timed), Counter()
                for s in said:
                    if s.start >= end:
                        break
                    if s.end > start:
                        time[s.who] += min(end, s.end) - max(start, s.start)
                sentences.append((first, start, end, max(time, key=time.__getitem__) if time else None))
            first = n + 1
    return tuple(
        b[0]
        for a, b in zip(sentences, sentences[1:])
        if None not in (a[3], b[3]) and a[3] != b[3] and b[1] - a[2] < FAR
    )


def numbered(words: Sequence[Word], changes: Iterable[int]) -> dict[int, int]:
    """``voices`` for :func:`render.shown`: a number for each word that rises with every change."""
    changes, voice, out = set(changes), 0, {}
    for n in range(len(words)):
        voice += n in changes
        out[n] = voice
    return out
