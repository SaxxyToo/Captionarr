"""Validate a Captionarr benchmark registration. No media access or scoring."""

import argparse
import hashlib
import json
import math
import re
import sys
from pathlib import Path

PROTOCOL = "captionarr-2026-12-23-v1"
SCORER = "word-cues-v1"
SPLITS = ("development", "validation", "unseen")
LIMITS = (
    "min_wer_gain_pp",
    "max_show_wer_increase_pp",
    "max_show_names_loss_pp",
    "max_show_p95_onset_increase_ms",
    "max_show_p95_offset_increase_ms",
    "max_show_boundary_f1_loss_pp",
)


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate key")
        obj[key] = value
    return obj


def fields(obj, required, label):
    if not isinstance(obj, dict) or obj.keys() != set(required):
        raise ValueError(f"invalid {label} fields")


def identifier(value, label):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,95}", value):
        raise ValueError(f"invalid {label} identifier")


def validate_plan(spec):
    fields(
        spec,
        (
            "protocol",
            "registration",
            "purpose",
            "hypothesis",
            "scorer",
            "primary",
            "evaluation_split",
            "limits",
            "baseline",
            "candidate",
            "shared",
            "cohort",
            "splits",
        ),
        "registration",
    )
    identifier(spec["registration"], "registration")
    if spec["purpose"] not in ("synthetic", "proposal"):
        raise ValueError("invalid purpose")
    if spec["protocol"] != PROTOCOL or spec["primary"] != "wer":
        raise ValueError("unsupported protocol or primary measure")
    if spec["scorer"] != SCORER:
        raise ValueError("unsupported scorer")
    if not isinstance(spec["hypothesis"], str) or not spec["hypothesis"].strip():
        raise ValueError("missing hypothesis")
    if spec["evaluation_split"] not in ("validation", "unseen"):
        raise ValueError("invalid evaluation split")

    fields(spec["limits"], LIMITS, "limits")
    for name, value in spec["limits"].items():
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise ValueError(f"invalid limit {name}")
    if spec["limits"]["min_wer_gain_pp"] == 0:
        raise ValueError("min_wer_gain_pp must be positive")

    for name in ("baseline", "candidate", "shared"):
        keys = (
            ("hardware", "glossary", "aliases", "preprocessing", "mode")
            if name == "shared"
            else ("revision", "model", "settings")
        )
        fields(spec[name], keys, name)
        for key in keys:
            identifier(spec[name][key], key)
    if spec["baseline"] == spec["candidate"]:
        raise ValueError("identical comparison profiles")
    if spec["shared"]["mode"] not in ("fresh", "replay"):
        raise ValueError("invalid comparison mode")


def split_membership(splits):
    fields(splits, SPLITS, "splits")
    membership = {}
    for split in SPLITS:
        ids = splits[split]
        if not isinstance(ids, list) or not ids:
            raise ValueError(f"invalid or empty {split} split")
        for item in ids:
            identifier(item, "member")
            if item in membership:
                raise ValueError("member assigned twice")
            membership[item] = split
    return membership


def populations(spec):
    membership = split_membership(spec["splits"])
    pools = {"headline": [], "audio_only": [], "original": [], "unreferenced": []}
    seen = set()
    groups = {}
    shows = {}
    performances = {}
    if not isinstance(spec["cohort"], list) or not spec["cohort"]:
        raise ValueError("invalid cohort")
    for row in spec["cohort"]:
        fields(
            row,
            ("id", "franchise", "show", "season", "source", "dub", "condition", "reference"),
            "cohort",
        )
        for key, value in row.items():
            if key != "reference" or value is not None:
                identifier(value, key)
        if row["condition"] not in ("translated", "audio_only", "original"):
            raise ValueError("unknown condition")
        split = membership.pop(row["id"], None)
        if split is None:
            raise ValueError("unassigned or repeated cohort id")
        # Identity checks span all conditions, even those excluded from scoring.
        for key in ("franchise", "show", "source", "reference"):
            if row[key] is None:
                continue
            if groups.setdefault((key, row[key]), split) != split:
                raise ValueError(f"{key} crosses splits")
        if shows.setdefault(row["show"], row["franchise"]) != row["franchise"]:
            raise ValueError("inconsistent franchise for show")
        # A paired audio-only replay must retain the translated run's answer key.
        performance = row["source"], row["dub"]
        context = row["show"], row["season"], row["reference"], row["condition"] == "original"
        if performances.setdefault(performance, context) != context:
            raise ValueError("inconsistent performance metadata")
        observation = performance, row["condition"]
        if observation in seen:
            raise ValueError("duplicate observation")
        seen.add(observation)
        if split == spec["evaluation_split"]:
            pool = "headline" if row["condition"] == "translated" else row["condition"]
            pools["unreferenced" if row["reference"] is None else pool].append(row["id"])
    if membership:
        raise ValueError("unknown member in split")
    if not pools["headline"]:
        raise ValueError("no referenced headline population")
    return {key: sorted(ids) for key, ids in pools.items()}


def check(raw, expected=None):
    digest = hashlib.sha256(raw).hexdigest()
    if expected is not None and digest != expected:
        raise ValueError("digest mismatch")
    spec = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
    validate_plan(spec)
    pools = populations(spec)
    return {
        "sha256": digest,
        **{
            key: spec[key]
            for key in (
                "protocol",
                "registration",
                "purpose",
                "scorer",
                "evaluation_split",
                "primary",
                "limits",
            )
        },
        "mode": spec["shared"]["mode"],
        "split_counts": {key: len(ids) for key, ids in spec["splits"].items()},
        **pools,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--expect", help="previously recorded SHA-256 of the exact manifest bytes")
    args = parser.parse_args()
    try:
        report = check(args.manifest.read_bytes(), args.expect)
    except (OSError, UnicodeError, json.JSONDecodeError, OverflowError, RecursionError):
        print("invalid or unreadable registration", file=sys.stderr)
        return 2
    except ValueError as error:
        print(f"registration rejected: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
