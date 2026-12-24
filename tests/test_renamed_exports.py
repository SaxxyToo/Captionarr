"""Inspection and restore follow a subtitle that was renamed with its video. Synthetic files only."""

import dataclasses
import os
import unittest
from unittest import mock

from captionarr import exports, jobs, publish
from tests import test_exports, test_publish as fixtures
from tests.test_exports_follow_fits import MIX, SEEN, SMALLER, with_sound

VIDEO, STAGES = test_exports.VIDEO, test_exports.STAGES
MOVED = "/synthetic/ep-1 renamed.mkv"


class RenamedExports(unittest.TestCase):
    def setUp(self):
        self.start()

    def start(self):
        self.e = test_exports.Exports()
        self.e.setUp()
        self.addCleanup(self.e.doCleanups)
        self.store, self.old = self.e.store, self.e.t.dest
        self.new = self.e.t.root / "ep-1 renamed.eng.ass"

    def move(self, seen=SEEN, subtitle=True, video=MOVED, old=VIDEO, files=None):
        """The video, and its subtitle unless told otherwise, get another name. Returns the new key."""
        self.store.gone(old)
        self.store.record(video, seen, self.e.t.item)  # a library manager says which episode it is
        if subtitle:
            os.rename(*(files or (self.old, self.new)))
        return exports.revision(self.store, video, 0, STAGES)

    def inspect(self, key, destination=None):
        return exports.inspect(self.store, destination or self.new, key)

    def restore(self, key, destination=None):
        destination = str(destination or self.new)
        job, attempt = self.e.t.reserve(destination, revision=key)
        try:
            return exports.restore(self.store, job=job, worker="w-1", attempt=attempt,
                                   destination=destination, now=fixtures.T0)
        finally:
            jobs.fail(self.store, job_id=job, worker="w-1", attempt=attempt, now=fixtures.T0)

    def test_a_renamed_subtitle_is_current_and_can_be_restored(self):
        for seen in (SEEN, SMALLER):
            with self.subTest(picture=seen.picture.fingerprint):
                self.start()
                key = self.move(seen)
                self.assertEqual((self.inspect(key).work, self.inspect(key).reason), ("skip", "current"))
                self.new.unlink()
                self.assertEqual((self.inspect(key).work, self.inspect(key).reason), ("restore", "missing"))
                self.assertEqual(self.restore(key)["state"], "verified")
                self.assertEqual(self.new.read_bytes(), b"original")
                self.assertFalse(self.old.exists())
                self.assertEqual(self.inspect(key).work, "skip")

    def test_back_to_the_first_name(self):
        self.newer_text_at_the_new_name()
        key = self.move(video=VIDEO, old=MOVED, files=(self.new, self.old))
        self.assertEqual(self.inspect(key, self.old).work, "skip")

    def newer_text_at_the_new_name(self):
        key = self.move()
        job, attempt = self.e.t.reserve(self.new, revision=key)
        self.e.t.put(job, attempt, b"newer", self.new)
        jobs.complete(self.store, job_id=job, worker="w-1", attempt=attempt, now=fixtures.T0)
        return key

    def test_a_loss_after_going_back_restores_the_newest_text(self):
        self.newer_text_at_the_new_name()
        key = self.move(video=VIDEO, old=MOVED, files=(self.new, self.old))
        self.old.unlink()
        self.assertEqual(self.inspect(key, self.old).work, "restore")
        self.assertEqual(self.restore(key, self.old)["state"], "verified")
        self.assertEqual(self.old.read_bytes(), b"newer")

    def test_after_two_renames_only_the_newest_text_counts(self):
        third = self.e.t.root / "third.eng.ass"
        self.newer_text_at_the_new_name()
        key = self.move(video="/synthetic/third.mkv", old=MOVED, files=(self.new, third))
        self.assertEqual(self.inspect(key, third).work, "skip")
        third.write_bytes(b"original")
        self.assertEqual(self.inspect(key, third).reason, "origin_unknown")
        third.unlink()
        self.assertEqual(self.restore(key, third)["state"], "verified")
        self.assertEqual(third.read_bytes(), b"newer")

    def test_an_older_text_that_reappears_is_not_current_and_not_replaced(self):
        key = self.newer_text_at_the_new_name()
        self.new.write_bytes(b"original")
        self.assertEqual(self.inspect(key).reason, "changed_outside")
        job, attempt = self.e.t.reserve(self.new, revision=key)
        with self.assertRaises(publish.Refused):
            self.e.t.put(job, attempt, b"newest", self.new)
        self.assertEqual(self.new.read_bytes(), b"original")

    def test_an_edit_stays_the_owners(self):
        key = self.move()
        self.new.write_bytes(b"edited")
        self.assertEqual(self.inspect(key).reason, "origin_unknown")
        with self.assertRaises(publish.Refused):
            self.restore(key)
        self.assertEqual(self.new.read_bytes(), b"edited")

    def test_a_copy_is_not_a_move(self):
        # The text is still in its old place.
        self.new.write_bytes(b"original")
        self.assertEqual(self.inspect(self.move(subtitle=False)).reason, "origin_unknown")
        # The video is still in its old place.
        self.start()
        os.rename(self.old, self.new)
        self.assertEqual(self.inspect(self.e.key).reason, "origin_unknown")
        self.new.unlink()
        self.assertEqual(self.inspect(self.e.key).reason, "origin_unknown")
        with self.assertRaises(publish.Refused):
            self.restore(self.e.key)
        self.assertFalse(self.new.exists())

    def test_other_sound_or_another_text_is_not_reused(self):
        other = self.move(with_sound(MIX))
        self.assertEqual(self.inspect(other).reason, "revision_changed")
        self.start()
        self.move()
        layout = exports.revision(self.store, MOVED, 0, dataclasses.replace(STAGES, render="new"))
        self.assertEqual(self.inspect(layout).reason, "revision_changed")
        self.new.unlink()
        self.assertEqual(self.inspect(layout).work, "hold")

    def test_the_subtitle_of_another_episode_is_not_ours(self):
        picture = dataclasses.replace(SEEN.picture, fingerprint="picture-2")
        sound = dataclasses.replace(SEEN.audio[0], fingerprint="audio-2")
        self.store.record("/synthetic/ep-2.mkv", dataclasses.replace(SEEN, picture=picture, audio=(sound,)))
        key = exports.revision(self.store, "/synthetic/ep-2.mkv", 0, STAGES)
        self.move()
        self.assertEqual(self.inspect(key).reason, "origin_unknown")

    def test_an_interrupted_delivery_at_the_old_place_holds(self):
        with mock.patch.object(publish, "_replace", side_effect=KeyboardInterrupt):
            job, attempt = self.e.t.reserve(revision=self.e.key)
            with self.assertRaises(KeyboardInterrupt):
                self.e.t.put(job, attempt, b"second")
        self.assertEqual(self.inspect(self.move()).reason, "pending_or_unresolved")

    def test_a_reset_after_the_rename_counts(self):
        key = self.move()
        self.e.t.job(revision="fresh-transcript")
        self.assertEqual(self.inspect(key).reason, "superseded")

    def test_a_text_that_returns_to_its_old_place_stops_the_restore(self):
        key = self.move()
        self.new.unlink()
        real = publish.publish

        def interleave(*args, **kwargs):
            self.old.write_bytes(b"original")
            return real(*args, **kwargs)

        with mock.patch.object(publish, "publish", interleave):
            with self.assertRaisesRegex(publish.Refused, "changed before restoration"):
                self.restore(key)
        self.assertFalse(self.new.exists())

    def other_recording(self, seen, video, destination, text):
        """Another file of the same episode with its own delivered subtitle. Returns its key and recording."""
        source = self.store.record(video, seen, self.e.t.item).source
        key, recording = exports.revision(self.store, video, 0, STAGES), self.store.recordings(source)[0]
        with mock.patch.object(self.e.t, "recording", recording):
            job, attempt = self.e.t.reserve(destination, revision=key)
            self.e.t.put(job, attempt, text, destination)
            jobs.complete(self.store, job_id=job, worker="w-1", attempt=attempt, now=fixtures.T0)
        return key, recording

    def test_a_cut_that_takes_the_place_of_another_keeps_its_subtitle(self):
        cut = dataclasses.replace(SEEN, picture=dataclasses.replace(SEEN.picture, fingerprint="longer cut"),
                                  audio=(dataclasses.replace(SEEN.audio[0], fingerprint="longer audio"),))
        self.other_recording(cut, MOVED, self.new, b"longer")
        self.store.gone(MOVED)
        self.new.unlink()
        key = self.move()
        self.assertEqual(self.inspect(key).work, "skip")
        job, attempt = self.e.t.reserve(self.new, revision=key)
        self.assertEqual(self.e.t.put(job, attempt, b"newer", self.new)["state"], "verified")

    def test_of_two_mixes_the_newest_text_counts(self):
        """The mix at this place was delivered last, so the older text of the other mix is not restored."""
        mix = with_sound(MIX)
        _, recording = self.other_recording(mix, MOVED, self.new, b"mix")
        self.store.answer(self.e.t.recording, recording, "same", "owner")
        self.store.gone(MOVED)
        self.new.unlink()
        key = self.move()  # brings the older text along
        self.new.unlink()
        self.assertEqual(self.inspect(key).work, "restore")
        self.assertEqual(self.restore(key)["state"], "verified")
        self.assertEqual(self.new.read_bytes(), b"mix")

    def test_two_copies_of_one_episode_keep_their_own_subtitle(self):
        """Another cut of the episode has its own text; losing both files must not mix them up."""
        cut = dataclasses.replace(SEEN, picture=dataclasses.replace(SEEN.picture, fingerprint="longer cut"),
                                  audio=(dataclasses.replace(SEEN.audio[0], fingerprint="longer audio"),))
        seen = self.store.record("/synthetic/cut.mkv", cut, self.e.t.item)
        key = exports.revision(self.store, "/synthetic/cut.mkv", 0, STAGES)
        with mock.patch.object(self.e.t, "recording", self.store.recordings(seen.source)[0]):
            job, attempt = self.e.t.reserve(self.new, revision=key)
            self.e.t.put(job, attempt, b"longer", self.new)
        self.old.unlink()
        self.new.unlink()
        self.assertEqual(self.inspect(self.e.key, self.old).work, "restore")
        self.assertEqual(self.inspect(key).work, "restore")
        # Also after both got a new name: each finds its own, not simply the newest.
        keys = {
            name: self.move(seen, subtitle=False, video=f"/synthetic/{name}.mkv", old=video)
            for video, name, seen in ((VIDEO, "one", SEEN), ("/synthetic/cut.mkv", "two", cut))
        }
        for name, moved in keys.items():
            self.assertEqual(self.inspect(moved, self.e.t.root / f"{name}.eng.ass").work, "restore")


if __name__ == "__main__":
    unittest.main()
