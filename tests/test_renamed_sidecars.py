"""Our subtitle stays ours when it is renamed together with its video. Synthetic files only."""

import os
import unittest
from unittest import mock

from captionarr import jobs, publish
from tests import test_publish as fixtures

VIDEO = "/synthetic/ep-1.mkv"
MOVED = "/synthetic/ep-1 renamed.mkv"


class RenamedSidecars(unittest.TestCase):
    def setUp(self):
        self.t = fixtures.Publish()
        self.t.setUp()
        self.addCleanup(self.t.doCleanups)
        self.store = self.t.store
        self.old = self.t.dest
        self.new = self.t.root / "ep-1 renamed.eng.ass"
        self.count = 0
        self.deliver(self.old, b"first")

    def deliver(self, destination, data):
        self.count += 1
        job, attempt = self.t.reserve(destination, revision=f"r{self.count}")
        try:
            return self.t.put(job, attempt, data, destination)
        finally:
            jobs.complete(self.store, job_id=job, worker="w-1", attempt=attempt, now=fixtures.T0)

    def video_moves(self):
        observation = fixtures.Observation(
            fixtures.Stream("picture-1", 0.0, 10.0, (10000,)),
            (fixtures.Audio("audio-1", 0.0, 10.0, (10000,), position=0, language="eng", channels=2),),
        )
        self.store.gone(VIDEO)
        self.assertEqual(self.store.record(MOVED, observation).item, self.t.item)

    def refused(self, destination, expected):
        with self.assertRaises(publish.Refused):
            self.deliver(destination, b"next")
        self.assertEqual(destination.read_bytes(), expected)

    def test_a_renamed_episode_gets_its_next_subtitle(self):
        self.video_moves()
        os.rename(self.old, self.new)
        self.assertEqual(self.deliver(self.new, b"second")["state"], "verified")
        self.assertEqual(self.new.read_bytes(), b"second")
        self.assertFalse(self.old.exists())
        # And again, also back to the first name.
        self.assertEqual(self.deliver(self.new, b"third")["state"], "verified")
        os.rename(self.new, self.old)
        self.assertEqual(self.deliver(self.old, b"fourth")["state"], "verified")
        self.assertEqual(self.old.read_bytes(), b"fourth")

    def test_the_same_text_is_recorded_at_the_new_place(self):
        os.rename(self.old, self.new)
        self.assertEqual(self.deliver(self.new, b"first")["state"], "verified")
        self.assertEqual(self.t.leftovers(), [])

    def test_an_edit_stays_the_owners_after_a_rename(self):
        os.rename(self.old, self.new)
        self.new.write_bytes(b"first, edited")
        self.refused(self.new, b"first, edited")

    def test_an_edit_made_after_the_check_is_kept(self):
        os.rename(self.old, self.new)
        real = publish._write_temp

        def edit(path, data):
            real(path, data)
            self.new.write_bytes(b"edited meanwhile")

        with mock.patch.object(publish, "_write_temp", edit):
            self.refused(self.new, b"edited meanwhile")

    def test_a_copy_beside_the_original_is_not_ours(self):
        self.new.write_bytes(b"first")
        self.refused(self.new, b"first")

    def test_an_older_text_of_ours_is_not_the_moved_file(self):
        self.deliver(self.old, b"second")
        self.old.unlink()
        self.new.write_bytes(b"first")
        self.refused(self.new, b"first")

    def seen(self, name, picture, sound):
        source = self.store.record(
            f"/synthetic/{name}.mkv",
            fixtures.Observation(
                fixtures.Stream(picture, 0.0, 10.0, (10000,)),
                (fixtures.Audio(sound, 0.0, 10.0, (10000,), position=0, language="eng", channels=2),),
            ),
        )
        return {"item": source.item, "recording": self.store.recordings(source.source)[0]}

    def test_the_same_bytes_under_another_item_are_not_ours(self):
        os.rename(self.old, self.new)
        with mock.patch.multiple(self.t, **self.seen("ep-2", "picture-2", "audio-2")):
            self.refused(self.new, b"first")

    def test_a_better_release_brings_a_new_name_and_new_audio(self):
        better = self.seen("ep-1", "picture-1", "better-audio")
        self.assertEqual(better["item"], self.t.item)
        self.assertNotEqual(better["recording"], self.t.recording)
        os.rename(self.old, self.new)
        with mock.patch.multiple(self.t, **better):
            self.assertEqual(self.deliver(self.new, b"better")["state"], "verified")
        self.assertEqual(self.new.read_bytes(), b"better")

    def test_an_old_place_that_cannot_be_read_is_not_gone(self):
        os.rename(self.old, self.new)
        real = publish.digest_file

        def unreadable(path):
            if os.fspath(path) == os.fspath(self.old):
                raise PermissionError
            return real(path)

        with mock.patch.object(publish, "digest_file", unreadable), self.assertRaises(publish.Refused):
            self.deliver(self.new, b"next")
        self.assertEqual(self.new.read_bytes(), b"first")

    def test_two_episodes_that_swap_names_keep_their_own(self):
        second = self.seen("ep-2", "picture-2", "audio-2")
        with mock.patch.multiple(self.t, **second):
            self.deliver(self.new, b"other episode")
        between = self.t.root / "between"
        for a, b in ((self.old, between), (self.new, self.old), (between, self.new)):
            os.rename(a, b)
        self.refused(self.old, b"other episode")  # not for the first episode
        self.assertEqual(self.deliver(self.new, b"first, newer")["state"], "verified")
        with mock.patch.multiple(self.t, **second):
            self.assertEqual(self.deliver(self.old, b"other, newer")["state"], "verified")


if __name__ == "__main__":
    unittest.main()
