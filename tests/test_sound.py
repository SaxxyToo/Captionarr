"""C20: two mixes of one dub are recognized by ear. The sound is made of noise, never of real media."""

import dataclasses
import os
import pathlib
import random
import subprocess
import tempfile
import unittest
from unittest import mock

from captionarr import sound
from captionarr.observe import Unusable, observe
from captionarr.selection import select
from captionarr.store import Store

SECONDS = 150
NOISE = "anoisesrc=r=16000:d={}:c=pink:a=0.3:seed={}"
# music, the voices of one dub, and the voices of another
MADE = [x for seed in (1, 2, 3) for x in ("-f", "lavfi", "-i", NOISE.format(SECONDS, seed))]
MIX = (
    "[1]asplit=4[m1][m2][m3][m4];[2]asplit=3[v1][v2][v3];"
    "[m1][v1]amix=normalize=0:weights='0.5 1',aformat=channel_layouts=stereo[first];"
    "[m2][v2]amix=normalize=0:weights='0.5 1',volume=0.4,adelay=705:all=1,aformat=channel_layouts=stereo[mix];"
    "[m3][3]amix=normalize=0:weights='0.5 1',aformat=channel_layouts=stereo[other];"
    "[m4]asplit=5[l][r][w][s][t];[v3]volume=0.9[c];"
    "[l][r][c][w][s][t]join=inputs=6:channel_layout=5.1:map=0.0-FL|1.0-FR|2.0-FC|3.0-LFE|4.0-BL|5.0-BR[surround]"
)


