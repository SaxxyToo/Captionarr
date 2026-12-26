"""What one video file is, read from its picture and sound. Never from its path, date or size.

A fingerprint covers the compressed packets of a stream, in order. One pass over the file is enough and nothing is
decoded. Another FFmpeg version gives the same answer, and so does the same stream in MP4 instead of MKV. A stream that
was encoded again gets another fingerprint: that costs a question or a second transcription, and never reuses the wrong
words. When the packets play is kept beside the fingerprint, because the same sound with a gap in it needs other times.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import subprocess
import threading
from dataclasses import dataclass, field
from fractions import Fraction

from .languages import language

# The picture may end a little before the end the file claims, which is that of its longest picture or sound.
SHORT_SECONDS, SHORT_SHARE = 5.0, 0.02
# A damaged file can hold FFmpeg up for ever. Reading one gets this long, and a second for every MiB, which is far more
# than a slow network drive takes.
PATIENCE, SLOWEST = 120.0, 1 << 20
MARK_EVERY = 100  # packets, a few seconds of sound or picture
NO_TIME = -(2**62)  # FFmpeg writes a number far below this for "no time"


class Unusable(Exception):
    """The file cannot be identified now. ``reason`` is a fixed word; the message never holds a path."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class Stream:
    fingerprint: str
    start: float
    end: float
    marks: tuple[int, ...]  # milliseconds from the start to every 100th packet, and to the end


@dataclass(frozen=True)
class Audio(Stream):
    position: int  # place among the audio streams of this file
    language: str | None
    channels: int
    # What the file says about the sound. It identifies nothing, is never stored, and a title stays out of messages.
    title: str = field(default="", repr=False)
    default: bool = False
    comment: bool = False
    descriptive: bool = False


@dataclass(frozen=True)
class Observation:
    picture: Stream
    audio: tuple[Audio, ...]
    state: tuple = field(default=(), compare=False, repr=False)  # of the file, as from :func:`state`
    fps: float | None = field(default=None, compare=False)


def _picture_rate(stream: dict) -> float | None:
    """Average picture rate for layout. FFprobe uses 0/0 when the rate is unknown."""
    try:
        rate = float(Fraction(stream["avg_frame_rate"]))
    except (KeyError, TypeError, ValueError, ZeroDivisionError, OverflowError):
        return None
    return rate if rate > 0 else None


def patience(video) -> float:
    try:
        return PATIENCE + os.stat(video).st_size / SLOWEST
    except OSError:  # FFmpeg says that itself
        return PATIENCE


def run(args: list[str], video, more: float = 0.0) -> subprocess.CompletedProcess:
    """Runs FFmpeg or FFprobe on this file, and stops it if it takes too long. ``more`` seconds are for work that
    depends on more than the size of the file."""
    limit = patience(video) + more
    try:
        return subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL, check=False, timeout=limit)
    except subprocess.TimeoutExpired:
        pass  # not kept as the cause, because it holds the path
    raise Unusable("too_slow", "reading this file took too long")


def _probe(video) -> dict:
    show = "format=format_name,duration,start_time:stream=codec_type,channels,avg_frame_rate,start_time,duration:stream_tags"
    show += ":stream_disposition=attached_pic,default,comment,visual_impaired,descriptions"
    args = ["ffprobe", "-v", "error", "-show_entries", show, "-of", "json", video]
    done = run(args, video)
    if done.returncode:
        raise Unusable("unreadable", "FFprobe cannot read this file")
    return json.loads(done.stdout)


@contextlib.contextmanager
def _stopped_after(seconds: float, running: subprocess.Popen):
    """Stops a program whose output is read as it comes. The event tells whether that happened."""
    late = threading.Event()

    def stop():
        late.set()
        running.kill()

    timer = threading.Timer(seconds, stop)
    timer.daemon = True
    timer.start()
    try:
        yield late
    finally:
        timer.cancel()


