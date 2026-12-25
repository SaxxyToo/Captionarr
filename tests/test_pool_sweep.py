"""Black-box tests for the sweep pooler. Every report here is invented."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools/pool_sweep.py"


def report(starts, near, offset=0, ends=100, ends_near=50):
    return {
        "counts": {
            "agreement": {
                "starts": starts,
                "starts_near": near,
                "ends": ends,
                "ends_near": ends_near,
                "offset_ms": offset,
            }
        }
    }


class PoolTest(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.root = Path(self.work.name)

    def put(self, episode, value, said):
        folder = self.root / episode / "sweep"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{value}.json").write_text(json.dumps(said), encoding="utf-8")

    def run_tool(self, *args):
        return subprocess.run(
            [sys.executable, str(TOOL), str(self.root), *args], text=True, capture_output=True, check=False
        )

    def test_the_table_prints_numbers_not_names(self):
        self.put("one", 0, report(100, 40))
        self.put("one", 100, report(100, 70))
        self.put("two", 0, report(50, 10))
        self.put("two", 100, report(50, 30))
        said = self.run_tool()
        self.assertEqual(said.returncode, 0, said.stderr)
        lines = said.stdout.splitlines()
        self.assertTrue(lines[1].startswith(" 1"), lines[1])
        self.assertIn("40.0", lines[1])
        self.assertIn("70.0", lines[1])
        self.assertTrue(lines[2].startswith(" 2"), lines[2])
        self.assertIn("20.0", lines[2])
        self.assertNotIn("one", said.stdout)
        self.assertNotIn("two", said.stdout)
        # pooled 0: (40 + 10) / 150 = 33.3 ; pooled 100: (70 + 30) / 150 = 66.7
        self.assertIn("33.3", lines[3])
        self.assertIn("66.7", lines[3])
        self.assertIn("(2)", lines[3])

    def test_an_episode_with_no_zero_is_kept_out_and_says_so(self):
        self.put("anchored", 0, report(100, 40))
        self.put("anchored", 100, report(100, 80))
        self.put("drifting", 100, report(100, 90))
        said = self.run_tool()
        self.assertEqual(said.returncode, 0, said.stderr)
        self.assertIn("no 0 ms", said.stdout)
        pooled = [line for line in said.stdout.splitlines() if line.startswith("pooled")][0]
        self.assertIn("(1)", pooled)

    def test_a_negative_value_does_not_move_the_anchor(self):
        # blindness must be judged where nothing has been moved, whatever the smallest value is
        self.put("fine", -100, report(100, 10))
        self.put("fine", 0, report(100, 40, offset=200))
        self.put("fine", 100, report(100, 80, offset=200))
        said = self.run_tool()
        self.assertEqual(said.returncode, 0, said.stderr)
        self.assertNotIn("blind", said.stdout)
        pooled = [line for line in said.stdout.splitlines() if line.startswith("pooled")][0]
        self.assertIn("(1)", pooled)

    def test_an_episode_missing_a_value_is_left_out_of_the_whole_pool(self):
        self.put("full", 0, report(100, 40))
        self.put("full", 100, report(100, 80))
        self.put("partial", 0, report(100, 90))
        said = self.run_tool()
        self.assertEqual(said.returncode, 0, said.stderr)
        pooled = [line for line in said.stdout.splitlines() if line.startswith("pooled")][0]
        self.assertIn("(1)", pooled)
        self.assertIn("40.0", pooled)
        self.assertIn("80.0", pooled)
        self.assertNotIn("90.0", pooled)
        self.assertIn("missing a value", said.stdout)

    def test_an_episode_that_cannot_answer_is_named_and_left_out(self):
        self.put("good", 0, report(100, 40))
        self.put("good", 100, report(100, 80))
        self.put("blind", 0, report(100, 20, offset=-1420))
        self.put("blind", 100, report(100, 20, offset=-1420))
        said = self.run_tool()
        self.assertEqual(said.returncode, 0, said.stderr)
        self.assertIn("blind", said.stdout)
        self.assertIn("kept out of the pool", said.stdout)
        # the pool must be the good episode alone (80 of 100), not an average with the blind one
        pooled = [line for line in said.stdout.splitlines() if line.startswith("pooled")][0]
        self.assertIn("80.0", pooled)

    def test_an_offset_of_exactly_five_hundred_is_not_blind(self):
        self.put("edge", 0, report(10, 5, offset=500))
        self.put("edge", 100, report(10, 6, offset=500))
        self.assertNotIn("blind", self.run_tool().stdout)

    def test_the_ends_can_be_pooled_instead(self):
        self.put("one", 0, report(100, 40, ends=80, ends_near=20))
        said = self.run_tool("--metric", "ends")
        self.assertEqual(said.returncode, 0, said.stderr)
        self.assertIn("25.0", said.stdout)

    def test_a_folder_with_no_sweeps_is_refused(self):
        said = self.run_tool()
        self.assertEqual(said.returncode, 1)
        self.assertIn("refused", said.stderr)

    def test_a_report_that_is_not_a_scorer_report_is_refused_by_name(self):
        folder = self.root / "broken" / "sweep"
        folder.mkdir(parents=True)
        (folder / "0.json").write_text("{}", encoding="utf-8")
        said = self.run_tool()
        self.assertEqual(said.returncode, 1)
        self.assertIn("refused", said.stderr)


if __name__ == "__main__":
    unittest.main()
