"""C20: the right dub is selected, and what is not known becomes a question. Synthetic episodes only."""

import contextlib
import dataclasses
import pathlib
import subprocess
import tempfile
import unittest

from captionarr import selection as sel
from captionarr.observe import Audio, Observation, Stream, Unusable
from captionarr.selection import Label, classify, labels, select
from captionarr.store import Store, StoreError

PICTURE = Stream("picture", 0.0, 10.0, (10000,))


def audio(name, spoken="eng", channels=2):
    return Audio(name, 0.0, 10.0, (10000,), 0, spoken, channels)


class Selecting(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(pathlib.Path(folder.name) / "state")
        self.addCleanup(self.store.close)

    def record(self, *streams, picture=PICTURE):
        tracks = tuple(dataclasses.replace(s, position=n) for n, s in enumerate(streams))
        self.seen = self.store.record("/synthetic/episode.mkv", Observation(picture, tracks))
        self.heard = self.store.recordings(self.seen.source)

    def select(self, *found):
        given = {label.position: label for label in found}
        found = tuple(given.get(n, Label(n)) for n in range(len(self.heard)))
        before = list(self.store.db.iterdump())
        first = select(self.store, self.seen.source, found)
        self.assertEqual(select(self.store, self.seen.source, found), first)
        self.assertEqual(list(self.store.db.iterdump()), before)
        if first.question:
            self.assertEqual(first.outputs, ())
        return first

    def positions(self, selection):
        return [o.positions for o in selection.outputs]

    def kinds(self, selection):
        return [s.kind for s in selection.streams]

    def test_a_commentary_marked_default_loses_to_the_dub(self):
        self.record(audio("talk"), audio("japanese", "jpn"), audio("dub"))
        for talk in (Label(0, "Commentary by the cast", default=True), Label(0, default=True, comment=True)):
            got = self.select(talk)
            self.assertEqual(self.kinds(got), ["commentary", "other_language", "dub"])
            self.assertEqual((got.question, self.positions(got)), (None, [(2,)]))
            self.assertTrue(got.streams[0].default)

    def test_order_and_default_never_decide(self):
        for order in ((0, 1, 2), (2, 1, 0), (1, 2, 0)):
            for default in range(3):
                made = [audio("dub"), audio("japanese", "jpn"), audio("talk")]
                self.record(*(made[n] for n in order))
                at = {n: place for place, n in enumerate(order)}
                found = [Label(at[2], "Audio Commentary")]
                if default != at[2]:
                    found.append(Label(default, default=True))
                got = self.select(*found)
                self.assertEqual(self.positions(got), [(at[0],)])

    def test_two_streams_nobody_compared_are_a_question(self):
        self.record(audio("dub"), audio("other"))
        got = self.select()
        self.assertEqual((got.question, got.unsure), ("performance_unknown", ((0, 1),)))

    def test_a_second_mix_adds_no_output(self):
        self.record(audio("stereo"), audio("surround", channels=6))
        self.store.answer(*self.heard, "same", "owner")
        got = self.select()
        self.assertEqual((self.positions(got), got.outputs[0].suffix), ([(0, 1)], ".eng"))

    def test_two_dubs_get_an_output_and_a_name_each(self):
        self.record(audio("first"), audio("second"))
        self.store.answer(*self.heard, "other", "owner")
        got = self.select()
        self.assertEqual(self.positions(got), [(0,), (1,)])
        names = {o.performance: o.suffix for o in got.outputs}
        self.assertEqual(sorted(names.values()), [f".dub-{self.heard[1]}.eng", ".eng"])
        # The names stay with the dubs when a later file holds them in another order.
        self.record(audio("second"), audio("first"))
        again = self.select()
        self.assertEqual({o.performance: o.suffix for o in again.outputs}, names)
        self.assertEqual(self.positions(again), [(1,), (0,)])

    def test_one_open_pair_among_three_is_named(self):
        self.record(audio("a"), audio("b"), audio("c"))
        a, b, c = self.heard
        self.store.answer(a, b, "same", "owner")
        self.assertEqual(self.select().unsure, ((0, 2), (1, 2)))
        self.store.answer(b, c, "other", "owner")
        self.assertEqual(self.positions(self.select()), [(0, 1), (2,)])

    def test_a_choice_wins_and_stays(self):
        self.record(audio("first"), audio("second"))
        self.store.choose(self.seen.item, self.heard[1], "owner")
        self.assertEqual(self.positions(self.select()), [(1,)])  # also without a verdict on the pair
        # Even for a stream that this module would not take.
        self.assertEqual(self.positions(self.select(Label(1, "Commentary"))), [(1,)])
        self.record(audio("second"), audio("third"))
        self.assertEqual(self.positions(self.select()), [(0,)])

    def test_a_chosen_dub_that_is_missing_never_becomes_another(self):
        self.record(audio("first"), audio("second"))
        self.store.choose(self.seen.item, self.heard[1], "owner")
        self.record(audio("first"))
        self.assertEqual(self.select().question, "chosen_dub_missing")

    def test_without_a_dub_the_reason_is_named(self):
        for streams, found, question in (
            ((), (), "no_audio"),
            ((audio("japanese", "jpn"),), (), "no_english_audio"),
            ((audio("japanese", "jpn"), audio("talk")), (Label(1, comment=True),), "no_english_audio"),
            ((audio("a", None),), (), "audio_unclear"),
        ):
            with self.subTest(question):
                self.record(*streams, picture=dataclasses.replace(PICTURE, fingerprint=question))
                self.assertEqual(self.select(*found).question, question)

    def test_an_unclear_stream_is_shown_and_does_not_stop_the_dub(self):
        self.record(audio("dub"), audio("untagged", None))
        got = self.select()
        self.assertEqual((self.kinds(got), self.positions(got)), (["dub", "unclear"], [(0,)]))

    def test_labels_of_another_file_are_refused(self):
        self.record(audio("dub"))
        for found in ((), (Label(0), Label(1)), (Label(1),)):
            with self.assertRaises(StoreError):
                select(self.store, self.seen.source, found)


class Classes(unittest.TestCase):
    def test_what_titles_and_marks_mean(self):
        for spoken, label, kind in (
            ("eng", Label(0, "Director's COMMENTARY"), "commentary"),
            (None, Label(0, "Commentaries"), "commentary"),
            ("eng", Label(0, "English", descriptive=True), "descriptive"),
            ("eng", Label(0, "English - Audio Description"), "descriptive"),
            ("eng", Label(0, "Isolated Score"), "unclear"),
            ("eng", Label(0, "Japanese"), "unclear"),
            ("jpn", Label(0, "English Dub"), "unclear"),
            ("jpn", Label(0, "Japanese"), "other_language"),
            # An older mix, and names that only look like one of the words above.
            ("eng", Label(0, "Original soundtrack"), "dub"),
            ("eng", Label(0, "Music by the band"), "dub"),
            ("eng", Label(0, "Surround 5.1"), "dub"),
            ("eng", Label(0), "dub"),
        ):
            with self.subTest(label.title, spoken=spoken):
                self.assertEqual(classify(spoken, label)[0], kind)


class Reading(unittest.TestCase):
    def test_titles_and_marks_come_from_the_file(self):
        with tempfile.TemporaryDirectory() as folder:
            video = pathlib.Path(folder) / "part 1: made.mkv"
            made = ["-f", "lavfi", "-i", "color=s=16x16:d=1", *["-f", "lavfi", "-i", "sine=d=1"] * 3]
            marks = ["-metadata:s:a:0", "title=Cast commentary", "-disposition:a:0", "default+comment"]
            marks += ["-disposition:a:1", "visual_impaired", "-disposition:a:2", "0"]
            maps = [x for n in range(4) for x in ("-map", str(n))]
            run = ["ffmpeg", "-v", "error", "-nostdin", *made, *maps, "-c:v", "ffv1", "-c:a", "flac", *marks]
            subprocess.run([*run, f"file:{video}"], check=True)
            self.assertEqual(
                labels(video),
                (Label(0, "Cast commentary", default=True, comment=True), Label(1, descriptive=True), Label(2)),
            )

    def test_a_name_with_a_colon_is_a_name(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.chdir(folder):
            run = ["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i", "sine=d=1", "file:Re:made.mkv"]
            subprocess.run(run, check=True)
            self.assertEqual(len(labels("Re:made.mkv")), 1)

    def test_a_file_that_is_no_video_is_refused_without_its_name(self):
        with tempfile.TemporaryDirectory() as folder:
            bad = pathlib.Path(folder) / "private-name.mkv"
            bad.write_bytes(b"not a video")
            with self.assertRaises(Unusable) as caught:
                sel.labels(bad)
            self.assertEqual(caught.exception.reason, "unreadable")
            self.assertNotIn("private-name", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
