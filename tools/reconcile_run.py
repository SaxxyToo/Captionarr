"""Reconcile synthetic or exported build receipts against a locked v2 registration."""

import argparse
import json
import re
import sys
from pathlib import Path

if __package__:
    from .check_protocol import check, identifier, unique_object
else:
    from check_protocol import check, identifier, unique_object

ARMS = ("baseline", "candidate")
OUTCOMES = ("delivered", "reused", "held", "failed", "skipped", "cancelled", "pending")
POOLS = ("headline", "audio_only", "original", "unreferenced")
DIGESTS = ("input_sha256", "words_sha256", "published_sha256", "installed_sha256")
DELIVERY = {
    "published_for",
    "decoded_for",
    "mode",
    "profile",
    "hardware",
    "source",
    "dub",
    "condition",
    "transcript",
    *DIGESTS,
}


class InvalidRun(ValueError):
    """Only stable diagnostic codes may be returned to the caller."""


def require(valid, code):
    if not valid:
        raise InvalidRun(code)


def validate_delivery(receipt, request, row, arm, plan, decodes):
    require(isinstance(receipt, dict) and receipt.keys() == DELIVERY, "invalid_delivery")
    require(receipt["published_for"] == request, "publication_mismatch")
    require(
        receipt["profile"] == plan[arm] and receipt["hardware"] == plan["shared"]["hardware"],
        "profile_mismatch",
    )
    require(all(receipt[k] == row[k] for k in ("source", "dub", "condition")), "source_mismatch")
    for key in DIGESTS:
        value = receipt[key]
        require(isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value), "invalid_digest")
    require(receipt["published_sha256"] == receipt["installed_sha256"], "output_mismatch")
    try:
        identifier(receipt["transcript"], "transcript")
    except ValueError:
        raise InvalidRun("invalid_transcript") from None

    require(receipt["mode"] in ("fresh", "replay"), "invalid_mode")
    if receipt["mode"] == "fresh":
        require(receipt["decoded_for"] == request, "decode_mismatch")
        # Transcript IDs identify production events. Two events can contain identical words.
        require(receipt["transcript"] not in decodes, "duplicate_decode")
        decodes.add(receipt["transcript"])
    else:
        require(receipt["decoded_for"] is None, "decode_mismatch")


def index_results(manifest, rows, plan):
    results = {}
    decodes = set()
    transcripts = {}
    inputs = {}
    outputs = {}
    words = {}
    for item in manifest["results"]:
        keys = {"id", "arm", "outcome"}
        require(isinstance(item, dict) and keys <= item.keys(), "invalid_result")
        member, arm, outcome = item["id"], item["arm"], item["outcome"]
        require(isinstance(member, str) and member in rows and arm in ARMS, "unexpected_result")
        require((member, arm) not in results, "duplicate_result")
        require(outcome in OUTCOMES, "invalid_outcome")
        if outcome == "delivered":
            keys.add("delivery")
        require(item.keys() == keys, "invalid_result")
        if outcome == "delivered":
            request = f"{manifest['run']}/{arm}/{member}"
            receipt = item["delivery"]
            validate_delivery(receipt, request, rows[member], arm, plan, decodes)
            identity = (
                receipt["source"],
                receipt["dub"],
                receipt["condition"],
                receipt["input_sha256"],
                receipt["words_sha256"],
            )
            require(
                transcripts.setdefault(receipt["transcript"], identity) == identity,
                "transcript_mismatch",
            )
            # One packaged input belongs to one source, dub and condition.
            observation = receipt["source"], receipt["dub"], receipt["condition"]
            require(
                inputs.setdefault(receipt["input_sha256"], observation) == observation,
                "input_reused",
            )
            # Bytes or recorded words may match between conditions of one performance, never two.
            # One source can hold two dubs.
            performance = receipt["source"], receipt["dub"]
            require(
                outputs.setdefault(receipt["installed_sha256"], performance) == performance,
                "output_reused",
            )
            require(
                words.setdefault(receipt["words_sha256"], performance) == performance,
                "words_reused",
            )
            require(
                receipt["words_sha256"] != receipt["input_sha256"]
                and receipt["installed_sha256"] != receipt["input_sha256"],
                "digest_reused",
            )
        results[member, arm] = item
    require(len(results) == len(rows) * len(ARMS), "missing_result")
    return results


