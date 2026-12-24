"""C14: publish one verified sidecar with crash recovery. Synthetic files only."""

import errno
import os
import pathlib
import tempfile
import unittest
from unittest import mock

from captionarr import jobs, publish
from captionarr.observe import Audio, Observation, Stream
from captionarr.store import Store, StoreError

T0 = 2_000.0


class Publish(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = pathlib.Path(folder.name) / "library"
        self.root.mkdir()
        self.store = Store(pathlib.Path(folder.name) / "state")
        self.addCleanup(self.store.close)
        seen = self.store.record(
            pathlib.Path("/synthetic/ep-1.mkv"),
            Observation(
                Stream("picture-1", 0.0, 10.0, (10000,)),
                (Audio("audio-1", 0.0, 10.0, (10000,), position=0, language="eng", channels=2),),
            ),
        )
        self.item = seen.item
        self.recording = self.store.recordings(seen.source)[0]
        self.dest = self.root / "ep-1.eng.ass"

    def job(self, action="render", revision="rev-1"):
        return jobs.enqueue(
            self.store,
            item=self.item,
            recording=self.recording,
            action=action,
            desired_revision=revision,
            now=T0,
        )

    def claim(self):
        claimed = jobs.claim(self.store, worker="w-1", now=T0, lease=60.0)
        assert claimed is not None
        return claimed

    def reserve(self, destination, action="render", revision="rev-1"):
        job = self.job(action=action, revision=revision)
        claimed = self.claim()
        self.assertEqual(claimed["id"], job["id"])
        jobs.request_publication(
            self.store, job_id=job["id"], worker="w-1", attempt=claimed["attempt"],
            destination=str(destination), now=T0,
        )
        return job["id"]

    def delivery(self):
        rows = publish.delivery(self.store, destination=str(self.dest))
        assert rows
        return rows[0]

    def leftovers(self):
        return sorted(name for name in os.listdir(self.root) if name.endswith(".tmp"))

    def test_publish_stages_beside_the_destination_and_verifies_the_bytes(self):
        data = b"[Script Info]\nTitle: synthetic\n"
        job_id = self.reserve(self.dest)
        result = publish.publish(self.store, job=job_id, destination=str(self.dest), data=data,
                                 now=T0)
        self.assertEqual(result["state"], "verified")
        self.assertIsNone(result["prior_digest"])
        self.assertEqual(result["installed_digest"], publish.digest_bytes(data))
        self.assertEqual(self.dest.read_bytes(), data)
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(sorted(os.listdir(self.root)), ["ep-1.eng.ass"])
        stored = self.delivery()
        self.assertEqual((stored["state"], stored["installed_digest"]),
                         ("verified", publish.digest_bytes(data)))

    def test_existing_output_is_replaced_not_edited_and_a_hardlink_partner_keeps_old_bytes(self):
        old = b"old sidecar bytes\n"
        self.dest.write_bytes(old)
        partner = self.root / "partner.ass"
        os.link(self.dest, partner)
        video = self.root / "ep-1.mkv"
        video.write_bytes(b"original video bytes")
        new = b"new sidecar bytes\n"
        job_id = self.reserve(self.dest)
        result = publish.publish(self.store, job=job_id, destination=str(self.dest), data=new,
                                 now=T0)
        self.assertEqual(result["state"], "verified")
        self.assertEqual(self.dest.read_bytes(), new)
        self.assertEqual(partner.read_bytes(), old)
        self.assertEqual(video.read_bytes(), b"original video bytes")
        self.assertNotEqual(os.stat(self.dest).st_ino, os.stat(partner).st_ino)
        self.assertEqual(result["prior_digest"], publish.digest_bytes(old))

    def test_interrupted_before_the_swap_keeps_old_bytes_and_recovery_finishes(self):
        old = b"old\n"
        self.dest.write_bytes(old)
        job_id = self.reserve(self.dest)
        with mock.patch("captionarr.publish._replace", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                publish.publish(self.store, job=job_id, destination=str(self.dest),
                                data=b"new\n", now=T0)
        self.assertEqual(self.dest.read_bytes(), old)
        self.assertEqual(self.delivery()["state"], "staged")
        self.assertTrue(self.delivery()["marker"])
        self.assertEqual(len(self.leftovers()), 1)
        actions = publish.recover(self.store, now=T0 + 1)
        self.assertEqual(actions, [{"delivery": self.delivery()["id"], "action": "completed"}])
        self.assertEqual(self.dest.read_bytes(), b"new\n")
        self.assertEqual(self.delivery()["state"], "verified")
        self.assertEqual(self.leftovers(), [])

    def test_interrupted_after_the_swap_is_verified_on_recovery(self):
        old = b"old\n"
        self.dest.write_bytes(old)
        job_id = self.reserve(self.dest)

        def replace_then_die(source, target):
            os.replace(source, target)
            raise KeyboardInterrupt

        with mock.patch("captionarr.publish._replace", side_effect=replace_then_die):
            with self.assertRaises(KeyboardInterrupt):
                publish.publish(self.store, job=job_id, destination=str(self.dest),
                                data=b"new\n", now=T0)
        self.assertEqual(self.dest.read_bytes(), b"new\n")
        self.assertEqual(self.delivery()["state"], "staged")
        actions = publish.recover(self.store, now=T0 + 1)
        self.assertEqual(actions, [{"delivery": self.delivery()["id"], "action": "verified"}])
        self.assertEqual(self.delivery()["state"], "verified")
        self.assertEqual(self.delivery()["installed_digest"], publish.digest_bytes(b"new\n"))
        self.assertEqual(self.leftovers(), [])

    def test_a_full_destination_preserves_existing_output_and_original_bytes(self):
        old = b"old\n"
        self.dest.write_bytes(old)
        partner = self.root / "partner.ass"
        os.link(self.dest, partner)
        video = self.root / "ep-1.mkv"
        video.write_bytes(b"original video bytes")
        job_id = self.reserve(self.dest)
        error = OSError(errno.ENOSPC, "No space left on device")
        with mock.patch("captionarr.publish._write_temp", side_effect=error):
            with self.assertRaises(OSError):
                publish.publish(self.store, job=job_id, destination=str(self.dest),
                                data=b"new\n", now=T0)
        self.assertEqual(self.dest.read_bytes(), old)
        self.assertEqual(partner.read_bytes(), old)
        self.assertEqual(video.read_bytes(), b"original video bytes")
        self.assertEqual(self.delivery()["state"], "failed")
        self.assertIsNone(self.delivery()["marker"])
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(publish.recover(self.store, now=T0 + 1), [])

    def test_destination_changed_after_the_intent_is_abandoned_and_kept(self):
        old = b"old\n"
        self.dest.write_bytes(old)
        job_id = self.reserve(self.dest)
        real = publish._write_temp

        def stage_then_edit(path, data):
            real(path, data)
            self.dest.write_bytes(b"edited by someone else\n")

        with mock.patch("captionarr.publish._write_temp", side_effect=stage_then_edit):
            with self.assertRaises(publish.Refused):
                publish.publish(self.store, job=job_id, destination=str(self.dest),
                                data=b"new\n", now=T0)
        self.assertEqual(self.dest.read_bytes(), b"edited by someone else\n")
        self.assertEqual(self.delivery()["state"], "abandoned")
        self.assertEqual(self.leftovers(), [])

    def test_a_newer_generation_blocks_an_older_publish(self):
        old_job = self.job(action="decode")
        old_claim = self.claim()
        new_job = self.job(action="render")
        new_claim = self.claim()
        self.assertLess(old_job["id"], new_job["id"])
        self.assertEqual(jobs.request_publication(
            self.store, job_id=old_job["id"], worker="w-1", attempt=old_claim["attempt"],
            destination=str(self.dest), now=T0), 1)
        self.assertEqual(jobs.request_publication(
            self.store, job_id=new_job["id"], worker="w-1", attempt=new_claim["attempt"],
            destination=str(self.dest), now=T0), 2)
        publish.publish(self.store, job=new_job["id"], destination=str(self.dest),
                        data=b"newer\n", now=T0)
        with self.assertRaises(publish.Refused):
            publish.publish(self.store, job=old_job["id"], destination=str(self.dest),
                            data=b"older\n", now=T0)
        self.assertEqual(self.dest.read_bytes(), b"newer\n")
        self.assertEqual(len(publish.delivery(self.store)), 1)

    def test_a_verified_delivery_is_idempotent_and_cannot_be_replaced_by_other_bytes(self):
        job_id = self.reserve(self.dest)
        first = publish.publish(self.store, job=job_id, destination=str(self.dest),
                                data=b"same\n", now=T0)
        again = publish.publish(self.store, job=job_id, destination=str(self.dest),
                                data=b"same\n", now=T0 + 1)
        self.assertEqual((first["id"], first["state"]), (again["id"], "verified"))
        self.assertEqual(self.dest.read_bytes(), b"same\n")
        with self.assertRaises(publish.Refused):
            publish.publish(self.store, job=job_id, destination=str(self.dest),
                            data=b"different\n", now=T0 + 2)
        self.assertEqual(self.dest.read_bytes(), b"same\n")

    def test_publish_without_a_reservation_is_refused(self):
        self.job()
        self.claim()
        with self.assertRaises(StoreError):
            publish.publish(self.store, job=1, destination=str(self.dest), data=b"x\n", now=T0)
        self.assertFalse(self.dest.exists())
        self.assertEqual(publish.delivery(self.store), [])

    def test_recovery_leaves_a_mystery_destination_unresolved(self):
        old = b"old\n"
        self.dest.write_bytes(old)
        job_id = self.reserve(self.dest)
        with mock.patch("captionarr.publish._replace", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                publish.publish(self.store, job=job_id, destination=str(self.dest),
                                data=b"new\n", now=T0)
        self.dest.write_bytes(b"mystery\n")
        actions = publish.recover(self.store, now=T0 + 1)
        self.assertEqual(actions, [{"delivery": self.delivery()["id"], "action": "unresolved"}])
        self.assertEqual(self.delivery()["state"], "unresolved")
        self.assertEqual(self.dest.read_bytes(), b"mystery\n")

    def test_recovery_abandons_a_pending_delivery_with_no_staged_copy(self):
        old = b"old\n"
        self.dest.write_bytes(old)
        job_id = self.reserve(self.dest)
        with mock.patch("captionarr.publish._write_temp", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                publish.publish(self.store, job=job_id, destination=str(self.dest),
                                data=b"new\n", now=T0)
        self.assertEqual(self.delivery()["state"], "pending")
        actions = publish.recover(self.store, now=T0 + 1)
        self.assertEqual(actions, [{"delivery": self.delivery()["id"], "action": "abandoned"}])
        self.assertEqual(self.dest.read_bytes(), old)
        self.assertEqual(self.delivery()["state"], "abandoned")
        self.assertEqual(self.leftovers(), [])


if __name__ == "__main__":
    unittest.main()
