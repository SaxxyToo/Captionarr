"""Replay the same made-up episodes in two pinned DubTitlerr versions and count what each one did (C04).

    python3 -m tools.replay_predecessor --baseline IMAGE --candidate IMAGE --out NEW_DIR

docs/benchmarks/predecessor-replay.md says how to build the two images. Needs Docker and FFmpeg. The containers get no
network, a read-only system, and only the folders made here. No speech or language model runs, so this shows how each
version handles a changed episode. It says nothing about the quality of captions.

Exit 0: both versions did what is recorded in ``EXPECTED``. Exit 1: something differs. Exit 2: the replay did not work.
"""

import argparse
import copy
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from tests.fixtures.episodes import generate
from tools import package_inputs, reconcile_run

PINNED = {
    "baseline": ("v0.9.1", "fbb3e4526e1d129beac1b9d2a5d62f0104fb3576"),
    "candidate": ("main when it was frozen", "68154488933fb327eab5aaccfe1c67d1a603dff3"),
}
RUN = "predecessor-replay-01"
AUDIO, TRANSLATION, REFERENCE = 2, 3, 4
SHIFT = 0.1  # seconds between the words of one case and the next, so no two cases share a video, words or subtitle
CASES = {
    "unchanged": {},
    "video-replaced": {"replace": True},
    "record-reset": {"reset": True},
    "subtitle-deleted": {"delete_subtitle": True},
    "replaced-and-transcribed": {"replace": True, "transcribe": True},
}
# After the change and a second merge: does the version say "delivered", and what does the viewer have?
EXPECTED = {
    "unchanged": {"baseline": (True, "earlier"), "candidate": (True, "earlier")},
    "video-replaced": {"baseline": (True, "earlier"), "candidate": (False, "earlier")},
    "record-reset": {"baseline": (True, "earlier"), "candidate": (False, "earlier")},
    "subtitle-deleted": {"baseline": (True, "nothing"), "candidate": (False, "nothing")},
    "replaced-and-transcribed": {"baseline": (True, "new"), "candidate": (True, "new")},
}


class Failed(RuntimeError):
    """The replay itself did not work, so nothing can be concluded."""


def digest(data):
    return hashlib.sha256(data).hexdigest()


def scripts(matrix, position):
    """The words of the first cut and of the other cut for one case, moved a little so that every case is its own."""
    move = position * SHIFT
    first = copy.deepcopy(matrix["scripts"]["dub-1"])
    other = copy.deepcopy(matrix["scripts"]["dub-1-recut"])
    other[-2][:2], other[-1][:2] = [18.0, 18.3], [18.36, 18.9]  # speech up to the end, or the old check for it refuses
    return [[[round(a + move, 2), round(b + move, 2), who, text] for a, b, who, text in part] for part in (first, other)]


def prepare(folder):
    """Build every video, take its hidden reference out, and return what the containers are told about each case."""
    matrix, told = generate.load(), {}
    for position, (case, change) in enumerate(CASES.items()):
        first, other = scripts(matrix, position)
        mine = copy.deepcopy(matrix)
        mine["scripts"].update({"dub-1": first, "dub-1-recut": other})
        mine["sources"]["recut"]["subtitles"] = ["translation-1", "reference-1"]
        mine["cases"] = [c for c in matrix["cases"] if c["id"] in ("stereo", "changed-cut")]
        built = generate.build(folder / "whole" / case, mine)
        plan = {"first": f"{case}/first/episode.mkv", "words": first, "reset": bool(change.get("reset"))}
        plan["delete_subtitle"] = bool(change.get("delete_subtitle"))
        videos = {"first": built["stereo"]["video"]}
        if change.get("replace"):
            videos["other"] = built["changed-cut"]["video"]
            plan["replace_with"] = f"{case}/other/episode.mkv"
        if change.get("transcribe"):
            plan["new_words"] = other
        for name, video in videos.items():
            places = folder / "given" / case / name, folder / "withheld" / case / name
            package_inputs.package(video, [AUDIO], TRANSLATION, REFERENCE, *places)
        told[case] = plan
    (folder / "given" / "cases.json").write_text(json.dumps(told), encoding="utf-8")
    return told