def _packets(video, count: int) -> list[Stream]:
    """One :class:`Stream` for the picture and for each of ``count`` audio streams."""
    args = ["ffmpeg", "-v", "error", "-nostdin", "-xerror", "-copyts", "-i", video, "-map", "0:V:0"]
    args += ["-map", "0:a"] if count else []
    args += ["-c", "copy", "-avoid_negative_ts", "disabled", "-f", "framehash", "-hash", "sha256", "-"]
    base = [Fraction(0)] * (count + 1)
    digest = [hashlib.sha256() for _ in base]
    start: list = [None] * len(base)
    end: list = [None] * len(base)
    marks: list = [[] for _ in base]
    count_of = [0] * len(base)
    limit = patience(video)
    with (
        subprocess.Popen(
            args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True
        ) as reading,
        _stopped_after(limit, reading) as late,
    ):
        for line in reading.stdout:
            if line.startswith("#tb "):
                n, _, value = line[4:].partition(":")
                base[int(n)] = Fraction(value.strip())
            elif not line.startswith("#"):
                n, dts, pts, length, _, packet = (x.strip() for x in line.split(",")[:6])
                n, pts, length = int(n), int(pts), int(length)
                digest[n].update(packet.encode() + b"\n")
                if pts < NO_TIME:  # old AVI files give some packets only the time they are decoded at
                    pts = int(dts)
                count_of[n] += 1
                if pts < NO_TIME:
                    continue
                if count_of[n] % MARK_EVERY == 0:
                    marks[n].append(pts)
                start[n] = pts if start[n] is None else min(start[n], pts)
                end[n] = pts + length if end[n] is None else max(end[n], pts + length)
    if late.is_set() and reading.returncode:
        raise Unusable("too_slow", "reading this file took too long")
    if reading.returncode:
        raise Unusable("unreadable", "FFmpeg cannot read this file to its end")
    if None in start:
        raise Unusable("incomplete_video", "a stream of this file is still empty")
    return [
        Stream(
            d.hexdigest(),
            round(float(a * b), 3),
            round(float(z * b), 3),
            tuple(round((m - a) * b * 1000) for m in (*times, z)),
        )
        for d, a, z, b, times in zip(digest, start, end, base, marks, strict=True)
    ]


def _number(value) -> float:
    try:
        return float(value or 0)
    except ValueError:  # "N/A"
        return 0.0


def _length(stream: dict, matroska: bool) -> float:
    """The seconds a stream says it has, or 0. Matroska keeps them in a tag, as a clock time."""
    if not matroska:
        return _number(stream.get("duration"))
    tags = stream.get("tags", {})  # MKVToolNix can add a language to the name of the tag
    value = tags.get("DURATION") or next((v for k, v in tags.items() if k.startswith("DURATION-")), "")
    hours, minutes, seconds = ["0", "0", *value.split(":")][-3:]
    return _number(hours) * 3600 + _number(minutes) * 60 + _number(seconds)


def _claimed_end(found: dict) -> float:
    """When the picture and the sound should end, or 0 when the file does not say how long it is.

    The length of the whole file also counts subtitles, and one of those may go on long after the picture. So what the
    picture and the sound say about themselves counts, if all of them do. It never makes the end later."""
    whole, matroska = _number(found["format"].get("duration")), "matroska" in found["format"].get("format_name", "")
    if whole <= 0:
        return 0.0
    if not matroska:  # Matroska counts its length from zero, other files from their own start
        whole += _number(found["format"].get("start_time"))
    ends = []
    for s in found["streams"]:
        if s["codec_type"] not in ("video", "audio") or s.get("disposition", {}).get("attached_pic"):
            continue
        length = _length(s, matroska)
        if length <= 0:
            return whole
        ends.append(length if matroska else _number(s.get("start_time")) + length)
    return min(whole, max(ends))


def state(video) -> tuple:
    """Changes with the file. It tells whether this is still the file that was observed, and identifies nothing."""
    s = os.stat(video)
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns


def observe(video) -> Observation:
    """Raises :class:`Unusable` instead of describing a file that is damaged, still being copied or has no picture."""
    video = os.path.abspath(video)  # FFmpeg takes "part 1: name.mkv" for a protocol
    try:
        before = state(video)
    except OSError as error:
        raise Unusable("unreadable", "the file cannot be opened") from error
    found = _probe(video)
    sound = [s for s in found.get("streams", []) if s["codec_type"] == "audio"]
    pictures = [s for s in found.get("streams", []) if s["codec_type"] == "video"]
    if all(s.get("disposition", {}).get("attached_pic") for s in pictures):  # a cover is not a picture
        raise Unusable("no_picture", "the file has no picture")
    picture, *audio = _packets(video, len(sound))
    claimed = _claimed_end(found)
    if claimed <= 0:
        raise Unusable("incomplete_video", "the file does not say how long it is, so half a copy would not be noticed")
    if claimed - picture.end > max(SHORT_SECONDS, SHORT_SHARE * _number(found["format"].get("duration"))):
        raise Unusable("incomplete_video", "the picture ends long before the length the file claims")
    try:
        after = state(video)
    except OSError as error:
        raise Unusable("incomplete_video", "the file went away while it was read") from error
    if after != before:
        raise Unusable("incomplete_video", "the file changed while it was read")
    tracks = []
    for n, (s, a) in enumerate(zip(sound, audio, strict=True)):
        tags, marks = s.get("tags", {}), s.get("disposition", {})
        tracks.append(
            Audio(
                *(a.fingerprint, a.start, a.end, a.marks, n, language(tags.get("language")), int(s.get("channels") or 0)),
                title=str(tags.get("title") or ""),
                default=bool(marks.get("default")),
                comment=bool(marks.get("comment")),
                descriptive=bool(marks.get("visual_impaired") or marks.get("descriptions")),
            )
        )
    main = next(s for s in pictures if not s.get("disposition", {}).get("attached_pic"))
    return Observation(picture, tuple(tracks), before, fps=_picture_rate(main))