def pair_reasons(pair, pool, mode):
    reasons = ["no_reference"] if pool == "unreferenced" else []
    for arm, item in pair.items():
        if item["outcome"] != "delivered":
            reasons.append(f"{arm}_{item['outcome']}")
        elif item["delivery"]["mode"] != mode:
            reasons.append(f"{arm}_mode_mismatch")
    if all("delivery" in item for item in pair.values()):
        left, right = (pair[arm]["delivery"] for arm in ARMS)
        require(left["input_sha256"] == right["input_sha256"], "input_mismatch")
        if left["mode"] == right["mode"] == "replay":
            require(
                left["transcript"] == right["transcript"]
                and left["words_sha256"] == right["words_sha256"],
                "transcript_mismatch",
            )
    return reasons


def counts():
    return {"requested": 0, "eligible": 0, "excluded": 0, "fresh": 0, "replay": 0}


def summarize(manifest, registration, plan):
    # The locked evaluation population is the denominator, even when no work finished.
    pools = {member: pool for pool in POOLS for member in registration[pool]}
    rows = {row["id"]: row for row in plan["cohort"] if row["id"] in pools}
    results = index_results(manifest, rows, plan)
    mode = registration["mode"]
    arms = {}
    for arm in ARMS:
        outcomes = dict.fromkeys(OUTCOMES, 0)
        for member in rows:
            outcomes[results[member, arm]["outcome"]] += 1
        arms[arm] = {
            "requested": len(rows),
            "completed": outcomes["delivered"],
            "outcomes": outcomes,
        }

    totals = counts()
    by_pool = {pool: counts() for pool in POOLS}
    by_condition = {}
    pairs = {}
    complete = True
    for member in sorted(rows):
        pool, condition = pools[member], rows[member]["condition"]
        pair = {arm: results[member, arm] for arm in ARMS}
        reasons = pair_reasons(pair, pool, mode)
        outcomes = {arm: item["outcome"] for arm, item in pair.items()}
        pairs[member] = {
            "pool": pool,
            "condition": condition,
            "outcomes": outcomes,
            "eligible": not reasons,
            "reasons": reasons,
        }
        if "pending" in outcomes.values() or (pool != "unreferenced" and reasons):
            complete = False
        for summary in (totals, by_pool[pool], by_condition.setdefault(condition, counts())):
            summary["requested"] += 1
            if reasons:
                summary["excluded"] += 1
            else:
                summary["eligible"] += 1
                summary[mode] += 1

    return {
        "schema": "captionarr-report-v1",
        "run": manifest["run"],
        "registration_sha256": registration["sha256"],
        "purpose": registration["purpose"],
        "scorer": registration["scorer"],
        "mode": mode,
        "complete": complete,
        "arms": arms,
        "totals": totals,
        "by_pool": by_pool,
        "by_condition": by_condition,
        "pairs": pairs,
    }


def reconcile(registration_bytes, manifest_bytes, expected, run):
    require(isinstance(expected, str), "invalid_registration")
    try:
        registration = check(registration_bytes, expected)
        plan = json.loads(registration_bytes.decode("utf-8"), object_pairs_hook=unique_object)
    except (ValueError, RecursionError, OverflowError):
        raise InvalidRun("invalid_registration") from None
    require(not registration["archived"], "archived_registration")
    try:
        manifest = json.loads(manifest_bytes.decode("utf-8"), object_pairs_hook=unique_object)
    except (ValueError, RecursionError, OverflowError):
        raise InvalidRun("invalid_json") from None
    require(
        isinstance(manifest, dict)
        and manifest.keys() == {"schema", "registration_sha256", "run", "results"}
        and manifest["schema"] == "captionarr-run-v1"
        and isinstance(manifest["results"], list),
        "invalid_manifest",
    )
    try:
        identifier(run, "run")
    except ValueError:
        raise InvalidRun("invalid_run") from None
    require(manifest["run"] == run, "run_mismatch")
    require(manifest["registration_sha256"] == registration["sha256"], "registration_mismatch")
    return summarize(manifest, registration, plan)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("registration", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--expect", required=True, help="reviewed SHA-256 of the registration")
    parser.add_argument("--run", required=True, help="scheduled run ID")
    args = parser.parse_args()
    try:
        report = reconcile(
            args.registration.read_bytes(), args.manifest.read_bytes(), args.expect, args.run
        )
    except (InvalidRun, OSError) as exc:
        code = str(exc) if isinstance(exc, InvalidRun) else "unreadable_input"
        print(json.dumps({"error": code}), file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["complete"] else 1


if __name__ == "__main__":
    sys.exit(main())
