"""Plain-text SRT for the validated cue sequence (C25).

The cues are the same ``render.Cue`` values that produced the ASS bytes: their
centisecond start/end become SRT milliseconds, their lines become the text, and
nothing here groups, times or rewrites words. UTF-8 without BOM, LF line endings,
one blank line between numbered blocks. Text is written as plain characters, not
ASS override markup.
"""

from __future__ import annotations

from collections.abc import Sequence

from .render import Cue

# Spoken text is written as it is. SRT has no standard escape; a subtitle line
# that literally looks like markup such as ``<i>`` may be treated as a tag by a
# player. Recognized dialogue rarely contains it; the limit is recorded in
# docs/ARCHITECTURE.md.


class FormatError(Exception):
    pass


def _clock(centiseconds: int) -> str:
    if type(centiseconds) is not int or centiseconds < 0:
        raise FormatError("a cue time must be a non-negative whole centisecond")
    milliseconds = centiseconds * 10
    hours, rest = divmod(milliseconds, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    seconds, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def srt(cues: Sequence[Cue]) -> bytes:
    """The SRT bytes for a validated cue sequence, in order, unchanged."""
    blocks = []
    for number, cue in enumerate(cues, 1):
        if type(cue.start) is not int or type(cue.end) is not int or not cue.start < cue.end:
            raise FormatError("a cue must have an increasing start and end")
        if any("\r" in line or "\n" in line for line in cue.lines):
            raise FormatError("a cue line must not contain a line break")
        text = "\n".join(cue.lines) if cue.lines else ""
        blocks.append(f"{number}\n{_clock(cue.start)} --> {_clock(cue.end)}\n{text}\n")
    return "".join(
        block + ("\n" if index < len(blocks) - 1 else "") for index, block in enumerate(blocks)
    ).encode("utf-8")
