"""The parts of the predecessor replay that need no container (C04). The replay itself needs Docker and is run by hand."""

import copy
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.fixtures.episodes import generate
from tools import package_inputs, reconcile_run
from tools import replay_predecessor as tool


def observed(told, folder, seen=None):
    """What two containers would report for these (says delivered, viewer has) pairs."""
    seen, results = seen or tool.EXPECTED, {arm: {"first": {}, "last": {}} for arm in reconcile_run.ARMS}
    for case, plan in told.items():
        last_video = plan.get("replace_with", plan["first"])
        for arm in reconcile_run.ARMS:
            says, has = seen[case][arm]
            old, new = tool.digest(f"old {case} {arm}".encode()), tool.digest(f"new {case} {arm}".encode())
            results[arm]["first"][case] = {
                "installed": old,
                "says_delivered": True,
                "input": package_inputs.digest(folder / "given" / plan["first"]),
            }
            results[arm]["last"][case] = {
                "installed": {"nothing": None, "earlier": old, "new": new}[has],
                "says_delivered": says,
                "input": package_inputs.digest(folder / "given" / last_video),
            }
    return results


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is not installed")
class PredecessorReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.folder = Path(temporary.name)
        cls.told = tool.prepare(cls.folder)

    def test_the_recorded_behaviour_gives_one_pair_of_five(self):
        found = tool.report(self.told, observed(self.told, self.folder))
        self.assertEqual(found["totals"], {"requested": 5, "eligible": 1, "excluded": 4, "fresh": 0, "replay": 1})
        self.assertEqual(found["cases"]["replaced-and-transcribed"]["pair"], ["eligible"])
        self.assertTrue(all(row[arm]["as_expected"] for row in found["cases"].values() for arm in reconcile_run.ARMS))

    def test_a_version_that_calls_the_old_subtitle_delivered_is_not_believed(self):
        row = tool.report(self.told, observed(self.told, self.folder))["cases"]
        self.assertEqual(row["video-replaced"]["baseline"]["counted_as"], "reused")
        self.assertEqual(row["subtitle-deleted"]["baseline"]["counted_as"], "failed")
        self.assertIn("baseline_reused", row["video-replaced"]["pair"])
        self.assertIn("candidate_pending", row["video-replaced"]["pair"])

    def test_other_behaviour_is_reported(self):
        seen = copy.deepcopy(tool.EXPECTED)
        seen["video-replaced"]["candidate"] = (True, "earlier")
        row = tool.report(self.told, observed(self.told, self.folder, seen))["cases"]["video-replaced"]
        self.assertFalse(row["candidate"]["as_expected"])
        self.assertTrue(row["baseline"]["as_expected"])

    def test_a_version_that_had_another_video_stops_the_replay(self):
        results = observed(self.told, self.folder)
        tool.check_inputs(self.folder, self.told, results)
        results["candidate"]["last"]["unchanged"]["input"] = results["candidate"]["last"]["record-reset"]["input"]
        with self.assertRaisesRegex(tool.Failed, "packaged video"):
            tool.check_inputs(self.folder, self.told, results)

    def test_every_case_has_its_own_video_and_words(self):
        videos = [plan[key] for plan in self.told.values() for key in ("first", "replace_with") if key in plan]
        self.assertEqual(len({package_inputs.digest(self.folder / "given" / v) for v in videos}), 7)
        self.assertEqual(len({str(plan["words"]) for plan in self.told.values()}), 5)

    def test_the_words_told_to_a_version_are_the_ones_in_its_video(self):
        plan = self.told["replaced-and-transcribed"]
        for video, words in ((plan["first"], plan["words"]), (plan["replace_with"], plan["new_words"])):
            heard = generate.heard_words(self.folder / "given" / video, 0)
            self.assertEqual([(round(a, 2), round(b, 2)) for a, b, _ in heard], [(w[0], w[1]) for w in words])

    def test_a_container_gets_nothing_of_the_references(self):
        given = self.folder / "given"
        planted = [term.encode() for term in generate.load()["planted_in_reference_only"]]
        files = [path for path in given.rglob("*") if path.is_file()]
        self.assertEqual(len(files), 15, "a video and a manifest for each of the 7 videos, and the list of cases")
        for path in files:
            for term in planted:
                self.assertNotIn(term, path.read_bytes())

    def test_a_container_has_no_network_and_cannot_change_what_it_is_given(self):
        out = self.folder / "out"
        with mock.patch.object(tool.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 1, b"", b"stopped")
            with self.assertRaisesRegex(tool.Failed, "stopped"):
                tool.replay("image", self.folder / "given", out)
        command = run.call_args.args[0]
        self.assertEqual(command[command.index("--network") + 1], "none")
        self.assertIn("--read-only", command)
        mounts = [command[n + 1] for n, x in enumerate(command) if x == "-v"]
        self.assertEqual([m for m in mounts if not m.endswith(":ro")], [f"{out}:/out"])

    def test_an_image_of_another_commit_is_refused(self):
        for commit, status in ((tool.PINNED["candidate"][1], 0), ("unknown", 0), ("", 1)):
            with self.subTest(commit), mock.patch.object(tool.subprocess, "run") as run:
                run.return_value = subprocess.CompletedProcess([], status, commit + "\n", "")
                with self.assertRaisesRegex(tool.Failed, "not built from"):
                    tool.check_image("image", "baseline")


if __name__ == "__main__":
    unittest.main()
