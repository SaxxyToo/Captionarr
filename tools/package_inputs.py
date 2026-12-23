"""Make a copy of an episode for testing that holds nothing of its hidden reference captions.

    python3 tools/package_inputs.py EPISODE --audio 2 --translation 3 --reference 4 --input DIR --withheld DIR

The numbers are stream indexes as ``ffprobe`` shows them. Only the streams named with ``--audio`` and ``--translation``
go into the copy. Everything else is left out without looking at it: other subtitles, attachments, chapters, titles of
the file, and files beside it. Leave ``--translation`` away to test what a viewer without translated subtitles gets.

``--input`` gets ``episode.mkv`` and ``manifest.json``. That folder is all the system under test may see.
``--withheld`` gets the reference for the scorer, and a record that ties the two folders together.

Exit 0 means both folders were written and checked. Exit 2 means nothing was written. The episode is only read.
"""

import argparse
import difflib
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

FORMAT = "captionarr-input-v1"
RUN = 4  # words in a row that count as shared wording
# Of the wording, how much may also be in the reference. Real translations reached 0.73, copies of the captions 1.0.
SHARED_LIMIT = 0.8
LINES_LIMIT = 0.5  # of the reference's lines, found word for word. Real translations stayed under this
MISSING_SECONDS = 1.0
TEXT_CODECS = ("ass", "ssa", "subrip", "webvtt", "mov_text", "text")
WORD = re.compile(r"[^\W_]+(?:'[^\W_]+)*")


class Refused(ValueError):
    """The copy cannot be proven clean, so none is made."""


def run(*args):
    done = subprocess.run([str(a) for a in args], capture_output=True, check=False)
    if done.returncode:
        raise Refused(f"{args[0]} could not read or write a file")  # its own message holds paths
    return done.stdout


