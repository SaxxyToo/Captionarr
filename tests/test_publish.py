"""C14: publish one verified sidecar with crash recovery. Synthetic files only."""

import errno
import os
import pathlib
import shutil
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
        self.folder = pathlib.Path(folder.name)
        self.root = self.folder / "library"
        self.root.mkdir()
        self.store = Store(self.folder / "state")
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
        self.counter = 0

    def job(self, action="render", revision="rev-1"):
        return jobs.enqueue(
            self.store,
            item=self.item,
            recording=self.recording,
            action=action,
            desired_revision=revision,
            now=T0,
        )

    def claim(self, worker="w-1", now=T0, lease=60.0):
        claimed = jobs.claim(self.store, worker=worker, now=now, lease=lease)
        assert claimed is not None
        return claimed

    def reserve(self, destination=None, action="render", revision="rev-1", worker="w-1", now=T0):
        destination = str(destination or self.dest)
        job = self.job(action=action, revision=revision)
        claimed = self.claim(worker=worker, now=now)
        self.assertEqual(claimed["id"], job["id"])
        jobs.request_publication(
            self.store, job_id=job["id"], worker=worker, attempt=claimed["attempt"],
            destination=destination, now=now,
        )
        return job["id"], claimed["attempt"]

    def put(self, job, attempt, data, destination=None, now=T0, worker="w-1"):
        return publish.publish(
            self.store, job=job, worker=worker, attempt=attempt,
            destination=str(destination or self.dest), data=data, now=now,
        )

    def seed(self, data, destination=None):
        """Deliver a sidecar through the normal path so later generations may replace it."""
        self.counter += 1
        job, attempt = self.reserve(destination, revision=f"seed-{self.counter}")
        result = self.put(job, attempt, data, destination=destination)
        self.assertEqual(result["state"], "verified")
        return job

    def delivery(self, destination=None):
        rows = publish.delivery(self.store, destination=str(destination or self.dest))
        assert rows
        return rows[-1]

    def leftovers(self, folder=None):
        folder = folder or self.root
        return sorted(name for name in os.listdir(folder) if name.endswith(".tmp"))

    def test_publish_stages_beside_the_destination_and_verifies_the_bytes(self):
        data = b"[Script Info]\nTitle: synthetic\n"
        job, attempt = self.reserve()
        result = self.put(job, attempt, data)
        self.assertEqual(result["state"], "verified")
        self.assertIsNone(result["prior_digest"])
        self.assertEqual(result["installed_digest"], publish.digest_bytes(data))
        self.assertEqual(self.dest.read_bytes(), data)
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(sorted(os.listdir(self.root)), ["ep-1.eng.ass"])
        stored = self.delivery()
        self.assertEqual(
            (stored["state"], stored["installed_digest"]),
            ("verified", publish.digest_bytes(data)),
        )

    def test_our_previous_output_is_replaced_not_edited_and_a_hardlink_partner_keeps_old_bytes(self):
        old = b"old sidecar bytes\n"
        self.seed(old)
        partner = self.root / "partner.ass"
        os.link(self.dest, partner)
        video = self.root / "ep-1.mkv"
        video.write_bytes(b"original video bytes")
        new = b"new sidecar bytes\n"
        job, attempt = self.reserve(revision="rev-next")
        result = self.put(job, attempt, new)
        self.assertEqual(result["state"], "verified")
        self.assertEqual(self.dest.read_bytes(), new)
        self.assertEqual(partner.read_bytes(), old)
        self.assertEqual(video.read_bytes(), b"original video bytes")
        self.assertNotEqual(os.stat(self.dest).st_ino, os.stat(partner).st_ino)
        self.assertEqual(result["prior_digest"], publish.digest_bytes(old))

    def test_it_does_not_overwrite_a_file_captionarr_did_not_make(self):
        self.dest.write_bytes(b"made by a person\n")
        job, attempt = self.reserve()
        with self.assertRaises(publish.Refused):
            self.put(job, attempt, b"ours\n")
        self.assertEqual(self.dest.read_bytes(), b"made by a person\n")
        self.assertEqual(publish.delivery(self.store), [])

    def test_it_does_not_overwrite_our_output_after_a_hand_edit(self):
        self.seed(b"ours\n")
        self.dest.write_bytes(b"hand edited\n")
        job, attempt = self.reserve(revision="rev-next")
        with self.assertRaises(publish.Refused):
            self.put(job, attempt, b"new\n")
        self.assertEqual(self.dest.read_bytes(), b"hand edited\n")

    def test_a_non_subtitle_destination_is_refused(self):
        video = self.root / "ep-1.mkv"
        video.write_bytes(b"original video bytes")
        job, attempt = self.reserve(video)
        with self.assertRaises(publish.Refused):
            self.put(job, attempt, b"subtitle bytes\n", destination=video)
        self.assertEqual(video.read_bytes(), b"original video bytes")
        self.assertEqual(publish.delivery(self.store), [])

    def test_a_symlink_destination_is_refused(self):
        target = self.root / "real.ass"
        target.write_bytes(b"target\n")
        link = self.root / "link.ass"
        os.symlink(target, link)
        job, attempt = self.reserve(link, revision="rev-link")
        with self.assertRaises(publish.Refused):
            self.put(job, attempt, b"new\n", destination=link)
        self.assertTrue(os.path.islink(link))
        self.assertEqual(target.read_bytes(), b"target\n")

    def test_a_cancelled_job_cannot_publish(self):
        job, attempt = self.reserve()
        jobs.cancel(self.store, job_id=job, now=T0 + 1)
        with self.assertRaises(jobs.StaleClaim):
            self.put(job, attempt, b"new\n", now=T0 + 2)
        self.assertFalse(self.dest.exists())
        self.assertEqual(publish.delivery(self.store), [])

    def test_a_late_attempt_after_a_takeover_cannot_publish(self):
        job, first = self.reserve()
        self.assertEqual(jobs.recover(self.store, now=T0 + 61), [job])
        second = self.claim(worker="w-2", now=T0 + 61.1)
        self.assertEqual(second["attempt"], 2)
        self.assertEqual(jobs.request_publication(
            self.store, job_id=job, worker="w-2", attempt=second["attempt"],
            destination=str(self.dest), now=T0 + 61.15), 2)
        with self.assertRaises(jobs.StaleClaim):
            self.put(job, first, b"old worker\n", now=T0 + 61.2)
        result = self.put(job, second["attempt"], b"new worker\n", now=T0 + 61.3, worker="w-2")
        self.assertEqual(result["state"], "verified")
        self.assertEqual(self.dest.read_bytes(), b"new worker\n")

    def test_interrupted_before_the_swap_keeps_old_bytes_and_recovery_finishes(self):
        old = b"old\n"
        self.seed(old)
        job, attempt = self.reserve(revision="rev-next")
        with mock.patch("captionarr.publish._replace", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.put(job, attempt, b"new\n")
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
        self.seed(old)
        job, attempt = self.reserve(revision="rev-next")

        def replace_then_die(source, target):
            os.replace(source, target)
            raise KeyboardInterrupt

        with mock.patch("captionarr.publish._replace", side_effect=replace_then_die):
            with self.assertRaises(KeyboardInterrupt):
                self.put(job, attempt, b"new\n")
        self.assertEqual(self.dest.read_bytes(), b"new\n")
        self.assertEqual(self.delivery()["state"], "staged")
        actions = publish.recover(self.store, now=T0 + 1)
        self.assertEqual(actions, [{"delivery": self.delivery()["id"], "action": "verified"}])
        self.assertEqual(self.delivery()["state"], "verified")
        self.assertEqual(self.delivery()["installed_digest"], publish.digest_bytes(b"new\n"))
        self.assertEqual(self.leftovers(), [])

    def test_a_full_destination_preserves_existing_output_and_original_bytes(self):
        old = b"old\n"
        self.seed(old)
        partner = self.root / "partner.ass"
        os.link(self.dest, partner)
        video = self.root / "ep-1.mkv"
        video.write_bytes(b"original video bytes")
        job, attempt = self.reserve(revision="rev-next")
        error = OSError(errno.ENOSPC, "No space left on device")
        with mock.patch("captionarr.publish._write_temp", side_effect=error):
            with self.assertRaises(OSError):
                self.put(job, attempt, b"new\n")
        self.assertEqual(self.dest.read_bytes(), old)
        self.assertEqual(partner.read_bytes(), old)
        self.assertEqual(video.read_bytes(), b"original video bytes")
        self.assertEqual(self.delivery()["state"], "failed")
        self.assertIsNone(self.delivery()["marker"])
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(publish.recover(self.store, now=T0 + 1), [])

    def test_destination_changed_after_the_intent_is_abandoned_and_kept(self):
        old = b"old\n"
        self.seed(old)
        job, attempt = self.reserve(revision="rev-next")
        real = publish._write_temp

        def stage_then_edit(path, data):
            real(path, data)
            self.dest.write_bytes(b"edited by someone else\n")

        with mock.patch("captionarr.publish._write_temp", side_effect=stage_then_edit):
            with self.assertRaises(publish.Refused):
                self.put(job, attempt, b"new\n")
        self.assertEqual(self.dest.read_bytes(), b"edited by someone else\n")
        self.assertEqual(self.delivery()["state"], "abandoned")
        self.assertEqual(self.leftovers(), [])

    def test_old_job_reservation_is_refused_when_a_newer_job_reserved_the_destination(self):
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
        self.put(new_job["id"], new_claim["attempt"], b"newer\n")
        with self.assertRaises(jobs.StaleClaim):
            self.put(old_job["id"], old_claim["attempt"], b"older\n")
        self.assertEqual(self.dest.read_bytes(), b"newer\n")
        self.assertEqual(len(publish.delivery(self.store)), 1)

    def test_a_verified_delivery_is_idempotent_and_cannot_be_replaced_by_other_bytes(self):
        job, attempt = self.reserve()
        first = self.put(job, attempt, b"same\n")
        again = self.put(job, attempt, b"same\n", now=T0 + 1)
        self.assertEqual((first["id"], first["state"]), (again["id"], "verified"))
        self.assertEqual(self.dest.read_bytes(), b"same\n")
        with self.assertRaises(publish.Refused):
            self.put(job, attempt, b"different\n", now=T0 + 2)
        self.assertEqual(self.dest.read_bytes(), b"same\n")

    def test_repeat_after_verification_reports_a_missing_or_changed_file(self):
        job, attempt = self.reserve()
        self.put(job, attempt, b"same\n")
        self.dest.unlink()
        with self.assertRaises(StoreError):
            self.put(job, attempt, b"same\n", now=T0 + 1)
        self.dest.write_bytes(b"someone else\n")
        with self.assertRaises(publish.Refused):
            self.put(job, attempt, b"same\n", now=T0 + 2)
        self.assertEqual(self.dest.read_bytes(), b"someone else\n")

    def test_publish_without_a_reservation_is_refused(self):
        self.job()
        self.claim()
        with self.assertRaises(StoreError):
            self.put(1, 1, b"x\n")
        self.assertFalse(self.dest.exists())
        self.assertEqual(publish.delivery(self.store), [])

    def test_recovery_leaves_a_mystery_destination_unresolved(self):
        self.seed(b"old\n")
        job, attempt = self.reserve(revision="rev-next")
        with mock.patch("captionarr.publish._replace", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.put(job, attempt, b"new\n")
        self.dest.write_bytes(b"mystery\n")
        actions = publish.recover(self.store, now=T0 + 1)
        self.assertEqual(actions, [{"delivery": self.delivery()["id"], "action": "unresolved"}])
        self.assertEqual(self.delivery()["state"], "unresolved")
        self.assertEqual(self.dest.read_bytes(), b"mystery\n")

    def test_recovery_abandons_a_pending_delivery_with_no_staged_copy(self):
        self.seed(b"old\n")
        job, attempt = self.reserve(revision="rev-next")
        with mock.patch("captionarr.publish._write_temp", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.put(job, attempt, b"new\n")
        self.assertEqual(self.delivery()["state"], "pending")
        actions = publish.recover(self.store, now=T0 + 1)
        self.assertEqual(actions, [{"delivery": self.delivery()["id"], "action": "abandoned"}])
        self.assertEqual(self.dest.read_bytes(), b"old\n")
        self.assertEqual(self.delivery()["state"], "abandoned")
        self.assertEqual(self.leftovers(), [])

    def test_recovery_does_not_install_for_a_superseded_delivery(self):
        job, attempt = self.reserve()
        with mock.patch("captionarr.publish._replace", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.put(job, attempt, b"old job\n")
        newer_job = self.job(action="render", revision="rev-next")
        newer_claim = self.claim()
        jobs.request_publication(
            self.store, job_id=newer_job["id"], worker="w-1", attempt=newer_claim["attempt"],
            destination=str(self.dest), now=T0,
        )
        actions = publish.recover(self.store, now=T0 + 1)
        self.assertEqual(actions, [{"delivery": self.delivery()["id"], "action": "abandoned"}])
        self.assertFalse(self.dest.exists())
        self.assertEqual(self.delivery()["state"], "abandoned")
        self.assertEqual(self.leftovers(), [])

    def test_recovery_does_not_install_for_a_cancelled_job(self):
        job, attempt = self.reserve()
        with mock.patch("captionarr.publish._replace", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.put(job, attempt, b"new\n")
        jobs.cancel(self.store, job_id=job, now=T0 + 1)
        actions = publish.recover(self.store, now=T0 + 2)
        self.assertEqual(actions, [{"delivery": self.delivery()["id"], "action": "abandoned"}])
        self.assertFalse(self.dest.exists())
        self.assertEqual(self.delivery()["state"], "abandoned")

    def test_recovery_waits_when_the_destination_folder_is_not_mounted(self):
        away = self.root / "on-a-share"
        away.mkdir()
        dest = away / "ep-1.eng.ass"
        job, attempt = self.reserve(dest, revision="rev-share")
        with mock.patch("captionarr.publish._replace", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.put(job, attempt, b"new\n", destination=dest)
        parked = self.folder / "parked-share"
        shutil.move(str(away), str(parked))
        actions = publish.recover(self.store, now=T0 + 1)
        self.assertEqual(actions, [{"delivery": self.delivery(dest)["id"], "action": "waiting"}])
        self.assertEqual(self.delivery(dest)["state"], "staged")
        shutil.move(str(parked), str(away))
        actions = publish.recover(self.store, now=T0 + 2)
        self.assertEqual(actions, [{"delivery": self.delivery(dest)["id"], "action": "completed"}])
        self.assertEqual(dest.read_bytes(), b"new\n")

    def test_recovery_handles_one_unreadable_destination_and_finishes_the_next(self):
        first_dest = self.root / "first.ass"
        second_dest = self.root / "second.ass"
        first_job, first_attempt = self.reserve(first_dest, revision="rev-a")
        second_job, second_attempt = self.reserve(second_dest, action="export", revision="rev-b")
        with mock.patch("captionarr.publish._replace", side_effect=KeyboardInterrupt):
            for job, attempt, dest in ((first_job, first_attempt, first_dest),
                                       (second_job, second_attempt, second_dest)):
                with self.assertRaises(KeyboardInterrupt):
                    self.put(job, attempt, b"new\n", destination=dest)
        first_dest.mkdir()
        actions = publish.recover(self.store, now=T0 + 1)
        by_id = {entry["delivery"]: entry["action"] for entry in actions}
        self.assertEqual(by_id[self.delivery(first_dest)["id"]], "waiting")
        self.assertEqual(by_id[self.delivery(second_dest)["id"]], "completed")
        self.assertEqual(second_dest.read_bytes(), b"new\n")

    def test_a_retry_checks_the_staged_copy_before_replacing(self):
        self.seed(b"old\n")
        job, attempt = self.reserve(revision="rev-next")
        with mock.patch("captionarr.publish._replace", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.put(job, attempt, b"new\n")
        marker = pathlib.Path(self.delivery()["marker"])
        marker.write_bytes(b"damaged staged copy")
        with self.assertRaises(StoreError):
            self.put(job, attempt, b"new\n")
        self.assertEqual(self.dest.read_bytes(), b"old\n")
        self.assertEqual(self.delivery()["state"], "unresolved")
        self.assertEqual(marker.read_bytes(), b"damaged staged copy")

    def test_an_existing_file_at_the_staging_name_is_not_clobbered(self):
        job, attempt = self.reserve()
        marker = self.root / ".captionarr-abc123.tmp"
        marker.write_bytes(b"foreign file")
        with mock.patch("captionarr.publish.secrets.token_hex", return_value="abc123"):
            with self.assertRaises(OSError):
                self.put(job, attempt, b"new\n")
        self.assertEqual(marker.read_bytes(), b"foreign file")
        self.assertFalse(self.dest.exists())
        self.assertEqual(self.delivery()["state"], "failed")

    def test_a_symlink_at_the_staging_name_is_not_followed(self):
        job, attempt = self.reserve()
        victim = self.root / "victim.txt"
        victim.write_bytes(b"untouched")
        marker = self.root / ".captionarr-abc123.tmp"
        os.symlink(victim, marker)
        with mock.patch("captionarr.publish.secrets.token_hex", return_value="abc123"):
            with self.assertRaises(OSError):
                self.put(job, attempt, b"new\n")
        self.assertEqual(victim.read_bytes(), b"untouched")
        self.assertTrue(os.path.islink(marker))
        self.assertFalse(self.dest.exists())

    def test_a_broken_symlink_destination_is_refused(self):
        link = self.root / "broken.ass"
        os.symlink(self.root / "missing-target.ass", link)
        job, attempt = self.reserve(link, revision="rev-broken")
        with self.assertRaises(publish.Refused):
            self.put(job, attempt, b"new\n", destination=link)
        self.assertTrue(os.path.islink(link))
        self.assertFalse((self.root / "missing-target.ass").exists())

    def test_mode_bits_of_an_owned_replaced_file_are_kept(self):
        self.seed(b"old\n")
        os.chmod(self.dest, 0o640)
        job, attempt = self.reserve(revision="rev-mode")
        result = self.put(job, attempt, b"new\n")
        self.assertEqual(result["state"], "verified")
        self.assertEqual(os.stat(self.dest).st_mode & 0o777, 0o640)

    def test_non_finite_time_and_surrogate_destination_are_refused(self):
        job, attempt = self.reserve()
        with self.assertRaises(ValueError):
            self.put(job, attempt, b"new\n", now=float("nan"))
        with self.assertRaises(ValueError):
            publish.recover(self.store, now=float("inf"))
        with self.assertRaises(StoreError):
            self.put(job, attempt, b"new\n", destination="\udce9.ass")

    def test_a_long_subtitle_name_still_publishes(self):
        dest = self.root / ("a" * 245 + ".ass")
        job, attempt = self.reserve(dest, revision="rev-long")
        result = self.put(job, attempt, b"new\n", destination=dest)
        self.assertEqual(result["state"], "verified")
        self.assertEqual(dest.read_bytes(), b"new\n")
        self.assertEqual(self.leftovers(), [])

    def test_recovery_does_not_install_an_obsolete_attempt_after_a_takeover(self):
        self.seed(b"prior\n")
        job, attempt = self.reserve(revision="rev-next")
        with mock.patch("captionarr.publish._replace", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.put(job, attempt, b"new\n")
        self.assertEqual(jobs.recover(self.store, now=T0 + 61), [job])
        second = self.claim(worker="w-2", now=T0 + 62)
        self.assertEqual(second["attempt"], 2)
        actions = publish.recover(self.store, now=T0 + 63)
        self.assertEqual(actions, [{"delivery": self.delivery()["id"], "action": "abandoned"}])
        self.assertEqual(self.dest.read_bytes(), b"prior\n")
        self.assertEqual(self.delivery()["state"], "abandoned")
        self.assertEqual(self.leftovers(), [])

    def test_retry_with_new_payload_after_verified_edit_is_refused(self):
        job, attempt = self.reserve()
        self.put(job, attempt, b"A\n")
        self.dest.write_bytes(b"B\n")
        with self.assertRaises(publish.Refused):
            self.put(job, attempt, b"B\n", now=T0 + 1)
        self.assertEqual(self.dest.read_bytes(), b"B\n")
        stored = self.delivery()
        self.assertEqual(
            (stored["state"], stored["installed_digest"]),
            ("verified", publish.digest_bytes(b"A\n")),
        )

    def test_recovery_preserves_a_file_it_did_not_create_at_the_marker_path(self):
        self.seed(b"prior\n")
        job, attempt = self.reserve(revision="rev-next")
        with mock.patch("captionarr.publish._write_temp", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.put(job, attempt, b"new\n")
        marker = pathlib.Path(self.delivery()["marker"])
        marker.write_bytes(b"foreign file")
        actions = publish.recover(self.store, now=T0 + 1)
        self.assertEqual(actions, [{"delivery": self.delivery()["id"], "action": "unresolved"}])
        self.assertEqual(marker.read_bytes(), b"foreign file")
        self.assertEqual(self.dest.read_bytes(), b"prior\n")
        self.assertEqual(self.delivery()["state"], "unresolved")

    def test_identical_replacement_removes_our_staged_copy(self):
        self.seed(b"same\n")
        job, attempt = self.reserve(revision="rev-next")
        result = self.put(job, attempt, b"same\n")
        self.assertEqual(result["state"], "verified")
        self.assertEqual(self.dest.read_bytes(), b"same\n")
        self.assertEqual(self.leftovers(), [])

    def test_first_publish_uses_the_normal_file_mode(self):
        previous = os.umask(0o022)
        self.addCleanup(os.umask, previous)
        job, attempt = self.reserve()
        self.put(job, attempt, b"new\n")
        self.assertEqual(os.stat(self.dest).st_mode & 0o777, 0o644)

    def test_an_edit_just_before_the_swap_lock_is_refused_and_kept(self):
        self.seed(b"prior\n")
        job, attempt = self.reserve(revision="rev-next")
        real = publish._writing

        def entering(db):
            rows = publish.delivery(self.store, destination=str(self.dest))
            if (
                db is self.store.db
                and self.dest.exists()
                and self.leftovers()
                and rows
                and rows[-1]["state"] == "staged"
            ):
                self.dest.write_bytes(b"outside\n")
            return real(db)

        with mock.patch.object(publish, "_writing", side_effect=entering):
            with self.assertRaises(publish.Refused):
                self.put(job, attempt, b"new\n")
        self.assertEqual(self.dest.read_bytes(), b"outside\n")
        self.assertEqual(self.delivery()["state"], "unresolved")

    def test_path_spellings_share_one_destination_and_generation_history(self):
        folder = self.root / "p"
        folder.mkdir()
        canonical = str(folder / "ep1.ass")
        dotted = str(folder) + "/./ep1.ass"
        job, attempt = self.reserve(dotted, revision="rev-one")
        first = self.put(job, attempt, b"one\n", destination=canonical)
        self.assertEqual(first["state"], "verified")
        self.assertEqual((folder / "ep1.ass").read_bytes(), b"one\n")
        second_job, second_attempt = self.reserve(canonical, revision="rev-two")
        self.assertEqual(
            jobs.request_publication(
                self.store, job_id=second_job, worker="w-1", attempt=second_attempt,
                destination=dotted, now=T0,
            ),
            2,
        )
        second = self.put(second_job, second_attempt, b"two\n", destination=dotted)
        self.assertEqual(second["state"], "verified")
        self.assertEqual((folder / "ep1.ass").read_bytes(), b"two\n")

    def test_a_late_error_after_the_swap_succeeds(self):
        self.seed(b"old\n")
        job, attempt = self.reserve(revision="rev-next")
        real = publish._replace

        def late(source, target):
            real(source, target)
            raise OSError(5, "network share")

        with mock.patch("captionarr.publish._replace", side_effect=late):
            result = self.put(job, attempt, b"new\n")
        self.assertEqual(result["state"], "verified")
        self.assertEqual(self.dest.read_bytes(), b"new\n")
        self.assertEqual(publish.recover(self.store, now=T0 + 1), [])
        next_job, next_attempt = self.reserve(revision="rev-again")
        self.assertEqual(self.put(next_job, next_attempt, b"newer\n")["state"], "verified")

    def test_staged_bytes_changed_at_the_lock_entry_are_refused(self):
        self.seed(b"old\n")
        job, attempt = self.reserve(revision="rev-next")
        real = publish._writing
        changed = []

        def entering(db):
            rows = publish.delivery(self.store, destination=str(self.dest))
            if not changed and db is self.store.db and rows and rows[-1]["state"] == "staged":
                marker = pathlib.Path(rows[-1]["marker"])
                if marker.exists():
                    marker.write_bytes(b"outside marker")
                    changed.append(True)
            return real(db)

        with mock.patch.object(publish, "_writing", side_effect=entering):
            with self.assertRaises(StoreError):
                self.put(job, attempt, b"new\n")
        self.assertTrue(changed)
        self.assertEqual(self.dest.read_bytes(), b"old\n")
        self.assertEqual(self.delivery()["state"], "unresolved")
        self.assertEqual(pathlib.Path(self.delivery()["marker"]).read_bytes(), b"outside marker")

    def test_recovery_refuses_an_edit_made_at_the_lock_entry(self):
        self.seed(b"old\n")
        job, attempt = self.reserve(revision="rev-next")
        with mock.patch("captionarr.publish._replace", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.put(job, attempt, b"new\n")
        real = publish._writing
        changed = []

        def entering(db):
            rows = publish.delivery(self.store, destination=str(self.dest))
            if not changed and db is self.store.db and rows and rows[-1]["state"] == "staged":
                self.dest.write_bytes(b"outside edit")
                changed.append(True)
            return real(db)

        with mock.patch.object(publish, "_writing", side_effect=entering):
            actions = publish.recover(self.store, now=T0 + 1)
        self.assertTrue(changed)
        self.assertEqual(actions, [{"delivery": self.delivery()["id"], "action": "unresolved"}])
        self.assertEqual(self.dest.read_bytes(), b"outside edit")
        self.assertEqual(self.delivery()["state"], "unresolved")

    def test_recovery_refuses_staged_bytes_changed_at_the_lock_entry(self):
        self.seed(b"old\n")
        job, attempt = self.reserve(revision="rev-next")
        with mock.patch("captionarr.publish._replace", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.put(job, attempt, b"new\n")
        real = publish._writing
        changed = []

        def entering(db):
            rows = publish.delivery(self.store, destination=str(self.dest))
            if not changed and db is self.store.db and rows and rows[-1]["state"] == "staged":
                pathlib.Path(rows[-1]["marker"]).write_bytes(b"outside marker")
                changed.append(True)
            return real(db)

        with mock.patch.object(publish, "_writing", side_effect=entering):
            actions = publish.recover(self.store, now=T0 + 1)
        self.assertTrue(changed)
        self.assertEqual(actions, [{"delivery": self.delivery()["id"], "action": "unresolved"}])
        self.assertEqual(self.dest.read_bytes(), b"old\n")
        self.assertEqual(self.delivery()["state"], "unresolved")

    def test_a_relative_destination_is_refused(self):
        job, attempt = self.reserve(revision="rev-relative")
        with self.assertRaises(publish.Refused):
            self.put(job, attempt, b"new\n", destination="relative.ass")


if __name__ == "__main__":
    unittest.main()
