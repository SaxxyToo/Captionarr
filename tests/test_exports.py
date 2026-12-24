"""Disposable, offline checks of the store-to-publisher boundary."""
import dataclasses
import unittest
from unittest import mock

from captionarr import exports, jobs, planner, publish
from captionarr.store import migrate
from tests import test_publish as fixtures

VIDEO = "/synthetic/ep-1.mkv"
STAGES = planner.Stages("asr", "words", "edits", "layout")


class Exports(unittest.TestCase):
    def setUp(self):
        t = self.t = fixtures.Publish()
        t.setUp()
        self.addCleanup(t.doCleanups)
        self.store = t.store
        self.path = str(t.dest)
        self.key = exports.revision(self.store, VIDEO, 0, STAGES)
        self.publish()

    def publish(self):
        job, attempt = self.t.reserve(revision=self.key)
        self.t.put(job, attempt, b"original")
        jobs.complete(self.store, job_id=job, worker="w-1", attempt=attempt, now=fixtures.T0)

    def inspect(self, key=None):
        return exports.inspect(self.store, self.path, key or self.key)

    def restore(self, key=None):
        job, attempt = self.t.reserve(revision=key or self.key)
        return exports.restore(self.store, job=job, worker="w-1", attempt=attempt,
                               destination=self.path, now=fixtures.T0)

    def test_missing_export_is_reusable_without_models(self):
        self.assertEqual(self.inspect().work, "skip")
        self.t.dest.unlink()
        self.assertEqual(self.inspect().work, "restore")
        with mock.patch("socket.socket", side_effect=AssertionError):
            result = self.restore()
        self.assertEqual(result["installed_digest"], publish.digest_bytes(b"original"))
        self.assertEqual(self.t.dest.read_bytes(), b"original")
        self.assertFalse(self.inspect().score_eligible)

    def test_edit_and_unknown_file_are_held(self):
        self.t.dest.write_bytes(b"originaL")
        self.assertEqual(self.inspect().reason, "changed_outside")
        with self.assertRaises(publish.Refused):
            self.restore()
        self.assertEqual(self.t.dest.read_bytes(), b"originaL")
        unknown = self.t.root / "unknown.ass"
        unknown.write_bytes(b"original")
        self.assertEqual(exports.inspect(self.store, unknown, self.key).reason, "origin_unknown")

    def test_reset_cannot_relabel_surviving_bytes(self):
        reset = exports.revision(self.store, VIDEO, 0, dataclasses.replace(STAGES, transcript="new"))
        self.assertFalse(self.inspect(reset).score_eligible)
        self.assertEqual(self.inspect(reset).work, "hold")
        self.t.dest.unlink()
        with self.assertRaises(publish.Refused):
            self.restore(reset)
        self.assertFalse(self.t.dest.exists())

    def test_replacement_invalidates_the_old_key(self):
        self.store.record(VIDEO, fixtures.Observation(
            fixtures.Stream("replacement", 0.0, 10.0, (10000,)),
            (fixtures.Audio("audio-1", 0.0, 10.0, (10000,), position=0, language="eng", channels=2),),
        ))
        self.assertEqual(self.inspect().reason, "revision_changed")
        self.assertFalse(self.inspect().score_eligible)
        self.t.dest.unlink()
        with self.assertRaises(publish.Refused):
            self.restore()

    def test_corrupt_and_missing_copy_are_not_published(self):
        self.t.dest.unlink()
        job, attempt = self.t.reserve(revision=self.key)
        for sql in ("UPDATE export_copy SET data = X'00'", "DELETE FROM export_copy"):
            self.store.db.execute(sql)
            self.assertEqual(self.inspect().reason, "export_unavailable")
            with self.assertRaises(publish.Refused):
                exports.restore(self.store, job=job, worker="w-1", attempt=attempt,
                                destination=self.path, now=fixtures.T0)
            self.assertFalse(self.t.dest.exists())

    def test_interrupted_restore_preserves_intent_and_checks_source_again(self):
        self.t.dest.unlink()
        with mock.patch.object(publish, "_replace", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.restore()
        self.assertEqual(self.inspect().reason, "pending_or_unresolved")
        self.assertEqual(self.t.delivery()["state"], "staged")
        self.store.gone(VIDEO)
        self.assertEqual(publish.recover(self.store, now=fixtures.T0)[0]["action"], "abandoned")
        self.assertFalse(self.t.dest.exists())

    def test_unreadable_and_symlink_are_not_missing(self):
        with mock.patch.object(publish, "digest_file", side_effect=PermissionError):
            self.assertEqual(self.inspect().reason, "unverifiable")
        self.t.dest.unlink()
        self.t.dest.symlink_to(self.t.root / "absent")
        self.assertEqual(self.inspect().reason, "not_regular")
        with self.assertRaises(publish.Refused):
            self.restore()
        self.assertTrue(self.t.dest.is_symlink())

    def test_upgrade_never_adopts_an_existing_file(self):
        migrate(self.store.db, self.store.folder, target=4)
        migrate(self.store.db, self.store.folder)
        self.assertEqual(self.inspect().work, "skip")
        self.t.dest.unlink()
        self.assertEqual(self.inspect().reason, "export_unavailable")

    def test_an_edit_between_inspection_and_intent_survives(self):
        self.t.dest.unlink()
        original = publish.publish

        def interleave(*args, **kwargs):
            self.t.dest.write_bytes(b"outside")
            return original(*args, **kwargs)

        with mock.patch.object(publish, "publish", interleave):
            with self.assertRaises(publish.Refused):
                self.restore()
        self.assertEqual(self.t.dest.read_bytes(), b"outside")

    def test_another_lane_cannot_restore_the_export(self):
        self.t.dest.unlink()
        job, attempt = self.t.reserve(action="decode", revision=self.key)
        with self.assertRaises(publish.Refused):
            exports.restore(self.store, job=job, worker="w-1", attempt=attempt,
                            destination=self.path, now=fixtures.T0)
        self.assertFalse(self.t.dest.exists())

    def test_queued_reset_invalidates_a_stale_inspection_request(self):
        self.t.job(revision="fresh-transcript")
        self.assertEqual(self.inspect().reason, "superseded")
        self.t.dest.unlink()
        self.assertEqual(self.inspect().work, "hold")

    def test_reopen_and_restore_after_an_interrupted_swap(self):
        from captionarr.store import Store

        self.t.dest.unlink()
        with mock.patch.object(publish, "_replace", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.restore()
        self.store.close()
        with Store(self.store.folder) as reopened:
            self.assertEqual(publish.recover(reopened, now=fixtures.T0)[0]["action"], "completed")
            self.assertEqual(exports.inspect(reopened, self.path, self.key).work, "skip")
        self.assertEqual(self.t.dest.read_bytes(), b"original")

    def interrupt_staging(self, *, payload=None, key=None, missing=True):
        if missing:
            self.t.dest.unlink()
        job, attempt = self.t.reserve(revision=key or self.key)

        def partial(path, data):
            # Not the beginning of our text, so recovery must leave it.
            fixtures.pathlib.Path(path).write_bytes(b"?")
            raise KeyboardInterrupt

        with mock.patch.object(publish, "_write_temp", partial), self.assertRaises(KeyboardInterrupt):
            if payload is None:
                exports.restore(self.store, job=job, worker="w-1", attempt=attempt,
                                destination=self.path, now=fixtures.T0)
            else:
                self.t.put(job, attempt, payload)
        if not missing:
            # The file existed at intent but disappeared before recovery.
            self.t.dest.unlink()
        self.assertEqual(publish.recover(self.store, now=fixtures.T0)[0]["action"], "unresolved")
        jobs.fail(self.store, job_id=job, worker="w-1", attempt=attempt, now=fixtures.T0)
        return fixtures.pathlib.Path(self.t.delivery()["marker"])

    def test_retry_missing_after_partial_staging_preserves_evidence(self):
        marker = self.interrupt_staging()
        self.assertEqual(self.inspect().work, "restore")
        self.restore()
        self.assertEqual(self.inspect().work, "skip")
        self.assertEqual(marker.read_bytes(), b"?")

    def test_new_verification_supersedes_old_conflict(self):
        self.interrupt_staging()
        self.publish()
        self.assertEqual(self.inspect().work, "skip")
        self.t.dest.unlink()
        self.assertEqual(self.inspect().work, "restore")

    def test_partial_staging_does_not_authorize_replacing_an_edit(self):
        self.interrupt_staging()
        self.t.dest.write_bytes(b"outside")
        with self.assertRaises(publish.Refused):
            self.restore()
        self.assertEqual(self.t.dest.read_bytes(), b"outside")

    def test_returning_share_reuses_only_the_same_source_at_that_path(self):
        video = fixtures.Observation(
            fixtures.Stream("picture-1", 0.0, 10.0, (10000,)),
            (fixtures.Audio("audio-1", 0.0, 10.0, (10000,), position=0, language="eng", channels=2),),
        )
        self.store.record("/synthetic/other.mkv", video)
        self.store.gone(VIDEO)
        self.assertEqual(self.inspect().work, "hold")
        self.store.record(VIDEO, video)
        self.assertEqual(exports.revision(self.store, VIDEO, 0, STAGES), self.key)
        self.assertEqual(self.inspect().work, "skip")
        self.t.dest.unlink()
        self.restore()
        self.assertEqual(self.t.dest.read_bytes(), b"original")

    def test_source_replaced_after_reservation_blocks_publish(self):
        job, attempt = self.t.reserve(revision=self.key)
        self.store.record(VIDEO, fixtures.Observation(
            fixtures.Stream("other-cut", 0.0, 10.0, (10000,)),
            (fixtures.Audio("other-sound", 0.0, 10.0, (10000,), position=0, language="eng", channels=2),),
        ))
        with self.assertRaises(publish.Refused):
            self.t.put(job, attempt, b"stale")
        self.assertEqual(self.t.dest.read_bytes(), b"original")

    def test_current_requires_the_recording_at_that_position(self):
        self.assertTrue(exports.current(self.store.db, self.key, self.t.item, self.t.recording))
        self.assertFalse(exports.current(self.store.db, self.key, self.t.item, self.t.recording + 1))

    def test_interrupted_different_payload_is_not_a_restore(self):
        self.interrupt_staging(payload=b"new text")
        self.assertEqual(self.inspect().reason, "pending_or_unresolved")

    def test_interrupted_replacement_is_not_a_restore(self):
        self.interrupt_staging(payload=b"original", missing=False)
        self.assertEqual(self.inspect().reason, "pending_or_unresolved")

    def test_unresolved_marker_and_returned_file_hold_even_if_bytes_match(self):
        self.interrupt_staging()
        self.t.dest.write_bytes(b"original")
        self.assertEqual(self.inspect().reason, "pending_or_unresolved")

    def test_same_bytes_from_another_interrupted_revision_hold(self):
        other = exports.revision(self.store, VIDEO, 0, dataclasses.replace(STAGES, render="other"))
        self.interrupt_staging(payload=b"original", key=other)
        self.t.job(revision=self.key)
        self.assertEqual(self.inspect().reason, "pending_or_unresolved")

    def test_restore_refuses_matching_file_that_arrives_before_intent(self):
        self.t.dest.unlink()
        original = publish.publish

        def interleave(*args, **kwargs):
            self.t.dest.write_bytes(b"original")
            return original(*args, **kwargs)

        with mock.patch.object(publish, "publish", interleave):
            with self.assertRaises(publish.Refused):
                self.restore()
        self.assertEqual(len(publish.delivery(self.store, destination=self.path)), 1)