def digest(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def probe(video):
    keys = "stream=index,codec_type,codec_name,channels,closed_captions:stream_tags:stream_disposition=attached_pic"
    out = run(
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        f"{keys}:format=duration:format_tags",
        "-show_chapters",
        "-of",
        "json",
        video,
    )
    return json.loads(out)


def stream_digest(video, index):
    """The packets of one stream. Copying leaves them as they are."""
    one = ("-map", f"0:{index}", "-c", "copy", "-f", "hash", "-hash", "sha256", "-")
    out = run("ffmpeg", "-v", "error", "-nostdin", "-i", video, *one)
    return out.decode().strip().rpartition("=")[2]


def picture_seconds(video, index):
    entries = "packet=pts_time,duration_time"
    out = run("ffprobe", "-v", "error", "-select_streams", index, "-show_entries", entries, "-of", "csv=p=0", video)
    ends = [sum(float(x) for x in line.split(",")[:2] if x not in ("", "N/A")) for line in out.decode().split()]
    return max(ends, default=0.0)


def lines(video, index):
    """[(start, end, speaker, text)] of a text subtitle stream."""
    text = run(
        "ffmpeg", "-v", "error", "-nostdin", "-copyts", "-i", video, "-map", f"0:{index}", "-f", "ass", "-"
    ).decode("utf-8")
    fields = [x[len("Dialogue:") :].split(",", 9) for x in text.splitlines() if x.startswith("Dialogue:")]
    plain = lambda t: re.sub(r"\{[^}]*\}|\\[Nnh]", " ", t)
    return [(f[1].strip(), f[2].strip(), f[4].strip(), plain(f[9]).strip()) for f in fields]


def words(texts):
    return WORD.findall(" ".join(texts).casefold().replace("’", "'"))


def shared(a, b):
    """The larger share of either wording that is found in the other, in order and in runs of ``RUN`` words."""
    blocks = difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks()
    same = sum(x.size for x in blocks if x.size >= RUN)
    return max(same / len(a), same / len(b)) if a and b else 0.0


def copied_lines(track, reference):
    """The share of the reference's lines that the track has word for word. Finds captions mixed into other lines."""
    whole = lambda part: {tuple(w) for w in (words([text]) for *_, text in part) if len(w) >= 3}
    mine = whole(reference)
    return len(mine & whole(track)) / len(mine) if mine else 0.0


def pick(info, index, kind, label):
    found = next((s for s in info["streams"] if s["index"] == index), None)
    if found is None or found["codec_type"] != kind:
        raise Refused(f"the {label} stream is not a {kind} stream")
    return found


def own_terms(reference, allowed):
    """Words and speaker names that only the reference has."""
    known = set(words(t for part in allowed for *_, who, t in part)) | {
        who.casefold() for part in allowed for *_, who, _ in part
    }
    mine = set(words(t for *_, t in reference)) | {who.casefold() for *_, who, _ in reference if who}
    return {t for t in mine - known if len(t) > 3}


def verify(folder, expected, reference, allowed):
    """Look at the finished copy as the system under test would, and refuse it if anything of the reference is there."""
    if sorted(p.name for p in folder.iterdir()) != ["episode.mkv", "manifest.json"]:
        raise Refused("the copy holds unexpected files")
    info = probe(folder / "episode.mkv")
    if [s["codec_type"] for s in info["streams"]] != [e["kind"] for e in expected]:
        raise Refused("the copy holds unexpected streams")
    if info.get("chapters"):
        raise Refused("the copy holds chapters")
    for s, e in zip(info["streams"], expected, strict=True):
        if e["sha256"] and stream_digest(folder / "episode.mkv", s["index"]) != e["sha256"]:
            raise Refused(f"the {e['kind']} in the copy is not what the episode has")
    subtitles = [lines(folder / "episode.mkv", s["index"]) for s in info["streams"] if s["codec_type"] == "subtitle"]
    if subtitles != allowed:
        raise Refused("the translation in the copy is not what the episode has")
    # The subtitles are proven above to be the allowed ones. What is left is what the file says about itself.
    # FFmpeg signs its files and writes down lengths.
    tags = [t for part in (info["format"], *info["streams"]) for t in part.get("tags", {}).items()]
    tags = [value for name, value in tags if name.upper() != "DURATION" and value != "Lavf"]
    seen = " ".join(tags).casefold()
    if any(re.search(rf"(?<!\w){re.escape(t)}(?!\w)", seen) for t in own_terms(reference, allowed)):
        raise Refused("a word or name that only the reference has is in the copy")


def package(video, audio, translation, reference, input_dir, withheld_dir):
    video, places = Path(video).resolve(), [Path(input_dir).resolve(), Path(withheld_dir).resolve()]
    if any(p.exists() for p in places):
        raise Refused("both folders must be new")
    if places[0].is_relative_to(places[1]) or places[1].is_relative_to(places[0]):
        raise Refused("the withheld folder and the input folder must be apart")
    if not audio:
        raise Refused("name at least one audio stream")
    if reference == translation or len({*audio}) != len(audio):
        raise Refused("a stream is named twice")

    info = probe(video)
    pictures = [s for s in info["streams"] if s["codec_type"] == "video" and not s["disposition"]["attached_pic"]]
    if len(pictures) != 1:
        raise Refused("the episode needs exactly one picture stream")
    if pictures[0].get("closed_captions"):
        raise Refused("captions are hidden inside the picture itself")
    claimed = float(info["format"].get("duration") or 0)
    if picture_seconds(video, pictures[0]["index"]) < claimed - MISSING_SECONDS:
        raise Refused("the episode is shorter than it claims, so it is not a whole copy")
    kept = [pictures[0], *(pick(info, i, "audio", "audio") for i in audio)]
    if translation is not None:
        kept.append(pick(info, translation, "subtitle", "translation"))
    for s in (pick(info, reference, "subtitle", "reference"), *kept):
        if s["codec_type"] == "subtitle" and s["codec_name"] not in TEXT_CODECS:
            raise Refused("subtitles made of pictures cannot be compared")
    hidden = lines(video, reference)
    if not words(t for *_, t in hidden):
        raise Refused("the reference holds no words")
    allowed = [lines(video, translation)] if translation is not None else []
    for part in allowed:
        same = shared(words(t for *_, t in part), words(t for *_, t in hidden))
        if same >= SHARED_LIMIT or copied_lines(part, hidden) >= LINES_LIMIT:
            raise Refused("the translation repeats the reference, so it may be the captions under another title")

    before = digest(video)
    expected = [
        {
            "kind": s["codec_type"],
            "language": s.get("tags", {}).get("language"),
            "channels": s.get("channels"),
            "sha256": stream_digest(video, s["index"]) if s["codec_type"] != "subtitle" else None,
        }
        for s in kept
    ]
    maps = [x for s in kept for x in ("-map", f"0:{s['index']}")]
    tags = [
        x for n, e in enumerate(expected) if e["language"] for x in (f"-metadata:s:{n}", f"language={e['language']}")
    ]
    # Matroska takes every codec but the subtitle format of MP4 files.
    subtitle = "srt" if kept[-1]["codec_name"] in ("mov_text", "text") else "copy"
    clean = ["-map_metadata", "-1", "-map_metadata:s", "-1", "-map_chapters", "-1", "-fflags", "+bitexact"]
    places[0].parent.mkdir(parents=True, exist_ok=True)
    places[1].parent.mkdir(parents=True, exist_ok=True)
    made = [Path(tempfile.mkdtemp(prefix=".making-", dir=p.parent)) for p in places]
    ours = list(made)
    try:
        copy = made[0] / "episode.mkv"
        codecs = ("-c", "copy", "-c:s", subtitle)
        run("ffmpeg", "-v", "error", "-nostdin", "-copyts", "-i", video, *maps, *codecs, *clean, *tags, copy)
        condition = "translated" if translation is not None else "audio_only"
        manifest = {"format": FORMAT, "condition": condition, "streams": expected}
        (made[0] / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        verify(made[0], expected, hidden, allowed)
        answer = ("-map", f"0:{reference}", "-f", "ass", made[1] / "reference.ass")
        run("ffmpeg", "-v", "error", "-nostdin", "-copyts", "-i", video, *answer)
        record = {
            "format": FORMAT,
            "condition": condition,
            "episode_sha256": before,
            "input_sha256": digest(copy),
            "reference_sha256": digest(made[1] / "reference.ass"),
            "reference_stream": reference,
        }
        (made[1] / "record.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        if digest(video) != before:
            raise Refused("the episode changed while it was being copied")
        for source, place in zip(made, places, strict=True):
            source.rename(place)
            ours.append(place)
    except BaseException:
        for p in ours:
            shutil.rmtree(p, ignore_errors=True)
        raise
    return manifest


def reference_for(input_dir, withheld_dir):
    """For the scorer, after the run: the reference that belongs to this input. Refuses a pair that does not match."""
    record = json.loads((Path(withheld_dir) / "record.json").read_text(encoding="utf-8"))
    path = Path(withheld_dir) / "reference.ass"
    if record.get("format") != FORMAT or digest(Path(input_dir) / "episode.mkv") != record["input_sha256"]:
        raise Refused("this reference belongs to another input")
    if digest(path) != record["reference_sha256"]:
        raise Refused("the reference was changed")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("episode")
    parser.add_argument("--audio", type=int, nargs="+", required=True)
    parser.add_argument("--translation", type=int)
    parser.add_argument("--reference", type=int, required=True)
    parser.add_argument("--input", required=True)
    parser.add_argument("--withheld", required=True)
    a = parser.parse_args()
    try:
        manifest = package(a.episode, a.audio, a.translation, a.reference, a.input, a.withheld)
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    except OSError as e:
        print(f"refused: {type(e).__name__}", file=sys.stderr)
        return 2
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
