"""Black-box tests for C00. All inputs describe imaginary media."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "docs/benchmarks/examples/synthetic-v1.json"
CHECK = ROOT / "tools/check_protocol.py"


class RegistrationTest(unittest.TestCase):
    def setUp(self):
        self.spec = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        self.rows = self.spec["cohort"]
        self.splits = self.spec["splits"]

    def run_check(self, *args, raw=None):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "registration.json"
            path.write_text(json.dumps(self.spec) if raw is None else raw, encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(CHECK), str(path), *args],
                cwd=directory,
                check=False,
                text=True,
                capture_output=True,
                timeout=10,
            )
            self.assertNotIn("Traceback", result.stderr)
            return result

    def rejected(self, reason, *args, **kwargs):
        result = self.run_check(*args, **kwargs)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn(reason, result.stderr)

    def test_related_seasons_cannot_cross_splits(self):
        self.splits["development"].remove("d2")
        self.splits["unseen"].append("d2")
        self.rejected("franchise crosses splits")

    def test_example_reconstructs_the_predeclared_pool(self):
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stderr)
        summary = json.loads(result.stdout)
        self.assertEqual(summary["split_counts"], {"development": 2, "validation": 1, "unseen": 5})
        self.assertEqual(summary["headline"], ["u1", "u2"])
        self.assertEqual(summary["audio_only"], ["u3"])
        self.assertEqual(summary["original"], ["u4"])
        self.assertEqual(summary["unreferenced"], ["u5"])
        self.assertEqual(summary["limits"], self.spec["limits"])
        self.assertEqual(summary["scorer"], self.spec["scorer"])
        self.assertEqual(result.stdout, self.run_check("--expect", summary["sha256"]).stdout)

    def test_lock_detects_threshold_edit(self):
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stderr)
        digest = json.loads(result.stdout)["sha256"]
        self.spec["limits"]["max_show_wer_increase_pp"] = 1
        self.rejected("digest mismatch", "--expect", digest)

    def test_aliasing_a_source_cannot_bypass_the_split(self):
        self.rows[2]["source"] = self.rows[0]["source"]
        self.rejected("source crosses splits")

    def test_duplicate_pair_with_a_new_id(self):
        self.rows[4].update(self.rows[3], id="u2")
        self.rejected("duplicate observation")

    def test_unassigned(self):
        self.splits["unseen"].pop()
        self.rejected("unassigned")

    def test_duplicate_membership(self):
        self.splits["unseen"].append("u1")
        self.rejected("assigned twice")

    def test_unknown_member(self):
        self.splits["validation"].append("v2")
        self.rejected("unknown member")

    def test_invalid_tolerances(self):
        for value in [None, True, -1, "40", float("nan"), float("inf")]:
            with self.subTest(value=value):
                self.spec["limits"]["max_show_wer_increase_pp"] = value
                self.rejected("max_show_wer_increase_pp")

    def test_missing_timing_threshold(self):
        del self.spec["limits"]["max_show_p95_offset_increase_ms"]
        self.rejected("limits")

    def test_incompatible_scorer(self):
        self.spec["scorer"] = "another-scorer"
        self.rejected("scorer")

    def test_no_candidate_scores_in_registration(self):
        self.spec["results"] = {"winner": "candidate"}
        self.rejected("registration")

    def test_duplicate_json_keys(self):
        self.rejected("duplicate key", raw='{"scorer":1, "scorer":2}')

    def test_invalid_inputs_are_not_echoed(self):
        result = self.run_check(raw='{"private-fixture-token":')
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("private-fixture-token", result.stderr)

    def test_reference_reuse_across_splits(self):
        self.rows[2]["reference"] = self.rows[0]["reference"]
        self.rejected("reference crosses splits")

    def test_show_leak_even_if_franchise_is_wrong(self):
        self.rows[2]["show"] = self.rows[0]["show"]
        self.rejected("show crosses splits")

    def test_training_is_never_the_evaluation_pool(self):
        self.spec["evaluation_split"] = "development"
        self.rejected("evaluation split")

    def test_missing_headline_reference(self):
        for row in self.rows[3:6]:
            row["reference"] = None
        self.rejected("no referenced headline")

    def test_bad_shape_does_not_crash(self):
        self.spec["cohort"] = None
        self.rejected("cohort")

    def test_replay_is_classified_separately(self):
        self.spec["shared"]["mode"] = "replay"
        self.spec["evaluation_split"] = "validation"
        output = json.loads(self.run_check().stdout)
        self.assertEqual(output["mode"], "replay")
        self.assertEqual(output["headline"], ["v1"])

    def test_committed_example_matches_the_register(self):
        register = (ROOT / "docs/benchmarks/README.md").read_text(encoding="utf-8")
        output = self.run_check(raw=EXAMPLE.read_text(encoding="utf-8"))
        self.assertEqual(output.returncode, 0, output.stderr)
        self.assertIn(json.loads(output.stdout)["sha256"], register)

    def test_conflicting_labels_for_the_same_performance(self):
        self.rows[5]["reference"] = "different-reference"
        self.rejected("inconsistent performance")

    def test_inconsistent_franchise_for_one_show(self):
        self.rows[5]["franchise"] = "different-franchise"
        self.rejected("inconsistent franchise")
