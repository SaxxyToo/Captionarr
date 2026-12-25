"""Part 3 of #195: are the signs and lyrics of real translated tracks found, and does dialogue stay away from the top?

    python3 tools/study_signs.py draw VIDEO TRACE FOLDER --show A --episode 1
    python3 tools/study_signs.py count FOLDER
    python3 tools/study_signs.py score FOLDER

TRACE is what ``tools/demonstrate_episode.py --signs`` printed for this video. ``draw`` writes two files to FOLDER:
``A1.sheet.json`` for the judge, who fills in every ``answer`` with one of ANSWERS, and ``A1.key.json``, which holds
what the program took each line for. Nobody who judges may open the key. A second judge answers a part of the same
sheet in ``A1.second.json``. All of these are private, because they hold subtitle text.

``count`` tells what was drawn before anybody judges. It and ``score`` print numbers and show letters only. ``score``
checks four of the six limits. The other two need eyes, and it says so. Lines in Japanese, drawings and the letters of
typeset text are left out on purpose, and do not count as missed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import random
import re
import sys
from collections import Counter

if __package__ in (None, ""):
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from captionarr import captions, signs
from captionarr.observe import observe

SEED, DRAWS = 195, 10_000
SAMPLE = {"sign": 20, "lyric": 20, "dialogue": 40, "doubtful": 20}  # lines of each kind for an episode, at most
ANSWERS = ("sign", "sung", "spoken", "cannot tell")
SHOWS, EPISODES = 8, 20  # with fewer there is no pass
SPOKEN, SPOKEN_SHOW, FOUND, NO_PLACE = 0.02, 0.10, 0.80, 0.05
BY_EYE = ("lyrics left out as in_the_dialogue", "text cut off or touching the dialogue at two frame sizes")


class Refused(Exception):
    """The files do not belong together, or are not complete. The message holds nothing private."""


def _digest(rows) -> str:
    asked = [[r["n"], r["start"], r["end"], r["text"]] for r in rows]
    return hashlib.sha256(json.dumps(asked).encode()).hexdigest()


def draw(found: signs.Found, name: str) -> tuple[list[dict], dict]:
    """The lines to judge, mixed, and the key to them. The same track and name always give the same lines."""
    rng, taken, of = random.Random(f"{SEED}:{name}"), [], {}
    for kind, most in SAMPLE.items():
        lines = {x for x in (*found.lines, *found.others) if x.kind == kind}
        lines = sorted(lines, key=lambda x: (x.start, x.end, x.text))
        of[kind] = len(lines)
        taken += rng.sample(lines, min(most, len(lines)))
    rng.shuffle(taken)
    sheet = [
        {"n": n, "start": x.start / 100, "end": x.end / 100, "text": x.text, "answer": ""} for n, x in enumerate(taken)
    ]
    return sheet, {"of": of, "kinds": [x.kind for x in taken], "sheet": _digest(sheet)}


def _trace(path) -> dict:
    """The last word of each step that matters here. A run of several dubs is refused, for its steps would mix."""
    steps = [json.loads(line) for line in pathlib.Path(path).read_text("utf-8").splitlines() if line.strip()]
    of = {name: [s for s in steps if s["step"] == name] for name in ("signs", "top", "playback", "result")}
    if len(of["signs"]) != 1 or len(of["result"]) != 1:
        raise Refused("the trace is not one whole run with --signs of a video with one dub")
    return {name: found[-1] if found else None for name, found in of.items()}


def _keys(folder) -> dict[str, dict]:
    """The key of every episode by its name. The same picture twice would make a small test look large enough."""
    keys = {
        path.name.removesuffix(".key.json"): json.loads(path.read_text("utf-8"))
        for path in sorted(pathlib.Path(folder).glob("*.key.json"))
    }
    pictures = [key.get("picture") for key in keys.values()]
    if not all(pictures):
        raise Refused("a key does not say which picture it is for. Draw that episode again")
    if len(set(pictures)) < len(pictures):
        raise Refused("one episode is in this folder twice")
    return keys


def make(video, trace, folder, show: str, episode: int) -> None:
    if not re.fullmatch("[A-Z]{1,2}", show) or episode < 1:
        raise Refused("a show is one or two capital letters, and an episode a number from 1")
    ran, folder, name = _trace(trace), pathlib.Path(folder), f"{show}{episode}"
    if ran["signs"]["chosen"] is None:
        raise Refused("this video has no translated track, so it does not count")
    if any((folder / f"{name}.{part}.json").exists() for part in ("sheet", "key")):
        raise Refused("this episode was drawn before")
    number, picture = ran["signs"]["chosen"], observe(video).picture
    if picture.fingerprint in (key["picture"] for key in _keys(folder).values()):
        raise Refused("this episode was drawn before, under another name")
    texts = captions._texts(str(video), [number])
    if number not in texts:
        raise Refused("the translated track cannot be read")
    found = signs.read(texts[number], picture.start)
    if ran["signs"].get("read") != signs.revision((*found.lines, *found.others)):  # every line, and the version
        raise Refused("the trace is from another video or another version")
    if found.lines and ran["top"] is None and ran["result"]["result"] == "done":
        raise Refused("this run kept an earlier subtitle, so it does not tell what had no place. Use a new folder")
    sheet, key = draw(found, name)
    top, play = ran["top"] or {}, ran["playback"] or {}
    key |= {
        "show": show, "picture": picture.fingerprint, "found": len(found.lines), "not_taken": found.left,
        "changes": {name: n for name, n in top.items() if name.startswith(("moved_", "shortened_", "left_out_"))},
        "no_place": sum(top.get(f"left_out_{why}", 0) for why in ("no_room", "too_long")),
        # Signs can all be left out. Then the file has only dialogue, and nothing at the top has to be drawn.
        "accepted": ran["result"]["result"] == "done" and bool(play.get("drawn"))
        and bool(play.get("signs_drawn", not top.get("shown"))),
    }  # fmt: skip
    folder.mkdir(parents=True, exist_ok=True)
    for part, data in (("sheet", sheet), ("key", key)):
        (folder / f"{name}.{part}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")


def count(folder) -> dict:
    """What was drawn, for every show and together. It opens no sheet, so nothing has to be judged yet."""
    shows = {}
    for key in _keys(folder).values():
        one = shows.setdefault(key["show"], {name: Counter() for name in ("episodes", "lines", "not_taken", "changes")})
        one["episodes"].update(drawn=1, not_accepted=not key["accepted"], to_judge=len(key["kinds"]))
        for name, found in (("lines", key["of"]), ("not_taken", key["not_taken"]), ("changes", key["changes"])):
            one[name].update(found)
    if not shows:
        raise Refused("there is no key in this folder")
    total = {name: dict(sum((one[name] for one in shows.values()), Counter())) for name in next(iter(shows.values()))}
    return {"shows": len(shows), "over_all": total, "by_show": shows}


def _judged(key, sheet) -> dict:
    """What the lines of one episode stand for: each judged line counts for its share of all lines of its kind.

    A line that nobody could tell is taken to be like the others of its kind in this episode."""
    if _digest(sheet) != key["sheet"] or len(sheet) != len(key["kinds"]):
        raise Refused("a sheet does not belong to its key")
    if any(row["answer"] not in ANSWERS for row in sheet):
        raise Refused("a line has no answer, or one that is not known")
    said, open_kinds = {kind: Counter() for kind in SAMPLE}, 0
    for kind, row in zip(key["kinds"], sheet, strict=True):
        said[kind][row["answer"]] += 1
    out = Counter(cannot_tell=sum(c["cannot tell"] for c in said.values()), judged=len(sheet))
    for kind, answers in said.items():
        told = answers.total() - answers["cannot tell"]
        if not told:
            open_kinds += bool(key["of"][kind])
            continue
        weight, top = key["of"][kind] / told, kind in ("sign", "lyric")
        out["top"] += weight * told * top
        out["top_spoken"] += weight * answers["spoken"] * top
        out["right" if top else "missed"] += weight * (answers["sign"] + answers["sung"])
    out["unknown_kinds"] = open_kinds
    return out | Counter(found=key["found"], no_place=key["no_place"], refused=not key["accepted"], episodes=1)


def _shares(sums) -> dict:
    def share(a, b):
        return a / b if b else None

    return {
        "spoken_at_the_top": share(sums["top_spoken"], sums["top"]),
        "found": share(sums["right"], sums["right"] + sums["missed"]),
        "without_a_place": share(sums["no_place"], sums["found"]),
    }


def score(folder) -> dict:
    """The registered measures over all episodes of FOLDER, and whether the limits that can be counted hold."""
    folder, shows, agree = pathlib.Path(folder), {}, Counter()
    for name, key in _keys(folder).items():
        sheet = json.loads((folder / f"{name}.sheet.json").read_text("utf-8"))
        shows.setdefault(key["show"], Counter()).update(_judged(key, sheet))
        second = folder / f"{name}.second.json"
        if second.exists():
            remaining = {row["n"]: row for row in sheet}
            answers = json.loads(second.read_text("utf-8"))
            if not isinstance(answers, list):
                raise Refused("a second sheet must be a list of answers")
            for row in answers:
                number = row.get("n") if isinstance(row, dict) else None
                first = remaining.pop(number, None) if type(number) is int else None
                if first is None or row.get("answer") not in ANSWERS:
                    raise Refused("a second sheet repeats a line, has another line, or has no known answer")
                if row.get("text") != first["text"] or any(
                    type(row.get(k)) not in (int, float) or row[k] != first[k] for k in ("start", "end")
                ):
                    raise Refused("a second sheet has different times or text")
                agree.update(lines=1, same=int(row["answer"] == first["answer"]))
    if not shows:
        raise Refused("there is no key in this folder")
    total, rng, names = sum(shows.values(), Counter()), random.Random(SEED), sorted(shows)
    drawn = [
        _shares(sum((shows[n] for n in rng.choices(names, k=len(names))), Counter())) for _ in range(DRAWS)
    ]  # fmt: skip
    shares, spread = _shares(total), {}
    for measure in shares:
        values = sorted(d[measure] for d in drawn if d[measure] is not None)
        spread[measure] = [values[int(len(values) * q)] for q in (0.025, 0.975)] if values else None
    by_show = {n: _shares(shows[n]) for n in names}
    worst = max((s["spoken_at_the_top"] or 0 for s in by_show.values()), default=0)
    spoken, found, no_place = shares.values()
    limits = {
        "spoken_at_the_top": spoken is not None and spoken <= SPOKEN and worst <= SPOKEN_SHOW,
        "found": found is not None and found >= FOUND,
        "without_a_place": no_place is not None and no_place <= NO_PLACE,
        "every_file_accepted": not total["refused"],
    }
    enough = len(shows) >= SHOWS and total["episodes"] >= EPISODES and not total["unknown_kinds"]
    result = "fail" if not all(limits.values()) else "limits hold" if enough else "too little to pass"
    return {
        "result": result, "shows": len(shows), "episodes": total["episodes"], "judged": total["judged"],
        "cannot_tell": total["cannot_tell"], "kinds_without_an_answer": total["unknown_kinds"], "over_all": shares,
        "interval": spread, "limits": limits, "by_show": by_show, "second_judge": dict(agree), "still_by_eye": BY_EYE,
    }  # fmt: skip


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("draw", help="choose the lines of one episode and write the sheet and the key")
    for name in ("video", "trace", "folder"):
        one.add_argument(name)
    one.add_argument("--show", required=True, help="a letter that stands for the show")
    one.add_argument("--episode", required=True, type=int)
    commands.add_parser("count", help="tell how much was drawn, before judging").add_argument("folder")
    commands.add_parser("score", help="add up the answers").add_argument("folder")
    a = parser.parse_args()
    try:
        if a.command == "draw":
            make(a.video, a.trace, a.folder, a.show, a.episode)
        else:
            print(json.dumps({"count": count, "score": score}[a.command](a.folder), indent=1))
    except Exception as error:  # noqa: BLE001 - its message can hold a path or text
        print(f"refused: {error if isinstance(error, Refused) else type(error).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
