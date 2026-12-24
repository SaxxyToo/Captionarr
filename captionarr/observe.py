"""What one video file is, read from its picture and sound. Never from its path, date or size.

A fingerprint covers the compressed packets of a stream, in order. One pass over the file is enough and nothing is
decoded. Another FFmpeg version gives the same answer, and so does the same stream in MP4 instead of MKV. A stream that
was encoded again gets another fingerprint: that costs a question or a second transcription, and never reuses the wrong
words.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from dataclasses import dataclass
from fractions import Fraction

UNKNOWN_LANGUAGES = {"", "und", "mis", "mul", "zxx", "unk"}
# The picture may end a little before the length the file claims, which counts the longest stream.
SHORT_SECONDS, SHORT_SHARE = 5.0, 0.02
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


@dataclass(frozen=True)
class Audio(Stream):
    position: int  # place among the audio streams of this file
    language: str | None
    channels: int


@dataclass(frozen=True)
class Observation:
    picture: Stream
    audio: tuple[Audio, ...]


def _probe(video) -> dict:
    show = "format=duration,start_time:stream=codec_type,channels:stream_tags=language"
    args = ["ffprobe", "-v", "error", "-show_entries", show, "-of", "json", os.fspath(video)]
    done = subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL, check=False)
    if done.returncode:
        raise Unusable("unreadable", "FFprobe cannot read this file")
    return json.loads(done.stdout)


def _packets(video, count: int) -> list[Stream]:
    """One :class:`Stream` for the picture and for each of ``count`` audio streams."""
    args = ["ffmpeg", "-v", "error", "-nostdin", "-xerror", "-copyts", "-i", os.fspath(video), "-map", "0:V:0"]
    args += ["-map", "0:a"] if count else []
    args += ["-c", "copy", "-avoid_negative_ts", "disabled", "-f", "framehash", "-hash", "sha256", "-"]
    base = [Fraction(0)] * (count + 1)
    digest = [hashlib.sha256() for _ in base]
    start: list = [None] * len(base)
    end: list = [None] * len(base)
    with subprocess.Popen(
        args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True
    ) as run:
        for line in run.stdout:
            if line.startswith("#tb "):
                n, _, value = line[4:].partition(":")
                base[int(n)] = Fraction(value.strip())
            elif not line.startswith("#"):
                n, dts, pts, length, _, packet = (x.strip() for x in line.split(",")[:6])
                n, pts, length = int(n), int(pts), int(length)
                digest[n].update(packet.encode() + b"\n")
                if pts < NO_TIME:  # old AVI files give some packets only the time they are decoded at
                    pts = int(dts)
                if pts < NO_TIME:
                    continue
                start[n] = pts if start[n] is None else min(start[n], pts)
                end[n] = pts + length if end[n] is None else max(end[n], pts + length)
    if run.returncode:
        raise Unusable("unreadable", "FFmpeg cannot read this file to its end")
    if None in start:
        raise Unusable("incomplete_video", "a stream of this file is still empty")
    return [
        Stream(d.hexdigest(), round(float(a * b), 3), round(float(z * b), 3))
        for d, a, z, b in zip(digest, start, end, base, strict=True)
    ]


def _state(video) -> tuple:
    s = os.stat(video)
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns


def observe(video) -> Observation:
    """Raises :class:`Unusable` instead of describing a file that is damaged, still being copied or has no picture."""
    try:
        before = _state(video)
    except OSError as error:
        raise Unusable("unreadable", "the file cannot be opened") from error
    found = _probe(video)
    sound = [s for s in found.get("streams", []) if s["codec_type"] == "audio"]
    if not any(s["codec_type"] == "video" for s in found.get("streams", [])):
        raise Unusable("no_picture", "the file has no picture")
    picture, *audio = _packets(video, len(sound))
    first, claimed = (float(found["format"].get(k) or 0) for k in ("start_time", "duration"))
    if claimed <= 0:
        raise Unusable("incomplete_video", "the file does not say how long it is, so half a copy would not be noticed")
    if first + claimed - picture.end > max(SHORT_SECONDS, SHORT_SHARE * claimed):
        raise Unusable("incomplete_video", "the picture ends long before the length the file claims")
    try:
        after = _state(video)
    except OSError as error:
        raise Unusable("incomplete_video", "the file went away while it was read") from error
    if after != before:
        raise Unusable("incomplete_video", "the file changed while it was read")
    tracks = []
    for n, (s, a) in enumerate(zip(sound, audio, strict=True)):
        language = s.get("tags", {}).get("language", "").strip().lower()
        language = None if language in UNKNOWN_LANGUAGES else language
        tracks.append(Audio(a.fingerprint, a.start, a.end, n, language, int(s.get("channels") or 0)))
    return Observation(picture, tuple(tracks))
