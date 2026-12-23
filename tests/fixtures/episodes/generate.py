"""Builds the made-up episodes of ``matrix.json`` with FFmpeg, and measures them again.

    python3 -m tests.fixtures.episodes.generate EMPTY_FOLDER

Nothing is downloaded and no real media is read. Python's standard library and FFmpeg are enough.

Each word of a script is a tone. Its pitch comes from its place in the script, so :func:`heard_words` can listen to a
finished file and tell which word is where. In surround audio the words are in the centre channel only and every other
channel holds a steady tone, like music.
"""

from __future__ import annotations

import array
import functools
import hashlib
import json
import math
import os
import pathlib
import subprocess
import sys
import tempfile
import wave

MATRIX = pathlib.Path(__file__).with_name("matrix.json")
CENTRE = 2  # FL FR FC LFE BL BR
PEAK = 12000
FADE = 0.004  # seconds; no clicks at the edges of a word
WORD_GAP = 0.02  # silence this long ends a word
SIDECAR = ".eng.ass"
PARTIAL = ".eng.ass.partial"


def load(path: pathlib.Path = MATRIX) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def pitch(position: int) -> int:
    return 400 + 50 * position


def _run(*args) -> bytes:
    done = subprocess.run([str(a) for a in args], capture_output=True, check=False)
    if done.returncode:
        raise RuntimeError(f"{args[0]} failed: {done.stderr.decode('utf-8', 'replace')[-500:]}")
    return done.stdout


# --- building ---------------------------------------------------------------------------------------------------------


@functools.lru_cache(maxsize=16)
def _speech(words: tuple, rate: int, seconds: float) -> array.array:
    out = array.array("h", bytes(2 * round(rate * seconds)))
    for n, (start, end) in enumerate(words):
        a, b, step = round(start * rate), round(end * rate), 2 * math.pi * pitch(n) / rate
        for i in range(a, b):
            edge = min(1.0, (i - a + 1) / (FADE * rate), (b - i) / (FADE * rate))
            out[i] = round(PEAK * edge * math.sin(step * (i - a) + 0.5))
    return out


def _write_audio(path: pathlib.Path, script: list, channels: int, rate: int, seconds: float) -> None:
    speech = _speech(tuple((w[0], w[1]) for w in script), rate, seconds)
    mixed = array.array("h", bytes(2 * channels * len(speech)))
    if channels == 2:
        mixed[0::2] = speech
        mixed[1::2] = speech
    else:
        music = array.array("h", (round(3000 * math.sin(2 * math.pi * 110 * i / rate)) for i in range(len(speech))))
        for c in range(channels):
            mixed[c::channels] = speech if c == CENTRE else music
    if sys.byteorder == "big":
        mixed.byteswap()
    with wave.open(str(path), "wb") as f:
        f.setnchannels(channels)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(mixed.tobytes())


