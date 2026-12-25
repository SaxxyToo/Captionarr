"""Make a copy of an episode for testing that holds nothing of its hidden reference captions.

    python3 tools/package_inputs.py EPISODE --audio 2 --translation 3 --reference 4 --input DIR --withheld DIR

The numbers are stream indexes as ``ffprobe`` shows them. Only the streams named with ``--audio`` and ``--translation``
go into the copy. Everything else is left out without looking at it: other subtitles, attachments, chapters, titles of
the file, and files beside it. Leave ``--translation`` away to test what a viewer without translated subtitles gets.

The translation is written anew: times, words, line breaks, position, and which lines share a style. Notes, comments,
style names, effects and the file's header have no way through. Speaker names pass only with ``--speakers``.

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
from dataclasses import dataclass, replace
from pathlib import Path

FORMAT = "captionarr-input-v2"
# Measured on 217 subtitle tracks of real episodes: 79 copies of the dub captions and 138 others.
RUN = 4  # words in a row that count as shared wording
SHARED_LIMIT = 0.8  # of the wording. Translations reached 0.73, copies 1.0
SAME_LIMIT = 0.35  # of the caption lines, word for word. Translations reached 0.29, copies start at 0.98
NEAR_LIMIT = 0.9  # of the caption lines, with NEAR_WORDS of each in order. Translations reached 0.82, copies 1.0
NEAR_WORDS = 0.6
OWN_LIMIT = 0.6  # of the translation's own lines. Only a few very short tracks go over it, and are refused
MISSING_SECONDS = 1.0
# How far the picture may end before the sound before the file is more likely broken than merely tailed. The
# picture and the sound of a whole episode commonly differ by a second at the very end; a copy that lost part of
# its picture differs by far more. One second caught the tails, so the two are told apart by size, not by which
# stream stops first.
TAIL_SECONDS = 3.0
TEXT_CODECS = ("ass", "ssa", "subrip", "webvtt", "mov_text", "text")
WORD = re.compile(r"[^\W_]+(?:'[^\W_]+)*")
PLACE = re.compile(r"\\an[1-9](?![0-9])|\\pos\(-?[0-9.]+,-?[0-9.]+\)")
DRAWING = re.compile(r"\\p[1-9]")
# How captions are marked inside a picture stream: in H.264, H.265 and AV1, in MPEG-2, and on DVDs. The whole start of
# each is needed. Its last 4 or 5 bytes alone turn up by chance in a large clean file.
READ = 1 << 20
PICTURE_CAPTIONS = (b"\xb5\x00\x31GA94\x03", b"\x00\x00\x01\xb2GA94\x03", b"\x00\x00\x01\xb2CC\x01\xf8")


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
    keys = "stream=index,codec_type,codec_name,channels,start_time,duration:stream_tags:stream_disposition=attached_pic"
    out = run(
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        f"{keys}:format=duration,start_time,format_name:format_tags",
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


def seconds(value):
    """Of a number or of the clock time that Matroska writes. ``None`` when the file does not say."""
    try:
        hours, minutes, rest = ["0", "0", *str(value).split(":")][-3:]
        return int(hours) * 3600 + int(minutes) * 60 + float(rest)
    except ValueError:
        return None


def tagged_length(stream):
    """The length in the tags of a Matroska stream. MKVToolNix can add a language to the name of the tag."""
    tags = stream.get("tags", {})
    return tags.get("DURATION") or next((v for k, v in tags.items() if k.startswith("DURATION-")), None)


def own_end(stream, matroska):
    """What one stream says about where it ends, or ``None`` when the file states nothing for it.

    Matroska counts from zero and carries the length in a tag; other files count from their own start and carry it in
    the stream. Only a stream's own claim can say whether that stream was cut: the length of the whole file is a report
    about all of them.
    """
    length = seconds(tagged_length(stream) if matroska else stream.get("duration"))
    if not length:
        return None
    return length if matroska else (seconds(stream.get("start_time")) or 0.0) + length


def claimed_end(info, picture):
    """When the picture and the sound should end, by what the file says about each of them.

    The length of the whole file also counts subtitles, and one of those may go on long after the picture. It is used
    only when a stream does not state its own length, as in a Matroska file that lost its last part with the tags."""
    whole, start = (seconds(info["format"].get(k)) or 0.0 for k in ("duration", "start_time"))
    if whole <= 0:
        raise Refused("the episode does not say how long it is, so half a copy would not be noticed")
    matroska = "matroska" in info["format"]["format_name"]  # it counts from zero, other files from their own start
    ends = []
    for s in (picture, *(s for s in info["streams"] if s["codec_type"] == "audio")):
        length = seconds(tagged_length(s) if matroska else s.get("duration"))
        if not length:
            return whole if matroska else start + whole
        ends.append(length if matroska else (seconds(s.get("start_time")) or 0.0) + length)
    return max(ends)


def has_picture_captions(video, index):
    """Look for captions in the data of the picture itself. FFmpeg's own answer depends on its version."""
    command = ["ffmpeg", "-v", "error", "-nostdin", "-i", video, "-map", f"0:{index}", "-c", "copy", "-f", "data", "-"]
    with subprocess.Popen([str(a) for a in command], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
        kept, found = b"", False
        while part := process.stdout.read(READ):
            found = found or any(mark in kept + part for mark in PICTURE_CAPTIONS)
            kept = (kept + part)[-16:]
    if process.returncode:
        raise Refused("ffmpeg could not read or write a file")
    return found


@dataclass(frozen=True)
class Line:
    start: str
    end: str
    style: int  # its number in this track, in order of appearance
    speaker: str
    place: str
    text: str  # what a viewer reads


def raw_ass(video, index):
    pick = ("-map", f"0:{index}", "-f", "ass", "-")
    return run("ffmpeg", "-v", "error", "-nostdin", "-copyts", "-i", video, *pick).decode("utf-8")


def lines(video, index):
    """What a text subtitle stream shows, and nothing it carries besides."""
    out, styles = [], {}
    for entry in raw_ass(video, index).splitlines():
        if not entry.startswith("Dialogue:"):
            continue
        _, start, end, style, speaker, *_, text = entry[len("Dialogue:") :].split(",", 9)
        tags = "".join(re.findall(r"\{[^}]*\}", text))
        if DRAWING.search(tags):
            continue
        shown = re.sub(r"\\[nh]", " ", re.sub(r"\{[^}]*\}", "", text))
        shown = "\\N".join(" ".join(part.split()) for part in re.sub(r"[{}]", " ", shown).split("\\N")).strip()
        if WORD.search(shown):
            number = styles.setdefault(style, len(styles) + 1)
            out.append(Line(start.strip(), end.strip(), number, speaker.strip(), "".join(PLACE.findall(tags)), shown))
    return out


def screen(video, index):
    """The size positions are counted in, as two numbers."""
    found = dict(re.findall(r"^PlayRes([XY]):\s*(\d{1,5})\s*$", raw_ass(video, index), re.MULTILINE))
    return int(found.get("X", 384)), int(found.get("Y", 288))


def header(size, styles):
    """The only header a translation gets. Nothing in it comes from the episode but the two numbers."""
    return [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {size[0]}",
        f"PlayResY: {size[1]}",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize",
        *(f"Style: style-{n},Arial,20" for n in range(1, styles + 1)),
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]


def plain(size, track):
    """The whole subtitle file that is given, line by line."""
    top = header(size, max((x.style for x in track), default=0))
    place = lambda x: "{" + x.place + "}" if x.place else ""
    body = [f"Dialogue: 0,{x.start},{x.end},style-{x.style},{x.speaker},0,0,0,,{place(x)}{x.text}" for x in track]
    return [*top, *body]


def words(texts):
    return WORD.findall(" ".join(t.replace("\\N", " ") for t in texts).casefold().replace("\u2019", "'"))


def likeness(track, reference):
    """How much of the reference captions a track repeats, as shares from 0 to 1. The limits are named after them."""
    mine, theirs = ([w for w in (words([x.text]) for x in part) if w] for part in (track, reference))
    a, b = ([w for line in part for w in line] for part in (mine, theirs))
    if not a or not b:
        return {"identical": 0.0, "shared": 0.0, "same": 0.0, "near": 0.0, "own": 0.0}
    blocks = difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks()
    shared = sum(x.size for x in blocks if x.size >= RUN)
    aligned = {x.b + k for x in blocks for k in range(x.size)}

    known, own = {tuple(w) for w in theirs}, {tuple(w) for w in mine}
    longer = {w for w in known if len(w) >= 3}
    at = near = counted = 0
    for line in theirs:
        if len(line) >= 3:
            counted += 1
            near += sum(n in aligned for n in range(at, at + len(line))) >= NEAR_WORDS * len(line)
        at += len(line)
    return {
        "identical": float(a == b),
        "shared": max(shared / len(a), shared / len(b)),
        "same": len(longer & own) / max(1, len(longer)),
        "near": near / max(1, counted),
        "own": sum(tuple(w) in known for w in mine) / len(mine),
    }


def repeats(found):
    """True when the track is, or holds, the reference captions, whole or slightly changed."""
    limits = {"identical": 1.0, "shared": SHARED_LIMIT, "same": SAME_LIMIT, "near": NEAR_LIMIT, "own": OWN_LIMIT}
    return any(found[name] >= limit for name, limit in limits.items())


def pick(info, index, kind, label):
    found = next((s for s in info["streams"] if s["index"] == index), None)
    if found is None or found["codec_type"] != kind:
        raise Refused(f"the {label} stream is not a {kind} stream")
    return found


def own_terms(reference, translation):
    """Words and speaker names that the reference has and no viewer of the translation could read."""
    shown = set(words(x.text for x in translation))
    mine = set(words(x.text for x in reference)) | {x.speaker.casefold() for x in reference if x.speaker}
    return {t for t in mine - shown if len(t) > 3}


def verify(folder, expected, reference, translation, size=(384, 288)):
    """Look at the finished copy as the system under test would, and refuse it if anything of the reference is there."""
    if sorted(p.name for p in folder.iterdir()) != ["episode.mkv", "manifest.json"]:
        raise Refused("the copy holds unexpected files")
    copy = folder / "episode.mkv"
    info = probe(copy)
    if [s["codec_type"] for s in info["streams"]] != [e["kind"] for e in expected]:
        raise Refused("the copy holds unexpected streams")
    if info.get("chapters"):
        raise Refused("the copy holds chapters")
    for s, e in zip(info["streams"], expected, strict=True):
        if e["sha256"] and stream_digest(copy, s["index"]) != e["sha256"]:
            raise Refused(f"the {e['kind']} in the copy is not what the episode has")
    # FFmpeg signs its files and writes down lengths.
    tags = [t for part in (info["format"], *info["streams"]) for t in part.get("tags", {}).items()]
    seen = [value for name, value in tags if name.upper() != "DURATION" and value != "Lavf"]
    for s in info["streams"]:
        if s["codec_type"] == "subtitle":
            if lines(copy, s["index"]) != translation:
                raise Refused("the translation in the copy is not what was compared")
            text = [x.strip() for x in raw_ass(copy, s["index"]).splitlines() if x.strip()]
            written = [x for x in plain(size, translation) if x]
            # FFmpeg may number the layers of the dialogue itself. Everything else has to be the same.
            if [re.sub(r"^Dialogue: \d+,", "Dialogue: 0,", x) for x in text] != written:
                raise Refused("the translation in the copy holds more than its lines")
            seen += [x.speaker for x in translation]
    seen = " ".join(seen).casefold()
    if any(re.search(rf"(?<!\w){re.escape(t)}(?!\w)", seen) for t in own_terms(reference, translation)):
        raise Refused("a word or name that only the reference has is in the copy")


def package(video, audio, translation, reference, input_dir, withheld_dir, speakers=False):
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
    picture = picture_seconds(video, pictures[0]["index"])
    matroska = "matroska" in info["format"]["format_name"]
    # A stream that states its own length must last that long. This catches a picture whose packets were cut while
    # its own metadata still claims more, and a copy cut at the end — where the sound stops short too, which is what
    # tells a cut copy from a tail.
    own = own_end(pictures[0], matroska)
    if own is not None and picture < own - MISSING_SECONDS:
        raise Refused(f"the picture is shorter than it claims by {own - picture:.1f}s, so it is not a whole copy")
    reached = []  # how far each kept sound really runs, in seconds
    for index in audio:
        sound = pick(info, index, "audio", "audio")
        heard = picture_seconds(video, sound["index"])
        reached.append(heard)
        said = own_end(sound, matroska)
        if said is not None and heard < said - MISSING_SECONDS:
            raise Refused(f"the sound is shorter than it claims by {said - heard:.1f}s, so it is not a whole copy")
    # What remains is a tail, and a tail must be explained by the sound that is actually there. A file whose streams
    # state no length falls back to the length of the whole file, so without this an invented container length would
    # be forgiven as a tail that nothing accounts for.
    shortfall = claimed_end(info, pictures[0]) - picture
    explained = max(reached, default=0.0) - picture
    if shortfall > TAIL_SECONDS or shortfall > max(0.0, explained) + MISSING_SECONDS:
        raise Refused(
            f"the picture is shorter than it claims by {shortfall:.1f}s, so it is not a whole copy"
        )
    if has_picture_captions(video, pictures[0]["index"]):
        raise Refused("captions are hidden inside the picture itself")
    kept = [pictures[0], *(pick(info, i, "audio", "audio") for i in audio)]
    if translation is not None:
        kept.append(pick(info, translation, "subtitle", "translation"))
    for s in (pick(info, reference, "subtitle", "reference"), *kept):
        if s["codec_type"] == "subtitle" and s["codec_name"] not in TEXT_CODECS:
            raise Refused("subtitles made of pictures cannot be compared")
    hidden = lines(video, reference)
    if not hidden:
        raise Refused("the reference holds no words")
    given = lines(video, translation) if translation is not None else []
    if translation is not None and not given:
        raise Refused("the translation holds no words")
    found = likeness(given, hidden)
    if repeats(found):
        raise Refused("the translation repeats the reference, so it may be the captions under another title")
    if not speakers:
        given = [replace(x, speaker="") for x in given]
    size = screen(video, translation) if translation is not None else (384, 288)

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
    copied = [s for s in kept if s["codec_type"] != "subtitle"]
    maps = [x for s in copied for x in ("-map", f"0:{s['index']}")]
    tags = [
        x for n, e in enumerate(expected) if e["language"] for x in (f"-metadata:s:{n}", f"language={e['language']}")
    ]
    clean = ["-map_metadata", "-1", "-map_metadata:s", "-1", "-map_chapters", "-1", "-fflags", "+bitexact"]
    places[0].parent.mkdir(parents=True, exist_ok=True)
    places[1].parent.mkdir(parents=True, exist_ok=True)
    made = [Path(tempfile.mkdtemp(prefix=".making-", dir=p.parent)) for p in places]
    ours = list(made)
    try:
        copy = made[0] / "episode.mkv"
        second = []
        with tempfile.TemporaryDirectory() as work:
            if translation is not None:
                (Path(work) / "translation.ass").write_text("\n".join([*plain(size, given), ""]), encoding="utf-8")
                second, maps = ["-i", Path(work) / "translation.ass"], [*maps, "-map", "1:0"]
            first = ("ffmpeg", "-v", "error", "-nostdin", "-copyts", "-i", video)
            run(*first, *second, *maps, "-c", "copy", *clean, *tags, copy)
        condition = "translated" if translation is not None else "audio_only"
        manifest = {"format": FORMAT, "condition": condition, "speakers": speakers, "streams": expected}
        (made[0] / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        verify(made[0], expected, hidden, given, size)
        answer = ("-map", f"0:{reference}", "-f", "ass", made[1] / "reference.ass")
        run("ffmpeg", "-v", "error", "-nostdin", "-copyts", "-i", video, *answer)
        record = {
            "format": FORMAT,
            "condition": condition,
            "episode_sha256": before,
            "input_sha256": digest(copy),
            "reference_sha256": digest(made[1] / "reference.ass"),
            "reference_stream": reference,
            "translation_repeats": {name: round(share, 3) for name, share in found.items()},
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
    parser.add_argument("--speakers", action="store_true", help="let the translation keep its speaker names")
    parser.add_argument("--input", required=True)
    parser.add_argument("--withheld", required=True)
    a = parser.parse_args()
    try:
        manifest = package(a.episode, a.audio, a.translation, a.reference, a.input, a.withheld, a.speakers)
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError) as e:  # their own messages can hold paths or subtitle text
        print(f"refused: the episode could not be read as expected ({type(e).__name__})", file=sys.stderr)
        return 2
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
