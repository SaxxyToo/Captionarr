"""Pools a sweep of one comparison over several episodes, and says which episodes cannot answer it.

A sweep is one comparison made once for each value of one number — here, how far the whole caption track is moved.
Its reports are ordinary ``score_captions.py`` output, one file per episode per value, laid out as::

    ROOT/<episode>/sweep/<value in ms>.json

This reads them and prints two things: the measure per episode and value, and the same measure pooled over the
episodes that can answer. Both are counted as near-of-matched, the way the scorer counts them.

**An episode that cannot answer is named, never averaged in.** The scorer subtracts a median difference larger than
500 ms (``OFFSET_MS`` in ``score_captions.py``); when an episode's own median is already that large, the subtraction
takes any change of the same size with it and the measure is flat whatever the value is. That is a blind episode,
not a null result, and averaging it in would dilute an effect with arithmetic instead of evidence.

    python3 -B tools/pool_sweep.py ROOT --metric starts
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BLIND_MS = 500  # the scorer's own OFFSET_MS: past this, a change of that size is subtracted away


class Refused(Exception):
    """The reports cannot be read as a sweep. The message says which file."""


def read(path: Path) -> dict:
    """The counts of one report, and the offset it was measured at."""
    try:
        said = json.loads(path.read_text(encoding="utf-8"))
        agreement = said["counts"]["agreement"]
        return {
            "starts": int(agreement["starts"]),
            "starts_near": int(agreement["starts_near"]),
            "ends": int(agreement["ends"]),
            "ends_near": int(agreement["ends_near"]),
            "offset": int(agreement.get("offset_ms") or 0),
        }
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise Refused(f"{path.name} is not a scorer report") from error


def sweeps(root: Path) -> tuple[dict[str, dict[int, dict]], list[str], list[str], list[str]]:
    """Every episode's results by value; those that cannot answer; those with nothing compared; those with no zero."""
    if not root.is_dir():
        raise Refused("there is no folder of reports at that place")
    out, blind, empty, anchorless = {}, [], [], []
    for episode in sorted(one for one in root.iterdir() if one.is_dir()):
        folder = episode / "sweep"
        if not folder.is_dir():
            continue
        said = {}
        for report in folder.glob("*.json"):
            step = report.stem.removesuffix("ms")
            try:
                value = int(step)
            except ValueError:
                continue
            said[value] = read(report)
        if not said:
            continue
        out[episode.name] = said
        zero = said.get(0)
        if zero is None:
            # Blindness is judged where nothing has been moved yet. A grid may include negative values, so it is the
            # zero that is the anchor, not the smallest value present.
            anchorless.append(episode.name)
        elif abs(zero["offset"]) > BLIND_MS:
            blind.append(episode.name)
        elif zero["starts"] == 0 and zero["ends"] == 0:
            empty.append(episode.name)
    if not out:
        raise Refused("no episode has a sweep of reports in that folder")
    return out, blind, empty, anchorless


def share(entry: dict, metric: str) -> float:
    """Near-of-matched, in percent, for the metric asked for."""
    total = entry[metric]
    return 100.0 * entry[f"{metric}_near"] / total if total else float("nan")


def complete(found: dict[str, dict[int, dict]], skip: list[str], labels: list[int]) -> list[str]:
    """The episodes that can answer at every value. The pool is counted over these and only these.

    A pool whose population changes with the value is not a comparison: a column could improve because a difficult
    episode dropped out of it. So an episode missing any value is left out of the pool entirely, and said so."""
    return [name for name, one in found.items() if name not in skip and all(label in one for label in labels)]


def pool(found: dict[str, dict[int, dict]], usable: list[str], labels: list[int], metric: str) -> list[float]:
    """The measure over one fixed set of episodes, counted together rather than averaged."""
    pooled = []
    for label in labels:
        entries = [found[name][label] for name in usable]
        total = sum(one[metric] for one in entries)
        pooled.append(100.0 * sum(one[f"{metric}_near"] for one in entries) / total if total else float("nan"))
    return pooled


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Sweep one measurement across episodes, and pool it.",
        epilog="Rows are numbered, never named: a report of this kind is pasted into issues, and an episode's folder "
        "name is usually the show. Pass the same folder order every time and the numbers mean the same episode.",
    )
    parser.add_argument("root", type=Path, help="folder holding <episode>/sweep/<value>.json")
    parser.add_argument("--metric", default="starts", choices=["starts", "ends"], help="which count to show")
    said = parser.parse_args(argv)
    try:
        found, blind, empty, anchorless = sweeps(said.root)
    except Refused as error:
        print(f"refused: {error}", file=sys.stderr)
        return 1
    labels = sorted({label for one in found.values() for label in one})
    skip = blind + empty + anchorless
    usable = complete(found, skip, labels)
    print("episode".ljust(18) + "".join(f"{label:>8}" for label in labels))
    for number, (name, one) in enumerate(found.items(), start=1):
        cells = []
        for label in labels:
            value = share(one[label], said.metric) if label in one else float("nan")
            cells.append(f"{value:7.1f}" if value == value else "      -")  # a label with nothing compared is a dash
        if name in blind:
            note = "   blind"
        elif name in empty:
            note = "   nothing compared"
        elif name in anchorless:
            note = "   no 0 ms"
        elif name not in usable:
            note = "   missing a value"
        else:
            note = ""
        print(f"{number:>2}".ljust(18) + "".join(cells) + note)
    pooled = pool(found, usable, labels, said.metric)
    print(f"pooled ({len(usable)})".ljust(18) + "".join(f"{value:7.1f}" if value == value else "      -" for value in pooled))
    if any(value != value for value in pooled):
        print("a dash in the pooled row means no episode in the pool has a comparison at that value")
    if blind:
        print(f"\nkept out of the pool: {len(blind)} episode(s) whose median offset is past {BLIND_MS} ms, so a")
        print("change of the same size is subtracted away and the measure cannot move.")
    if anchorless:
        print(f"kept out of the pool: {len(anchorless)} episode(s) with no 0 ms report, which is where blindness and")
        print("the population are anchored.")
    if len(usable) < len(found) - len(skip):
        print(f"kept out of the pool: {len(found) - len(skip) - len(usable)} episode(s) missing at least one value,")
        print("so that the same episodes are counted at every value.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
