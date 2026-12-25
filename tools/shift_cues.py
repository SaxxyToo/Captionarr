"""Moves every cue of a subtitle file later by one fixed amount, and changes nothing else.

This exists for one kind of comparison: does a set of captions agree better with the reference if its starts come
later? Shifting at the subtitle level, after the layout, keeps every card, every line break, every word and every
style exactly as they were, so the two files differ in one thing only. Shifting word times instead and laying out
again would change the cards as well, and a result could then be about the layout rather than the times.

    python3 -B tools/shift_cues.py captions.ass --by 300 --out shifted.ass

Two rules, both to keep the comparison honest:

* **The amount is a whole centisecond**, because the format stores hundredths of a second. A shift of 5 ms is
  refused rather than rounded: rounding would make the file differ by an amount nobody chose.
* **A cue that would begin before zero is refused**, unless ``--clamp`` is given, in which case it is moved to zero
  and counted, so a reader can see that the shift was not uniform.

Nothing else about a file is touched: every line that is not a ``Dialogue:`` line is written back byte for byte,
and a ``Dialogue:`` line differs only in its two time fields.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import pathlib
import re
import tempfile
import sys

HEADER = "[Events]"
DIALOGUE = "Dialogue:"
CLOCK = re.compile(r"^(\d+):(\d\d):(\d\d)\.(\d\d)$")


class Refused(Exception):
    """The shift cannot be done as asked. The message says which line, and never a private path."""


def centiseconds(clock: str) -> int:
    """The time of a cue, in hundredths of a second, as the format stores it."""
    found = CLOCK.match(clock.strip())
    if not found:
        raise Refused("a cue time is not h:mm:ss.cc")
    hours, minutes, seconds, hundredths = (int(one) for one in found.groups())
    return ((hours * 60 + minutes) * 60 + seconds) * 100 + hundredths


def clock(centisecond: int) -> str:
    """The text of a cue time. The same shape the renderer writes."""
    if centisecond < 0:
        raise Refused("a cue time cannot be before zero")
    seconds, hundredths = divmod(centisecond, 100)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}.{hundredths:02d}"


def shifted(text: str, by: int, clamp: bool) -> tuple[str, int, int]:
    """The whole file with every cue moved later. Returns the text, how many cues moved, how many were clamped."""
    if HEADER not in text:
        raise Refused("this file has no [Events] section, so it is not a subtitle file this tool understands")
    out, moved, held = [], 0, 0
    for line in text.splitlines(keepends=True):
        bare = line.rstrip("\r\n")
        if not bare.startswith(DIALOGUE):
            out.append(line)
            continue
        fields = bare.removeprefix(DIALOGUE).split(",", 9)
        if len(fields) < 10:
            raise Refused(f"a caption line has {len(fields)} fields where ten are expected")
        start, end = centiseconds(fields[1]) + by, centiseconds(fields[2]) + by
        if start < 0:
            if not clamp:
                raise Refused("a caption would begin before zero; say --clamp to move it to zero instead")
            start, held = 0, held + 1
        if end <= start:
            raise Refused("a caption would end before it begins")
        fields[1], fields[2] = clock(start), clock(end)
        ending = line[len(bare):]
        out.append(DIALOGUE + ",".join(fields) + ending)
        moved += 1
    if not moved:
        raise Refused("no caption line was found, so there is nothing to move")
    return "".join(out), moved, held


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Move every cue later by one fixed amount, and nothing else.")
    parser.add_argument("caption", type=pathlib.Path, help="a subtitle file to read")
    parser.add_argument("--by", type=int, required=True, help="milliseconds, a whole centisecond, positive or negative")
    parser.add_argument("--out", type=pathlib.Path, help="where to write it; the input is never overwritten")
    parser.add_argument("--clamp", action="store_true", help="move a cue that would begin before zero to zero")
    said = parser.parse_args(argv)
    if said.by % 10:
        print("refused: --by must be a whole centisecond, so a multiple of 10 milliseconds", file=sys.stderr)
        return 1
    out = said.out or said.caption.with_name(f"{said.caption.stem}.shifted{said.caption.suffix}")
    if out.resolve() == said.caption.resolve():
        print("refused: the output would be the input; give --out another name", file=sys.stderr)
        return 1
    try:
        raw = said.caption.read_bytes()
        text = raw.decode("utf-8")
        moved_text, moved, held = shifted(text, said.by // 10, said.clamp)
    except Refused as error:
        print(f"refused: {error}", file=sys.stderr)
        return 1
    except (OSError, UnicodeDecodeError):
        print("refused: the subtitle file cannot be read", file=sys.stderr)
        return 1
    written = moved_text.encode("utf-8")
    # Write beside the target and rename over it: a name can be a hard link to a seeded original, and writing in
    # place would change that other file too. The bytes are the ones read, so a CRLF file stays CRLF.
    # An exclusive temporary file beside the destination, with a name nobody can predict: a fixed staging name is
    # itself a file, so an input or a stranger with that name would be read from or written over. Only the file this
    # call created is ever cleaned up.
    handle = None
    try:
        handle, staging = tempfile.mkstemp(prefix=f".{out.name}.", suffix=".writing", dir=str(out.parent))
        with os.fdopen(handle, "wb") as opened:
            handle = None  # the context manager owns it now
            opened.write(written)
        os.replace(staging, out)
    except OSError:
        if handle is not None:
            os.close(handle)
        if "staging" in locals():
            pathlib.Path(staging).unlink(missing_ok=True)
        print("refused: the moved file cannot be written", file=sys.stderr)
        return 1
    digest = hashlib.sha256(written).hexdigest()
    print(f"moved {moved} cues by {said.by} ms" + (f", {held} held at zero" if held else ""))
    print(f"sha256 {digest[:16]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
