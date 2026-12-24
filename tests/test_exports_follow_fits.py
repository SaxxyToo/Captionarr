"""The restore check and the planner agree when the video changes under a subtitle. Synthetic files only."""

import dataclasses
import unittest
from unittest import mock

from captionarr import exports, jobs, publish
from captionarr.planner import Published, Track, explain
from tests import test_exports, test_publish as fixtures

VIDEO, STAGES = test_exports.VIDEO, test_exports.STAGES
SOUND = fixtures.Audio("audio-1", 0.0, 10.0, (10000,), position=0, language="eng", channels=2)
SEEN = fixtures.Observation(fixtures.Stream("picture-1", 0.0, 10.0, (10000,)), (SOUND,))
SMALLER = dataclasses.replace(SEEN, picture=dataclasses.replace(SEEN.picture, fingerprint="smaller"))
MIX = dataclasses.replace(SOUND, fingerprint="mix", channels=6)


def with_sound(sound, seen=SEEN):
    return dataclasses.replace(seen, audio=(sound,))


class FollowFits(unittest.TestCase):
    def setUp(self):
        self.start()

    def start(self):
        t = self.e = test_exports.Exports()
        t.setUp()
        self.addCleanup(t.doCleanups)
        self.store, self.dest = t.store, t.t.dest
        self.first = self.live()

    def live(self):
        return self.store.db.execute("SELECT source FROM sighting WHERE until IS NULL").fetchone()[0]

    def replace(self, seen, answer=None):
        """Another file at the same path, and perhaps what a person said about its sound. Returns the new key."""
        self.store.record(VIDEO, seen)
        if answer:
            self.store.answer(self.e.t.recording, self.heard(), answer, "owner")
        return exports.revision(self.store, VIDEO, 0, STAGES)

    def heard(self):
        return self.store.recordings(self.live())[0]

    def reserve(self, key, action="render"):
        with mock.patch.object(self.e.t, "recording", self.heard()):
            return self.e.t.reserve(action=action, revision=key)

    def restore(self, key, action="render"):
        job, attempt = self.reserve(key, action)
        return exports.restore(self.store, job=job, worker="w-1", attempt=attempt,
                               destination=self.e.path, now=fixtures.T0)

    def planned(self):
        digest = publish.digest_bytes(b"original")
        return explain(
            self.store, Track(self.live(), 0), STAGES, Published(Track(self.first, 0), STAGES, digest, 1),
            locator="x", installed=digest if self.dest.exists() else None, generation=1, saved_render=digest,
            words_available=True, corrections_available=True,
        ).work

    def test_both_give_the_same_answer_for_every_change(self):
        fits = {
            "smaller encode": (SMALLER,),
            "language tag removed": (with_sound(dataclasses.replace(SOUND, language=None)),),
            "another mix of the same dub": (with_sound(MIX), "same"),
        }
        differs = {
            "other sound": (with_sound(dataclasses.replace(SOUND, fingerprint="audio-2")), "other"),
            "another mix nobody judged": (with_sound(MIX),),
            "another mix under another picture": (with_sound(MIX, SMALLER), "same"),
            "the same sound with another start": (with_sound(dataclasses.replace(SOUND, start=3.0, end=13.0)),),
            "the same sound with a gap": (with_sound(dataclasses.replace(SOUND, marks=(10000, 13000))),),
        }
        for name, change in {**fits, **differs}.items():
            with self.subTest(name):
                self.start()
                key = self.replace(*change)
                self.assertNotEqual(key, self.e.key)
                if name in fits:
                    self.assertEqual((self.e.inspect(key).work, self.planned()), ("skip", "skip"))
                    self.dest.unlink()
                    self.assertEqual((self.e.inspect(key).work, self.planned()), ("restore", "restore"))
                    self.assertEqual(self.restore(key)["state"], "verified")
                    self.assertEqual(self.dest.read_bytes(), b"original")
                    self.assertEqual(self.e.inspect(key).work, "skip")
                else:
                    self.assertEqual(self.e.inspect(key).reason, "revision_changed")
                    self.assertNotIn(self.planned(), ("skip", "restore"))
                    self.dest.unlink()
                    self.assertNotIn(self.planned(), ("skip", "restore"))
                    with self.assertRaises(publish.Refused):
                        self.restore(key)
                    self.assertFalse(self.dest.exists())

    def test_another_stage_is_still_another_subtitle(self):
        self.replace(SMALLER)
        for stage in ("recognition", "transcript", "correction", "render"):
            with self.subTest(stage):
                stages = dataclasses.replace(STAGES, **{stage: "new"})
                key = exports.revision(self.store, VIDEO, 0, stages)
                self.assertEqual(self.e.inspect(key).reason, "revision_changed")

    def test_the_key_of_the_replaced_video_authorizes_nothing(self):
        self.replace(SMALLER)
        self.dest.unlink()
        self.assertEqual(self.e.inspect(self.e.key).reason, "revision_changed")
        with self.assertRaises(publish.Refused):
            self.e.restore()
        self.assertFalse(self.dest.exists())

    def test_an_answer_that_changes_before_the_intent_stops_the_restore(self):
        key = self.replace(with_sound(MIX), "same")
        self.dest.unlink()
        real = publish.publish

        def interleave(*args, **kwargs):
            self.store.answer(self.e.t.recording, self.heard(), "other", "owner")
            return real(*args, **kwargs)

        with mock.patch.object(publish, "publish", interleave):
            with self.assertRaisesRegex(publish.Refused, "changed before restoration"):
                self.restore(key)
        self.assertFalse(self.dest.exists())

    def test_a_reset_in_the_lane_of_either_mix_counts(self):
        for theirs in (False, True):
            with self.subTest(other_mix=theirs):
                self.start()
                key = self.replace(with_sound(MIX), "same")
                recording = self.heard() if theirs else self.e.t.recording
                with mock.patch.object(self.e.t, "recording", recording):
                    self.e.t.job(revision="fresh-transcript")
                self.assertEqual(self.e.inspect(key).reason, "superseded")

    def test_older_work_for_a_mix_that_returns_does_not_block(self):
        key = self.replace(with_sound(MIX), "same")
        job, attempt = self.reserve("an older layout")
        jobs.fail(self.store, job_id=job, worker="w-1", attempt=attempt, now=fixtures.T0)
        self.store.record(VIDEO, SEEN)
        self.e.publish()
        self.assertEqual(self.replace(with_sound(MIX)), key)
        self.assertEqual(self.e.inspect(key).work, "skip")
        self.dest.unlink()
        self.assertEqual(self.restore(key)["state"], "verified")

    def test_a_restore_needs_the_lane_of_the_current_sound_and_the_same_action(self):
        key = self.replace(with_sound(MIX), "same")
        self.dest.unlink()
        job, attempt = self.e.t.reserve(revision=key)  # still names the first mix
        with self.assertRaisesRegex(publish.Refused, "wrong export lane"):
            exports.restore(self.store, job=job, worker="w-1", attempt=attempt,
                            destination=self.e.path, now=fixtures.T0)
        jobs.fail(self.store, job_id=job, worker="w-1", attempt=attempt, now=fixtures.T0)
        with self.assertRaisesRegex(publish.Refused, "wrong export lane"):
            self.restore(key, action="decode")
        self.assertFalse(self.dest.exists())

    def test_an_interrupted_restore_is_settled_after_another_encode(self):
        marker = self.e.interrupt_staging()
        key = self.replace(SMALLER)
        self.assertEqual(self.e.inspect(key).work, "restore")
        self.assertEqual(self.restore(key)["state"], "verified")
        self.assertEqual(marker.read_bytes(), b"?")


if __name__ == "__main__":
    unittest.main()