def check_image(image, arm):
    """An image names the commit it was built from. A wrong or swapped one would make the table a lie."""
    label = '{{index .Config.Labels "org.opencontainers.image.revision"}}'
    command = ["docker", "image", "inspect", image, "--format", label]
    found = subprocess.run(command, capture_output=True, text=True, check=False)
    if found.returncode or found.stdout.strip() != PINNED[arm][1]:
        raise Failed(f"the {arm} image was not built from {PINNED[arm][1][:8]}")


def replay(image, given, out):
    """Run one version. Nothing it writes survives but its report and its log."""
    out.mkdir()
    settings = {
        "MERGE_ROOTS": "/media/library",
        "MEDIA_ROOT": "/media/library",
        "CONFIG_DIR": "/config",
        "OUTPUT_MODE": "sidecar",
        "REPAIR_BACKEND": "off",
        "RESTORE_BACKEND": "off",
        "MIN_FREE_GB": "0",
        "PUID": "0",
        "PGID": "0",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    inside = Path(__file__).with_name("replay_inside.py")
    command = ["docker", "run", "--rm", "--network", "none", "--read-only"]
    command += [x for place in ("/media", "/config", "/tmp", "/run") for x in ("--tmpfs", place)]
    command += ["-v", f"{given}:/given:ro", "-v", f"{inside}:/replay_inside.py:ro", "-v", f"{out}:/out"]
    command += [x for name, value in settings.items() for x in ("-e", f"{name}={value}")]
    done = subprocess.run([*command, "--entrypoint", "python3", image, "/replay_inside.py"], capture_output=True, check=False)
    if done.returncode or not (out / "result.json").exists():
        raise Failed(f"the container stopped with {done.returncode}: {done.stderr.decode('utf-8', 'replace')[-300:]}")
    return json.loads((out / "result.json").read_text(encoding="utf-8"))


def shown(result, case):
    """(what the version says, what the viewer has) at the end."""
    first, last = result["first"][case]["installed"], result["last"][case]
    has = "nothing" if last["installed"] is None else "earlier" if last["installed"] == first else "new"
    return last["says_delivered"], has


def outcome(says_delivered, has):
    """What C03 counts. A version's own word is not enough: a delivery needs new bytes for this request."""
    if says_delivered:
        return {"new": "delivered", "earlier": "reused", "nothing": "failed"}[has]
    return "pending"


def registration():
    cohort = [
        {
            "id": case,
            "franchise": f"made-up-{case}",
            "show": f"show-{case}",
            "season": "01",
            "source": f"cut-{case}{'-other' if change.get('replace') else ''}",
            "dub": "dub-1",
            "condition": "translated",
            "reference": f"reference-{case}",
        }
        for case, change in CASES.items()
    ]
    spare = [dict(cohort[0], **{k: f"spare-{n}" for k in ("id", "franchise", "show", "source", "reference")}) for n in (1, 2)]
    arm = {"model": "none", "settings": "sidecar", "glossary": "none", "preprocessing": "none"}
    return {
        "protocol": "captionarr-2026-12-23-v2",
        "registration": "predecessor-state-001",
        "purpose": "synthetic",
        "hypothesis": "The later version no longer counts an old subtitle as new work. No caption is scored.",
        "scorer": "word-cues-v1",
        "primary": "wer",
        "evaluation_split": "unseen",
        "experiment": {"factor": "revision", "objective": "superiority", "timing": "unchanged"},
        "limits": {"min_wer_gain_pp": 0.25, "max_show_wer_increase_pp": 0.5, "max_show_names_loss_pp": 1},
        "baseline": {"revision": PINNED["baseline"][1], **arm},
        "candidate": {"revision": PINNED["candidate"][1], **arm},
        "shared": {"hardware": "container", "aliases": "none", "mode": "replay"},
        "cohort": [*cohort, *spare],
        "splits": {"development": [spare[0]["id"]], "validation": [spare[1]["id"]], "unseen": list(CASES)},
    }


def manifest(plan, plan_digest, told, results):
    """The run as C03 wants it. The words were given, so every receipt is a replay of recorded words."""
    rows = {row["id"]: row for row in plan["cohort"]}
    records = []
    for case in CASES:
        for arm in reconcile_run.ARMS:
            says, has = shown(results[arm], case)
            record = {"id": case, "arm": arm, "outcome": outcome(says, has)}
            if record["outcome"] == "delivered":
                last, words = results[arm]["last"][case], told[case].get("new_words", told[case]["words"])
                record["delivery"] = {
                    "published_for": f"{RUN}/{arm}/{case}",
                    "decoded_for": None,
                    "mode": "replay",
                    "profile": plan[arm],
                    "hardware": plan["shared"]["hardware"],
                    "source": rows[case]["source"],
                    "dub": rows[case]["dub"],
                    "condition": rows[case]["condition"],
                    "transcript": f"given-{case}",
                    "input_sha256": last["input"],
                    "words_sha256": digest(json.dumps(words).encode()),
                    "published_sha256": last["installed"],
                    "installed_sha256": last["installed"],
                }
            records.append(record)
    return {"schema": "captionarr-run-v1", "registration_sha256": plan_digest, "run": RUN, "results": records}


def check_inputs(folder, told, results):
    """Both versions must have had the packaged videos, or the comparison means nothing."""
    for case, plan in told.items():
        for moment, video in (("first", plan["first"]), ("last", plan.get("replace_with", plan["first"]))):
            packaged = package_inputs.digest(folder / "given" / video)
            if any(results[arm][moment][case]["input"] != packaged for arm in reconcile_run.ARMS):
                raise Failed(f"{case}: a version did not have the packaged video")


def report(told, results):
    plan = registration()
    raw = json.dumps(plan, indent=2).encode()
    run = manifest(plan, digest(raw), told, results)
    counted = reconcile_run.reconcile(raw, json.dumps(run).encode(), digest(raw), RUN)
    cases = {}
    for case in CASES:
        seen = {arm: shown(results[arm], case) for arm in reconcile_run.ARMS}
        cases[case] = {
            arm: {"says_delivered": s, "viewer_has": h, "counted_as": outcome(s, h), "as_expected": EXPECTED[case][arm] == (s, h)}
            for arm, (s, h) in seen.items()
        }
        cases[case]["pair"] = counted["pairs"][case]["reasons"] or ["eligible"]
    return {"cases": cases, "totals": counted["totals"], "registration": plan, "run": run}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--baseline", required=True, help="image built from " + PINNED["baseline"][1][:8])
    parser.add_argument("--candidate", required=True, help="image built from " + PINNED["candidate"][1][:8])
    parser.add_argument("--out", required=True, type=Path, help="a new folder for the report and the logs")
    a = parser.parse_args()
    try:
        images = {"baseline": a.baseline, "candidate": a.candidate}
        for arm, image in images.items():
            check_image(image, arm)
        out = a.out.resolve()
        out.mkdir(parents=True)
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            told = prepare(folder)
            results = {arm: replay(image, folder / "given", out / arm) for arm, image in images.items()}
            check_inputs(folder, told, results)
        found = report(told, results)
    except (Failed, OSError, ValueError, RuntimeError) as e:
        print(f"the replay did not work: {e}", file=sys.stderr)
        return 2
    (out / "report.json").write_text(json.dumps(found, indent=2) + "\n", encoding="utf-8")
    print(f"{'case':26} {'version':10} {'says delivered':15} {'viewer has':11} {'counted as':11} as expected")
    for case, row in found["cases"].items():
        for arm in reconcile_run.ARMS:
            x = row[arm]
            says, fits = ("yes" if x[k] else "no" for k in ("says_delivered", "as_expected"))
            print(f"{case:26} {arm:10} {says:15} {x['viewer_has']:11} {x['counted_as']:11} {fits}")
    print("pairs:", json.dumps(found["totals"]))
    return 0 if all(row[arm]["as_expected"] for row in found["cases"].values() for arm in reconcile_run.ARMS) else 1


if __name__ == "__main__":
    sys.exit(main())