class Listening(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.video = pathlib.Path(folder.name) / "Re: made.mkv"
        run = ["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i", f"color=s=16x16:r=2:d={SECONDS}", *MADE]
        run += ["-filter_complex", MIX, "-map", "0"]
        run += [x for name in ("first", "mix", "other", "surround") for x in ("-map", f"[{name}]")]
        run += ["-c:v", "ffv1", "-c:a", "flac", "-metadata:s:a", "language=eng", f"file:{cls.video}"]
        subprocess.run(run, check=True)
        cls.seen = observe(cls.video)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = pathlib.Path(folder.name) / "state"
        self.store = Store(self.folder)
        self.addCleanup(self.store.close)
        self.source = self.store.record(self.video, self.seen).source
        self.heard = self.store.recordings(self.source)

    def settle(self, seen=None):
        return sound.settle(self.store, self.source, self.video, seen or self.seen)

    def verdicts(self):
        return [tuple(r) for r in self.store.db.execute("SELECT a, b, answer, given_by FROM verdict ORDER BY id")]

    def test_a_mix_is_alike_and_another_voice_is_not(self):
        first, mix, other = (sound.levels(self.video, self.seen, n) for n in range(3))
        self.assertGreater(sound.agreement(first, mix), sound.SAME)
        self.assertLess(sound.agreement(first, other), sound.SAME)

    def test_only_a_clear_yes_is_kept(self):
        got = self.settle()
        first, mix, other, _ = self.heard
        self.assertEqual(got.question, "performance_unknown")
        self.assertNotIn((0, 1), got.unsure)
        self.assertIn((0, 2), got.unsure)
        self.assertEqual(self.store.compare(first, mix), "same")
        self.assertEqual(self.store.compare(first, other), "unknown")
        self.assertEqual({(answer, by) for _, _, answer, by in self.verdicts()}, {("same", "sound")})
        kept = self.verdicts()
        self.settle()
        self.assertEqual(self.verdicts(), kept)

    def test_one_dub_in_two_mixes_needs_no_question(self):
        for n in (2, 3):
            self.store.answer(self.heard[0], self.heard[n], "other", "owner")
        self.store.answer(self.heard[2], self.heard[3], "other", "owner")
        got = self.settle()
        self.assertIsNone(got.question)
        self.assertEqual(got.outputs[0].positions, (0, 1))

    def test_what_follows_from_other_answers_is_not_asked_again(self):
        with mock.patch("captionarr.sound.agreement", return_value=1.0) as listened:
            self.assertEqual(self.settle().outputs[0].positions, (0, 1, 2, 3))
        self.assertEqual(listened.call_count, 3)

    def test_what_a_person_took_back_stays_a_question(self):
        self.store.answer(self.heard[0], self.heard[1], "same", "owner")
        self.store.answer(self.heard[0], self.heard[1], "unknown", "owner")
        self.settle()
        self.assertEqual(self.store.compare(self.heard[0], self.heard[1]), "unknown")

    def during(self, *answers):
        """Settles while a person answers through another connection, before the first pair is written."""
        person, waiting = Store(self.folder), list(answers)
        self.addCleanup(person.close)

        def listen(*_):
            while waiting:
                a, b, answer = waiting.pop(0)
                person.answer(self.heard[a], self.heard[b], answer, "owner")
            return 0.95

        with mock.patch("captionarr.sound.agreement", listen):
            self.settle()
        return self.store.compare(self.heard[0], self.heard[1])

    def test_an_answer_given_while_listening_wins(self):
        self.assertEqual(self.during((0, 1, "other")), "other")

    def test_an_answer_taken_back_while_listening_stays_a_question(self):
        # The other pairs stay open too, or they would join these two through a third track.
        rest = [(a, b, "unknown") for a in range(4) for b in range(a + 1, 4)]
        self.assertEqual(self.during((0, 1, "same"), *rest), "unknown")
        self.assertEqual({by for *_, by in self.verdicts()}, {"owner"})

    def test_an_answer_on_other_pairs_while_listening_decides_this_one(self):
        self.assertEqual(self.during((0, 2, "same"), (1, 2, "other")), "other")
        first = tuple(self.heard[:2])
        self.assertNotIn(first, [(a, b) for a, b, _, by in self.verdicts() if by == "sound"])

    def test_without_an_answer_the_sound_decides(self):
        self.assertEqual(self.during(), "same")

    def test_a_file_that_was_replaced_is_not_listened_to(self):
        old = dataclasses.replace(self.seen, state=(0, 0, 0, 0))
        self.assertIsNone(sound.levels(self.video, old, 0))
        self.assertIsNone(sound.levels(self.video, dataclasses.replace(self.seen, state=()), 0))
        now = self.seen.state
        with mock.patch("captionarr.sound.state", side_effect=[now, old.state]):
            self.assertIsNone(sound.levels(self.video, self.seen, 0))
        with mock.patch("captionarr.sound.state", side_effect=FileNotFoundError):
            self.assertEqual(self.settle(), select(self.store, self.source, self.seen))
        self.assertEqual(self.verdicts(), [])

    def test_a_file_that_takes_too_long_gets_no_verdict(self):
        """It is not a question about the dub either, because a person could not answer that."""
        with mock.patch("captionarr.observe.patience", return_value=0.001), self.assertRaises(Unusable) as caught:
            self.settle()
        self.assertEqual((caught.exception.reason, self.verdicts()), ("too_slow", []))

    def test_the_voices_of_surround_are_in_the_centre(self):
        with mock.patch("captionarr.sound.run", wraps=sound.run) as run:
            self.assertEqual(len(sound._levels(str(self.video), 3, 6, 0)), len(sound.BANDS))
            self.assertIn("FC", " ".join(run.call_args[0][0]))
        self.assertIsNone(sound._levels(str(self.video), 9, 2, 0))  # there is no such stream

    def test_the_file_is_only_read(self):
        before = os.stat(self.video)
        self.settle()
        self.assertEqual(os.stat(self.video).st_mtime_ns, before.st_mtime_ns)


class Agreement(unittest.TestCase):
    def setUp(self):
        self.rnd = random.Random(20)
        self.one, self.two = self.made(), self.made()

    def made(self, windows=20):
        return [[self.rnd.uniform(-60, -10) for _ in range(sound.WINDOW * windows)] for _ in sound.BANDS]

    def test_the_same_levels_louder_and_later(self):
        for late in (0, 7, 40):
            later = [[-30.0] * late + [x + 6 for x in band] for band in self.one]
            self.assertGreater(sound.agreement(self.one, later), 0.99)
            self.assertGreater(sound.agreement(later, self.one), 0.99)
        too_late = [[-30.0] * 60 + band for band in self.one]
        self.assertLess(sound.agreement(self.one, too_late), 0.2)

    def test_a_few_windows_with_another_voice_decide(self):
        cut = sound.WINDOW * 16  # music in four fifths, other people talk in the rest
        mixed = [a[:cut] + b[cut:] for a, b in zip(self.one, self.two, strict=True)]
        self.assertLess(sound.agreement(self.one, mixed), 0.2)

    def test_silence_proves_nothing(self):
        quiet = [[sound.SILENT] * len(band) for band in self.one]
        self.assertIsNone(sound.agreement(quiet, quiet))
        self.assertLess(sound.agreement(self.one, quiet), 0.2)

    def test_noise_far_below_a_voice_proves_nothing(self):
        faint = [[x / 1000 for x in band] for band in self.one]
        self.assertIsNone(sound.agreement(faint, faint))

    def test_too_little_sound_has_no_answer(self):
        self.assertIsNone(sound.agreement(self.made(8), self.made(8)))


if __name__ == "__main__":
    unittest.main()