def _clock(seconds: float) -> str:
    cs = round(seconds * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02}:{cs // 100 % 60:02}.{cs % 100:02}"


def ass(events: list) -> str:
    """``[start, end, speaker, text]`` lines as an ASS file."""
    lines = [f"Dialogue: 0,{_clock(a)},{_clock(b)},Default,{who},0,0,0,,{text}" for a, b, who, text in events]
    return "\n".join(
        [
            "[Script Info]",
            "ScriptType: v4.00+",
            "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize",
            "Style: Default,Arial,20",
            "",
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
            *lines,
            "",
        ]
    )


def _build_source(matrix: dict, name: str, target: pathlib.Path) -> None:
    source, seconds, rate = matrix["sources"][name], matrix["duration"], matrix["sample_rate"]
    with tempfile.TemporaryDirectory() as tmp:
        work = pathlib.Path(tmp)
        picture = f"color=c={source['picture']}:s=64x36:r={matrix['frame_rate']}:d={seconds}"
        inputs, maps, tags = ["-f", "lavfi", "-i", picture], ["-map", "0:v"], []
        for n, a in enumerate(source["audio"]):
            _write_audio(work / f"{n}.wav", matrix["scripts"][a["script"]], a["channels"], rate, seconds)
            inputs += ["-channel_layout", "stereo" if a["channels"] == 2 else "5.1", "-i", work / f"{n}.wav"]
            maps += ["-map", f"{n + 1}:a"]
            tags += [f"-metadata:s:a:{n}", f"language={a['language']}"]
        for n, key in enumerate(source["subtitles"]):
            sub = matrix["subtitles"][key]
            (work / f"{n}.ass").write_text(ass(sub["events"]), encoding="utf-8")
            inputs += ["-i", work / f"{n}.ass"]
            maps += ["-map", f"{len(source['audio']) + n + 1}:s"]
            tags += [f"-metadata:s:s:{n}", f"language={sub['language']}", f"-metadata:s:s:{n}", f"title={sub['title']}"]
        exact = ["-fflags", "+bitexact", "-flags:v", "+bitexact", "-flags:a", "+bitexact", "-map_metadata", "-1"]
        codecs = ["-c:v", "ffv1", "-c:a", "flac", "-c:s", "ass"]
        _run("ffmpeg", "-v", "error", "-nostdin", *inputs, *maps, *codecs, *exact, *tags, "-f", "matroska", target)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build(folder, matrix: dict | None = None) -> dict:
    """Every case in its own folder below ``folder``, which must be empty or missing. Returns ``{case id: files}``.

    ``record`` is what an application would remember of an earlier delivery: which source it was made from and the digest
    of the bytes it wrote. It is returned and never written beside the video."""
    matrix, root = matrix or load(), pathlib.Path(folder)
    if root.exists() and any(root.iterdir()):
        raise FileExistsError("the folder for the made-up episodes must be empty")
    built, made = {}, {}
    for case in matrix["cases"]:
        video = root / case["id"] / case["file"]
        video.parent.mkdir(parents=True)
        if case["source"] not in made:
            _build_source(matrix, case["source"], video)
            made[case["source"]] = video.read_bytes()
        whole = made[case["source"]]
        video.write_bytes(whole[: round(len(whole) * case.get("keep_bytes", 1))])
        files = {
            "video": video,
            "sidecar": video.with_suffix(SIDECAR),
            "partial": video.with_suffix(PARTIAL),
            "record": None,
        }
        if "hardlink" in case:
            files["link"] = video.parent / case["hardlink"]
            files["link"].parent.mkdir()
            os.link(video, files["link"])
        if "delivered_from" in case:
            dub = next(a for a in matrix["sources"][case["delivered_from"]]["audio"] if a["language"] == "eng")
            words = matrix["scripts"][dub["script"]]
            delivered = ass([[w[0], w[1], w[2], w[3]] for w in words]).encode()
            files["record"] = {"source": case["delivered_from"], "sha256": sha256(delivered)}
            if case["sidecar"] == "as-delivered":
                files["sidecar"].write_bytes(delivered)
            elif case["sidecar"] == "edited":
                files["sidecar"].write_bytes(delivered.replace(b"lantern", b"torch"))
            if case.get("partial_write"):
                files["partial"].write_bytes(delivered[: len(delivered) // 2])
        built[case["id"]] = files
    return built


# --- measuring --------------------------------------------------------------------------------------------------------


def streams(video) -> list[dict]:
    """What the container says about its streams, in order. No path, date or size."""
    fields = "stream=codec_type,channels:stream_tags=language,title"
    found = json.loads(_run("ffprobe", "-v", "error", "-show_entries", fields, "-of", "json", video))["streams"]
    return [
        {
            "kind": s["codec_type"],
            "channels": s.get("channels"),
            "language": s.get("tags", {}).get("language"),
            "title": s.get("tags", {}).get("title"),
        }
        for s in found
    ]


def lengths(video) -> tuple[float, float]:
    """Seconds the file claims to last, and seconds of picture that are really in it.

    FFmpeg decodes a half-copied Matroska file without any error, so only this difference gives it away."""
    claimed = _run("ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", video)
    shown = "packet=pts_time,duration_time"
    packets = _run("ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", shown, "-of", "csv=p=0", video)
    ends = [sum(float(x) for x in line.split(",")[:2]) for line in packets.decode().split()]
    return float(claimed), max(ends, default=0.0)


def evidence(video) -> list[dict]:
    """:func:`streams` with a digest of what each one decodes to. Two copies of an episode give the same evidence."""
    out, seen = streams(video), {}
    for s in out:
        n = seen[s["kind"]] = seen.get(s["kind"], -1) + 1
        pick = ["ffmpeg", "-v", "error", "-xerror", "-nostdin", "-i", video, "-map", f"0:{s['kind'][0]}:{n}"]
        if s["kind"] == "subtitle":
            text = _run(*pick, "-f", "ass", "-").decode("utf-8")
            s["sha256"] = sha256("\n".join(x for x in text.splitlines() if x.startswith("Dialogue:")).encode())
        else:
            s["sha256"] = _run(*pick, "-f", "hash", "-hash", "sha256", "-").decode().strip().rpartition("=")[2]
    return out


def heard_words(video, audio: int, rate: int = 48000) -> list[tuple[float, float, int]]:
    """``(start, end, place in the script)`` of every word in one audio stream, found by listening to the file."""
    count = [s for s in streams(video) if s["kind"] == "audio"][audio]["channels"]
    pcm = array.array("h")
    pcm.frombytes(
        _run("ffmpeg", "-v", "error", "-nostdin", "-i", video, "-map", f"0:a:{audio}", "-f", "s16le", "-ar", rate, "-")
    )
    if sys.byteorder == "big":
        pcm.byteswap()
    speech = pcm[(CENTRE if count == 6 else 0) :: count]
    loud = [i for i, x in enumerate(speech) if x]
    words, first = [], 0
    for n in range(1, len(loud) + 1):
        if n < len(loud) and loud[n] - loud[n - 1] < WORD_GAP * rate:
            continue
        a, b = loud[first], loud[n - 1] + 1
        turns = sum((speech[i] < 0) != (speech[i + 1] < 0) for i in range(a, b - 1))
        words.append((a / rate, b / rate, round((turns / 2 / ((b - a) / rate) - pitch(0)) / 50)))
        first = n
    return words


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    for name, made_files in build(sys.argv[1]).items():
        print(name, *(p.name for k, p in made_files.items() if k != "record" and p.exists()))
