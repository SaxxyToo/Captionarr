"""Are two audio streams of one video the same spoken dub, mixed or encoded in another way?

Six minutes of both are cut into windows of ten seconds, and the levels in the band of voices are compared. Music is the
same in every language, so the windows that agree least decide: people talk there. Only a clear yes is ever answered.
Two dubs can be alike in music and timing, so a low result stays a question and never means "another dub".
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from itertools import accumulate
from operator import mul

from .observe import Observation, state
from .selection import Selection, select
from .store import Store

RATE, FRAME = 8000, 400  # 20 levels a second
START, LENGTH = 300, 360  # seconds, behind most openings
BANDS = (300, 420, 580, 790, 1070, 1450, 1950, 2600)  # Hz
WINDOW = 200  # levels, ten seconds
SHIFT = 40  # levels to either side. Two mixes may start up to two seconds apart
LEAST = 12  # windows
SAME = 0.8  # of 75 pairs in two languages the highest reached 0.71 (#69)
BY = "sound"
LEVEL = re.compile(r"astats\.\d+\.RMS_level=(\S+)")
SILENT = -70.0  # dB. Quieter differences are noise


def _levels(video: str, position: int, channels: int, start: float) -> list[list[float]] | None:
    """The level of each band over time, or ``None`` if FFmpeg cannot tell."""
    n = len(BANDS)
    voice = "pan=mono|c0=FC," if channels >= 6 else ""  # the centre holds the voices
    chain = f"[0:a:{position}]{voice}aresample={RATE},aformat=sample_fmts=fltp:channel_layouts=mono,asplit={n}"
    chain += "".join(f"[i{k}]" for k in range(n)) + ";"
    chain += "".join(f"[i{k}]bandpass=f={f}:width_type=o:w=0.45[o{k}];" for k, f in enumerate(BANDS))
    chain += "".join(f"[o{k}]" for k in range(n)) + f"amerge=inputs={n},asetnsamples={FRAME}:p=0,"
    chain += "astats=metadata=1:reset=1:measure_perchannel=RMS_level:measure_overall=none,ametadata=print:file=-"
    args = ["ffmpeg", "-v", "error", "-nostdin", "-filter_complex_threads", "1", "-threads", "1"]
    args += ["-ss", str(start), "-t", str(LENGTH), "-i", video]
    done = subprocess.run(
        [*args, "-filter_complex", chain, "-f", "null", os.devnull],
        capture_output=True, stdin=subprocess.DEVNULL, check=False, text=True,
    )  # fmt: skip
    found = [max(SILENT, float(x)) if x not in ("-inf", "nan") else SILENT for x in LEVEL.findall(done.stdout)]
    if done.returncode or len(found) % n:
        return None
    return [found[k::n] for k in range(n)]


def agreement(a: list[list[float]], b: list[list[float]]) -> float | None:
    """How alike the least alike tenth of the windows is, at the shift that fits best. From -1 to 1."""
    count = min(len(a[0]), len(b[0]))

    def sums(rows):
        return [(list(accumulate(r, initial=0.0)), list(accumulate((x * x for x in r), initial=0.0))) for r in rows]

    first, second, best = sums(a), sums(b), None
    for shift in range(-SHIFT, SHIFT + 1):
        i, j = max(0, shift), max(0, -shift)
        found = []
        for at in range(0, count - abs(shift) - WINDOW + 1, WINDOW):
            p, q, both, mine, theirs = i + at, j + at, 0.0, 0.0, 0.0
            for x, y, (sx, xx), (sy, yy) in zip(a, b, first, second, strict=True):
                mx, my = sx[p + WINDOW] - sx[p], sy[q + WINDOW] - sy[q]
                both += sum(map(mul, x[p : p + WINDOW], y[q : q + WINDOW])) - mx * my / WINDOW
                mine += xx[p + WINDOW] - xx[p] - mx * mx / WINDOW
                theirs += yy[q + WINDOW] - yy[q] - my * my / WINDOW
            if mine > WINDOW and theirs > WINDOW:  # not silent in one of them
                found.append(both / (mine * theirs) ** 0.5)
            elif mine > WINDOW or theirs > WINDOW:
                found.append(0.0)
        found.sort()
        if len(found) >= LEAST and (best is None or found[len(found) // 2] > best[0]):
            best = found[len(found) // 2], found[len(found) // 10]
    return best and best[1]


def levels(video, seen: Observation, position: int) -> list[list[float]] | None:
    """What :func:`agreement` needs of one stream of an observed video, or ``None`` if it cannot be had."""
    video = os.path.abspath(video)
    length = seen.picture.end - seen.picture.start
    start = max(0.0, min(START, (length - LENGTH) / 2))
    try:
        if state(video) != seen.state:  # another file by now
            return None
        found = _levels(video, position, seen.audio[position].channels, start)
        return found if state(video) == seen.state else None
    except OSError:
        return None


def settle(store: Store, source: int, video, seen: Observation) -> Selection:
    """The selection after listening to the pairs that nobody compared. What a person answered is left alone."""
    found = select(store, source, seen)
    recordings, heard = store.recordings(source), {}
    for a, b in found.unsure:
        one, two = recordings[a], recordings[b]
        if store.compare(one, two) != "unknown" or store.answered(one, two):
            continue
        for n in (a, b):
            if n not in heard:
                heard[n] = levels(video, seen, n)
        share = agreement(heard[a], heard[b]) if heard[a] and heard[b] else None
        if share is not None and share >= SAME:
            evidence = json.dumps({"likeness": round(share, 3), "limit": SAME})
            store.answer(one, two, "same", BY, evidence, if_open=True)  # a person may have answered meanwhile
    return select(store, source, seen)
