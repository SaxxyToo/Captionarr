"""#75: staging beside the destination, hardlinks, EXDEV and recovery of the last verified bytes."""

import errno
import os
import pathlib
import tempfile
import unittest
from unittest import mock

from captionarr import exports, jobs, planner, publish
from captionarr.observe import Audio, Observation, Stream
from captionarr.store import Store

T0 = 1_000.0
STAGES = planner.Stages("asr", "words", "edits", "layout")


class Atomicity(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = pathlib.Path(folder.name)
        self.library = self.root / "library"
        self.library.mkdir()
        self.store = Store(self.root / "state")
        self.addCleanup(self.store.close)
        self.video = self.library / "ep.mkv"
        self.video.write_bytes(b"synthetic video bytes")
        seen = self.store.record(
            str(self.video),
            Observation(
                Stream("picture-1", 0.0, 10.0, (10000,)),
                (Audio("audio-1", 0.0, 10.0, (10000,), position=0, language="eng", channels=2),),
            ),
        )
        self.item = seen.item
        self.recording = self.store.recordings(seen.source)[0]
        self.key = exports.revision(self.store, str(self.video), 0, STAGES)
        self.dest = self.library / "ep.eng.ass"

    def reserve(self):
        job = jobs.enqueue(self.store, item=self.item, recording=self.recording, action="render",
                           desired_revision=self.key, now=T0)
        claimed = jobs.claim(self.store, worker="w-1", now=T0, lease=300.0)
        self.assertEqual(claimed["id"], job["id"])
        jobs.request_publication(self.store, job_id=job["id"], worker="w-1",
                                 attempt=claimed["attempt"], destination=str(self.dest), now=T0)
        return job["id"], claimed["attempt"]

    def put(self, job, attempt, data, now=T0):
        return publish.publish(self.store, job=job, worker="w-1", attempt=attempt,
                               destination=str(self.dest), data=data, now=now)

    def seed(self, data=b"prior bytes\n"):
        job, attempt = self.reserve()
        result = self.put(job, attempt, data)
        self.assertEqual(result["state"], "verified")
        jobs.complete(self.store, job_id=job, worker="w-1", attempt=attempt, now=T0 + 0.5)
        return data

    def latest_delivery(self):
        rows = publish.delivery(self.store, destination=str(self.dest))
        assert rows
        return rows[-1]

    def leftovers(self):
        return sorted(p.name for p in self.library.iterdir() if p.name.endswith(".tmp"))

    def test_a_hardlink_partner_keeps_old_bytes_and_the_old_inode(self):
        prior = self.seed(b"prior bytes\n")
        partner = self.library / "partner.ass"
        os.link(self.dest, partner)
        old_inode = os.stat(partner).st_ino
        new = b"new bytes\n"
        job, attempt = self.reserve()
        result = self.put(job, attempt, new)
        self.assertEqual(result["state"], "verified")
        self.assertEqual(self.dest.read_bytes(), new)
        self.assertEqual(partner.read_bytes(), prior)
        self.assertEqual(os.stat(partner).st_ino, old_inode)
        self.assertNotEqual(os.stat(self.dest).st_ino, old_inode)
        self.assertEqual(os.stat(partner).st_nlink, 1)
        self.assertEqual(self.leftovers(), [])

    def test_staging_is_in_the_destination_folder_with_a_unique_name(self):
        self.seed(b"prior bytes\n")
        job, attempt = self.reserve()
        with mock.patch("captionarr.publish._replace", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.put(job, attempt, b"staged bytes\n")
        row = self.latest_delivery()
        marker = pathlib.Path(row["marker"])
        self.assertEqual(row["state"], "staged")
        self.assertEqual(marker.parent, self.dest.parent)
        self.assertEqual(os.stat(marker).st_dev, os.stat(self.dest.parent).st_dev)
        self.assertTrue(marker.name.startswith(".captionarr-") and marker.name.endswith(".tmp"))
        self.assertEqual(marker.read_bytes(), b"staged bytes\n")
        self.assertEqual(self.dest.read_bytes(), b"prior bytes\n")
        self.assertEqual(publish.recover(self.store, now=T0 + 1),
                         [{"delivery": row["id"], "action": "completed"}])
        self.assertEqual(self.dest.read_bytes(), b"staged bytes\n")

    def test_an_unexpected_exdev_replace_fails_closed_and_last_verified_can_be_restored(self):
        prior = self.seed(b"prior bytes\n")
        job, attempt = self.reserve()
        error = OSError(errno.EXDEV, "Invalid cross-device link")
        with mock.patch("captionarr.publish._replace", side_effect=error):
            with self.assertRaises(OSError):
                self.put(job, attempt, b"new bytes\n")
        self.assertEqual(self.dest.read_bytes(), prior)
        self.assertEqual(self.latest_delivery()["state"], "failed")
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(publish.recover(self.store, now=T0 + 1), [])
        current = exports.inspect(self.store, str(self.dest), self.key)
        self.assertEqual((current.work, current.reason), ("skip", "current"))

        jobs.fail(self.store, job_id=job, worker="w-1", attempt=attempt, reason="exdev",
                  now=T0 + 1)
        self.dest.unlink()
        missing = exports.inspect(self.store, str(self.dest), self.key)
        self.assertEqual((missing.work, missing.reason), ("restore", "missing"))
        restore_job, restore_attempt = self.reserve()
        exports.restore(self.store, job=restore_job, worker="w-1", attempt=restore_attempt,
                        destination=str(self.dest), now=T0 + 200.0)
        self.assertEqual(self.dest.read_bytes(), prior)

    def test_a_partial_marker_that_is_not_ours_is_preserved_and_blocks_inspection(self):
        prior = self.seed(b"prior bytes\n")
        job, attempt = self.reserve()
        with mock.patch("captionarr.publish._replace", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.put(job, attempt, b"new bytes\n")
        row = self.latest_delivery()
        marker = pathlib.Path(row["marker"])
        marker.write_bytes(b"someone else's file\n")
        actions = publish.recover(self.store, now=T0 + 1)
        self.assertEqual(actions, [{"delivery": row["id"], "action": "unresolved"}])
        self.assertEqual(self.dest.read_bytes(), prior)
        self.assertEqual(marker.read_bytes(), b"someone else's file\n")
        self.assertEqual(self.latest_delivery()["state"], "unresolved")
        held = exports.inspect(self.store, str(self.dest), self.key)
        self.assertEqual((held.work, held.reason), ("hold", "pending_or_unresolved"))
        self.assertEqual(self.dest.read_bytes(), prior)

    def test_a_half_written_marker_that_is_ours_is_cleaned_and_prior_stays_verified(self):
        prior = self.seed(b"prior bytes\n")
        job, attempt = self.reserve()
        with mock.patch("captionarr.publish._replace", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.put(job, attempt, b"new bytes\n")
        row = self.latest_delivery()
        pathlib.Path(row["marker"]).write_bytes(b"new bytes\n"[:4])
        actions = publish.recover(self.store, now=T0 + 1)
        self.assertEqual(actions, [{"delivery": row["id"], "action": "abandoned"}])
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(self.dest.read_bytes(), prior)
        current = exports.inspect(self.store, str(self.dest), self.key)
        self.assertEqual((current.work, current.reason), ("skip", "current"))


if __name__ == "__main__":
    unittest.main()
