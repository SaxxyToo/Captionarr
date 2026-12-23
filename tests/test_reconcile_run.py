"""C03 checks the report from a different directory, using only synthetic receipts."""

import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.fixtures.episodes import generate

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "docs/benchmarks/examples"
CHECK = ROOT / "tools/reconcile_run.py"


class RunReport(unittest.TestCase):
    def setUp(self):
        self.registration = (EXAMPLES / "synthetic-v2.json").read_bytes()
        self.run = json.loads((EXAMPLES / "run-v1.json").read_bytes())
        self.results = self.run["results"]
        self.left, self.right = (r["delivery"] for r in self.results[:2])

    def invoke(self, *, raw=None, expected=None):
        with tempfile.TemporaryDirectory() as tmp:
            plan = Path(tmp) / "plan.json"
            manifest = Path(tmp) / "results.json"
            plan.write_bytes(self.registration)
            manifest.write_bytes(raw if raw is not None else json.dumps(self.run).encode())
            result = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(CHECK),
                    str(plan),
                    str(manifest),
                    "--run",
                    "mock-01",
                    "--expect",
                    expected or hashlib.sha256(self.registration).hexdigest(),
                ],
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
                cwd=tmp,
            )
            self.assertEqual(set(Path(tmp).iterdir()), {plan, manifest})
            self.assertNotIn("Traceback", result.stderr)
            return result

    def report(self, status=1):
        result = self.invoke()
        self.assertEqual(result.returncode, status, result.stderr)
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout)

    def rejected(self, code, **kwargs):
        result = self.invoke(**kwargs)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertEqual(json.loads(result.stderr), {"error": code})

    def test_retained_after_reset_then_verified_identical_rebuild(self):
        delivered = self.results[1]
        self.results[1] = {"id": "u1", "arm": "candidate", "outcome": "reused"}
        reset = self.report()
        self.assertEqual(reset["totals"]["fresh"], 0)
        self.assertEqual(reset["pairs"]["u1"]["reasons"], ["candidate_reused"])
        self.results[1] = delivered
        # The same bytes as C01's earlier delivery can legitimately be written again.
        words = generate.load()["scripts"]["dub-1"]
        digest = generate.sha256(generate.ass(words).encode())
        self.assertEqual(self.left["installed_sha256"], digest)
        self.assertEqual(self.right["installed_sha256"], digest)
        self.assertEqual(self.report()["totals"]["fresh"], 1)

    def test_all_requests_reconcile_even_with_mixed_outcomes(self):
        report = self.report()
        self.assertFalse(report["complete"])
        self.assertEqual(
            report["totals"],
            {"requested": 5, "eligible": 1, "excluded": 4, "fresh": 1, "replay": 0},
        )
        self.assertEqual(report["by_pool"]["headline"]["requested"], 2)
        self.assertEqual(report["by_pool"]["audio_only"]["eligible"], 0)
        self.assertEqual(report["by_condition"]["translated"]["requested"], 3)
        for group in ("by_condition", "by_pool"):
            for counts in report[group].values():
                self.assertEqual(counts["eligible"] + counts["excluded"], counts["requested"])
        for arm in ("baseline", "candidate"):
            counts = report["arms"][arm]
            self.assertEqual(counts["requested"], 5)
            self.assertEqual(sum(counts["outcomes"].values()), 5)
            self.assertEqual(counts["completed"], 2)
        self.assertEqual(report["pairs"]["u5"]["reasons"], ["no_reference", "baseline_pending"])
        self.assertEqual(report["pairs"]["u3"]["reasons"], ["baseline_held", "candidate_failed"])
        self.results.reverse()
        self.assertEqual(self.report(), report)

    def test_missing_duplicate_and_unplanned_results(self):
        item = self.results.pop()
        self.rejected("missing_result")
        self.results.extend([item, item])
        self.rejected("duplicate_result")
        self.results.pop()
        item["id"] = "d1"
        self.rejected("unexpected_result")

    def test_invalid_outcome_or_arm(self):
        self.results[-1]["arm"] = []
        self.rejected("unexpected_result")
        self.results[-1]["arm"] = "candidate"
        self.results[-1]["outcome"] = "success"
        self.rejected("invalid_outcome")

    def test_inconsistent_evidence_is_rejected_even_for_unreferenced_items(self):
        del self.results[-1]["delivery"]
        self.rejected("invalid_result")

    def test_reuse_cannot_smuggle_a_delivery(self):
        self.results[0]["outcome"] = "reused"
        self.rejected("invalid_result")

    def test_stale_receipts_and_false_delivery(self):
        for key, value, code in (
            ("decoded_for", "previous/candidate/u1", "decode_mismatch"),
            ("published_for", self.left["published_for"], "publication_mismatch"),
            ("installed_sha256", "0" * 64, "output_mismatch"),
            ("published_sha256", None, "invalid_digest"),
            ("transcript", None, "invalid_transcript"),
            ("profile", self.left["profile"], "profile_mismatch"),
            ("hardware", "other-device", "profile_mismatch"),
            ("condition", "audio_only", "source_mismatch"),
            ("source", "other-cut", "source_mismatch"),
            ("dub", "other-dub", "source_mismatch"),
            ("input_sha256", "1" * 64, "input_mismatch"),
        ):
            with self.subTest(key=key):
                old = self.right[key]
                self.right[key] = value
                self.rejected(code)
                self.right[key] = old

    def test_relabelled_run_and_unlocked_registration(self):
        self.rejected("invalid_registration", expected="1" * 64)
        self.run["registration_sha256"] = "0" * 64
        self.rejected("registration_mismatch")
        self.run["run"] = "yesterday"
        self.rejected("run_mismatch")

    def test_archived_registration_cannot_be_scored(self):
        self.registration = (EXAMPLES / "synthetic-v1.json").read_bytes()
        self.rejected("archived_registration")

    def test_malformed_input_and_duplicate_keys_do_not_echo_private_data(self):
        for raw in [b'{"private":0,"private":1}', b"{", b"\xff", b"[" * 2000]:
            self.rejected("invalid_json", raw=raw)
        self.run["results"] = None
        self.rejected("invalid_manifest")

    def test_replay_never_counts_as_a_fresh_decode(self):
        self.right.update(mode="replay", decoded_for=None)
        report = self.report()
        self.assertEqual(report["totals"]["fresh"], 0)
        self.assertEqual(report["pairs"]["u1"]["reasons"], ["candidate_mode_mismatch"])
        self.right["decoded_for"] = "mock-01/candidate/u1"
        self.rejected("decode_mismatch")

    def test_replay_requires_identical_recorded_words_and_revision(self):
        spec = json.loads(self.registration)
        spec["shared"]["mode"] = "replay"
        self.registration = json.dumps(spec).encode()
        self.run["registration_sha256"] = hashlib.sha256(self.registration).hexdigest()
        for d in (self.left, self.right):
            d.update(mode="replay", decoded_for=None)
        self.rejected("transcript_mismatch")
        self.right["transcript"] = self.left["transcript"]
        self.right["words_sha256"] = "4" * 64
        self.rejected("transcript_mismatch")
        self.right["words_sha256"] = self.left["words_sha256"]
        report = self.report()
        self.assertEqual(report["totals"]["fresh"], 0)
        self.assertEqual(report["totals"]["replay"], 1)

    def deliver_all(self):
        self.run = json.loads((EXAMPLES / "run-v1.json").read_bytes())
        self.results = self.run["results"]
        spec = json.loads(self.registration)
        rows = {row["id"]: row for row in spec["cohort"]}
        for result in self.results:
            key, arm = result["id"], result["arm"]
            tag = f"{key}-{arm}"
            receipt = f"mock-01/{arm}/{key}"
            delivery = copy.deepcopy(self.left if arm == "baseline" else self.right)
            delivery.update({k: rows[key][k] for k in ("source", "dub", "condition")})
            output = hashlib.sha256(("output-" + tag).encode()).hexdigest()
            delivery.update(
                decoded_for=receipt,
                published_for=receipt,
                transcript=f"t-{tag}",
                input_sha256=hashlib.sha256(key.encode()).hexdigest(),
                words_sha256=hashlib.sha256(("words-" + key).encode()).hexdigest(),
                published_sha256=output,
                installed_sha256=output,
            )
            result.update(outcome="delivered", delivery=delivery)
        return rows

    def test_complete_referenced_pairs_stay_in_their_own_pools(self):
        self.deliver_all()
        report = self.report(status=0)
        self.assertTrue(report["complete"])
        self.assertEqual(report["by_pool"]["headline"]["fresh"], 2)
        self.assertEqual(report["by_pool"]["audio_only"]["fresh"], 1)
        self.assertEqual(report["by_pool"]["original"]["fresh"], 1)
        self.assertEqual(report["pairs"]["u5"]["reasons"], ["no_reference"])
        self.assertEqual(report["totals"]["fresh"], 4)

    def test_shared_evidence_between_episodes_is_rejected(self):
        def cells():
            return {(r["id"], r["arm"]): r for r in self.results}

        # u2 borrows u1's packaged input on both arms.
        self.deliver_all()
        c = cells()
        u1_input = c["u1", "baseline"]["delivery"]["input_sha256"]
        for arm in ("baseline", "candidate"):
            c["u2", arm]["delivery"]["input_sha256"] = u1_input
        self.rejected("input_reused")

        # u3 (audio only) reuses u1's translated input despite the shared source.
        self.deliver_all()
        c = cells()
        for arm in ("baseline", "candidate"):
            c["u3", arm]["delivery"]["input_sha256"] = c["u1", "baseline"]["delivery"][
                "input_sha256"
            ]
        self.rejected("input_reused")

        # u2 reports u1's words under another source.
        self.deliver_all()
        c = cells()
        c["u2", "baseline"]["delivery"]["words_sha256"] = c["u1", "baseline"]["delivery"][
            "words_sha256"
        ]
        self.rejected("words_reused")

        # u2 reports u1's subtitle bytes under another source.
        self.deliver_all()
        c = cells()
        output = c["u1", "baseline"]["delivery"]["installed_sha256"]
        for key in ("published_sha256", "installed_sha256"):
            c["u2", "baseline"]["delivery"][key] = output
        self.rejected("output_reused")

        # The unreferenced observation cannot reuse another episode's bytes either.
        self.deliver_all()
        c = cells()
        output = c["u1", "baseline"]["delivery"]["installed_sha256"]
        for key in ("published_sha256", "installed_sha256"):
            c["u5", "candidate"]["delivery"][key] = output
        self.rejected("output_reused")

        # A single delivered arm cannot borrow another request's input while its mate is held.
        self.deliver_all()
        c = cells()
        c["u1", "baseline"] = {"id": "u1", "arm": "baseline", "outcome": "held"}
        c["u1", "candidate"]["delivery"]["input_sha256"] = c["u2", "baseline"]["delivery"][
            "input_sha256"
        ]
        self.rejected("input_reused")

        # An input digest is not evidence of words.
        self.deliver_all()
        c = cells()
        delivery = c["u1", "baseline"]["delivery"]
        delivery["words_sha256"] = delivery["input_sha256"]
        self.rejected("digest_reused")

    def test_one_source_may_share_words_and_output_across_conditions(self):
        self.deliver_all()
        c = {(r["id"], r["arm"]): r for r in self.results}
        u1 = c["u1", "baseline"]["delivery"]
        for arm in ("baseline", "candidate"):
            delivery = c["u3", arm]["delivery"]
            delivery["words_sha256"] = u1["words_sha256"]
            for key in ("published_sha256", "installed_sha256"):
                delivery[key] = u1[key]
        report = self.report(status=0)
        self.assertTrue(report["complete"])
        self.assertEqual(report["totals"]["eligible"], 4)

    def test_two_dubs_of_one_source_cannot_share_words_or_output(self):
        plan = json.loads(self.registration)
        first = next(row for row in plan["cohort"] if row["id"] == "u1")
        plan["cohort"].append(dict(first, id="u6", dub="v9", reference="ref-second-dub"))
        plan["splits"]["unseen"].append("u6")
        self.registration = json.dumps(plan).encode()
        for borrowed, code in (
            ((), None),
            (("words_sha256",), "words_reused"),
            (("published_sha256", "installed_sha256"), "output_reused"),
        ):
            with self.subTest(borrowed=borrowed):
                self.deliver_all()
                self.run["registration_sha256"] = hashlib.sha256(self.registration).hexdigest()
                for result in [r for r in self.results if r["id"] == "u1"]:
                    arm, delivery = result["arm"], dict(result["delivery"])
                    own = {
                        key: hashlib.sha256(f"u6-{key[:5]}-{arm}".encode()).hexdigest()
                        for key in ("input_sha256", "words_sha256")
                    }
                    own["input_sha256"] = hashlib.sha256(b"u6").hexdigest()
                    output = hashlib.sha256(f"u6-output-{arm}".encode()).hexdigest()
                    own.update(published_sha256=output, installed_sha256=output)
                    receipt = f"mock-01/{arm}/u6"
                    own = {key: value for key, value in own.items() if key not in borrowed}
                    delivery.update(
                        own,
                        dub="v9",
                        transcript=f"t-u6-{arm}",
                        decoded_for=receipt,
                        published_for=receipt,
                    )
                    self.results.append(dict(result, id="u6", delivery=delivery))
                if code:
                    self.rejected(code)
                else:
                    self.assertEqual(self.report(status=0)["totals"]["eligible"], 5)

    def test_same_fresh_transcript_cannot_stand_for_two_decodes(self):
        self.right["transcript"] = self.left["transcript"]
        self.rejected("duplicate_decode")

    def test_malformed_record_shapes(self):
        for raw in (b"null", b"[]", b'{"schema":"unsupported"}'):
            self.rejected("invalid_manifest", raw=raw)
        self.results[0]["delivery"] = True
        self.rejected("invalid_delivery")
        self.results[0] = []
        self.rejected("invalid_result")

    def test_one_transcript_cannot_describe_two_sources(self):
        for delivery in (self.left, self.results[2]["delivery"]):
            delivery.update(mode="replay", decoded_for=None, transcript="shared-revision")
        self.rejected("transcript_mismatch")

    def test_fresh_and_replay_are_separate_even_with_identical_words(self):
        self.left.update(mode="replay", decoded_for=None)
        self.right.update(mode="replay", decoded_for=None, transcript=self.left["transcript"])
        report = self.report()
        self.assertEqual(report["totals"]["fresh"], 0)
        self.assertEqual(report["totals"]["replay"], 0)
        self.assertEqual(
            report["pairs"]["u1"]["reasons"], ["baseline_mode_mismatch", "candidate_mode_mismatch"]
        )
