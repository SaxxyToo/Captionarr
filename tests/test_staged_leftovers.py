"""A process killed while staging leaves no file of ours behind. Synthetic files only."""

import os
import pathlib
import unittest
from unittest import mock

from captionarr import exports, planner, publish
from tests import test_publish as fixtures

OLD, NEW = b"old text", b"new text, longer than the old one"


class StagedLeftovers(unittest.TestCase):
    def setUp(self):
        self.t = fixtures.Publish()
        self.t.setUp()
        self.addCleanup(self.t.doCleanups)
        self.store, self.dest = self.t.store, self.t.dest
        self.count = 0
        job, attempt = self.reserve()
        self.t.put(job, attempt, OLD)

    def reserve(self):
        self.count += 1
        stages = planner.Stages("asr", "words", "edits", f"layout-{self.count}")
        return self.t.reserve(revision=exports.revision(self.store, "/synthetic/ep-1.mkv", 0, stages))

    def killed(self, leave):
        """Publish NEW, but stop while staging; ``leave`` makes what stays at the staged name."""
        job, attempt = self.reserve()

        def stop(path, data):
            leave(pathlib.Path(path))
            raise KeyboardInterrupt

        with mock.patch.object(publish, "_write_temp", stop), self.assertRaises(KeyboardInterrupt):
            self.t.put(job, attempt, NEW)
        return job, attempt, pathlib.Path(self.t.delivery()["marker"])

    def recover(self):
        return publish.recover(self.store, now=fixtures.T0 + 1)[0]["action"]

    def test_recovery_removes_our_half_written_copy(self):
        for size in (0, 1, len(NEW) - 1):
            with self.subTest(size=size):
                self.killed(lambda path: path.write_bytes(NEW[:size]))
                self.assertEqual(self.recover(), "abandoned")
                self.assertEqual(self.t.leftovers(), [])
                self.assertEqual(self.dest.read_bytes(), OLD)
        job, attempt = self.reserve()
        self.assertEqual(self.t.put(job, attempt, NEW)["state"], "verified")
        self.assertEqual(self.t.leftovers(), [])

    def test_another_file_at_that_name_stays_and_is_reported(self):
        for other in (b"mine", NEW[:4] + b"?", NEW + b" and more"):
            with self.subTest(other=other):
                _, _, marker = self.killed(lambda path: path.write_bytes(other))
                self.assertEqual(self.recover(), "unresolved")
                self.assertEqual(marker.read_bytes(), other)
                self.assertEqual(self.t.delivery()["marker"], str(marker))

    def test_a_link_to_a_file_that_begins_like_ours_stays(self):
        # A short relative link, so its own size does not already rule it out.
        target = self.t.root / "someone.txt"
        target.write_bytes(NEW[:3])
        _, _, marker = self.killed(lambda path: os.symlink(target.name, path))
        self.assertEqual(self.recover(), "unresolved")
        self.assertTrue(marker.is_symlink())
        self.assertEqual(target.read_bytes(), NEW[:3])

    def test_without_an_intact_saved_text_the_file_stays(self):
        for change in ("UPDATE export_copy SET data = ? WHERE digest = ?",
                       "DELETE FROM export_copy WHERE ? IS NOT NULL AND digest = ?"):
            with self.subTest(change=change):
                _, _, marker = self.killed(lambda path: path.write_bytes(NEW[:3]))
                self.store.db.execute(change, (NEW[:5], publish.digest_bytes(NEW)))
                self.assertEqual(self.recover(), "unresolved")
                self.assertEqual(marker.read_bytes(), NEW[:3])

    def test_it_is_removed_when_the_destination_changed_meanwhile(self):
        for now, action in ((b"edited by a person", "unresolved"), (NEW, "verified")):
            with self.subTest(action=action):
                self.dest.write_bytes(OLD)
                self.killed(lambda path: path.write_bytes(NEW[:3]))
                self.dest.write_bytes(now)
                self.assertEqual(self.recover(), action)
                self.assertEqual(self.dest.read_bytes(), now)
                self.assertEqual(self.t.leftovers(), [])

    def test_a_retry_of_the_same_attempt_finishes_over_its_own_leftover(self):
        for size in (3, len(NEW)):
            with self.subTest(size=size):
                job, attempt, _ = self.killed(lambda path: path.write_bytes(NEW[:size]))
                self.assertEqual(self.t.put(job, attempt, NEW)["state"], "verified")
                self.assertEqual(self.dest.read_bytes(), NEW)
                self.assertEqual(self.t.leftovers(), [])

    def test_a_retry_leaves_another_file_at_that_name(self):
        job, attempt, marker = self.killed(lambda path: path.write_bytes(b"mine"))
        with self.assertRaises(FileExistsError):
            self.t.put(job, attempt, NEW)
        self.assertEqual(marker.read_bytes(), b"mine")
        self.assertEqual(self.dest.read_bytes(), OLD)


if __name__ == "__main__":
    unittest.main()
