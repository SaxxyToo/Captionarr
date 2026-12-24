"""Runs inside a DubTitlerr container without a network. Started by ``replay_predecessor.py``, never by hand.

Delivers each made-up episode with DubTitlerr's own text and merge steps, changes something, and merges again. Only the
transcription is replaced: the words come from the script. Writes what a viewer and the record show at each point."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

GIVEN, OUT, LIBRARY = Path("/given"), Path("/out"), Path("/media/library")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def place(case):
    return LIBRARY / case / "Season 01" / f"{case} - S01E01.mkv"


def subtitle(video):
    found = [p for p in video.parent.iterdir() if ".dubtitles." in p.name and p.suffix in (".ass", ".srt")]
    if len(found) > 1:
        sys.exit("more than one delivered subtitle")
    return found[0] if found else video.with_suffix(".none")


def transcribe(video, script):
    """Store what a transcription would have found, then run the real text steps on it."""
    from dubtitlerr.pipeline import generate, qc

    stem = str(video.with_suffix(""))
    words = [{"text": w[3], "start": w[0], "end": w[1], "prob": 0.999, "seg": n} for n, w in enumerate(script)]
    segments = [{"start": w["start"], "end": w["end"], "no_speech_prob": 0.0} for w in words]
    generate.write_words(stem, words, segments, 20.0, initial_prompt=None)
    generate.text_stages(stem, words, segments, 20.0, qc.Recorder())


def merge(log):
    done = subprocess.run(["sh", "/app/merge_pass.sh"], capture_output=True, text=True, check=False)
    log.append(done.stdout + done.stderr)
    return done.returncode


def look(cases):
    seen = {}
    for case in cases:
        command = ["python3", "-m", "dubtitlerr.pipeline.mux", "--delivered", str(place(case).with_suffix(""))]
        recorded = subprocess.run(command, cwd="/app", capture_output=True, check=False).returncode == 0
        seen[case] = {"installed": digest(subtitle(place(case))), "says_delivered": recorded, "input": digest(place(case))}
    return seen


def main():
    sys.path.insert(0, "/app")
    from dubtitlerr.core import artifact_store

    cases, log = json.loads((GIVEN / "cases.json").read_text(encoding="utf-8")), []
    for case, plan in cases.items():
        place(case).parent.mkdir(parents=True)
        shutil.copy(GIVEN / plan["first"], place(case))
        transcribe(place(case), plan["words"])
    codes = [merge(log)]
    first = look(cases)
    if not all(x["installed"] and x["says_delivered"] for x in first.values()):
        (OUT / "log.txt").write_text(log[0], encoding="utf-8")
        sys.exit("the first delivery did not work, see log.txt")
    for case, plan in cases.items():
        video, stem = place(case), str(place(case).with_suffix(""))
        if plan.get("replace_with"):
            shutil.copy(GIVEN / plan["replace_with"], video)
            os.utime(video, (2_000_000_000, 2_000_000_000))
        if plan.get("reset"):
            for kind in list(artifact_store.kinds(stem)):
                artifact_store.delete(stem, kind)
        if plan.get("delete_subtitle"):
            subtitle(video).unlink()
        if plan.get("new_words"):
            transcribe(video, plan["new_words"])
    changed = look(cases)
    codes.append(merge(log))
    result = {"first": first, "changed": changed, "last": look(cases), "merge_exit": codes}
    (OUT / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    (OUT / "log.txt").write_text("\n== second merge\n".join(log), encoding="utf-8")


if __name__ == "__main__":
    main()
