"""The made-up episodes are what ``matrix.json`` says they are (C01).

    python3 -m unittest -v tests.test_episode_fixtures

Needs FFmpeg. Everything is built in a temporary folder and measured from the finished files."""

import copy
import getpass
import pathlib
import shutil
import socket
import tempfile
import unittest

from tests.fixtures.episodes import generate

TOLERANCE = 0.001  # seconds


def observe(files: dict, matrix: dict, original: list[dict]) -> str:
    """The reason a case stands for, worked out from its files alone.

    This only proves that the cases can be told apart and that each one is labelled correctly. How Captionarr decides,
    and what it calls the reasons, is C05."""
    claimed, present = generate.lengths(files["video"])
    if present < claimed - 1:
        return "incomplete-video"
    found = generate.evidence(files["video"])
    audio = [s for s in found if s["kind"] == "audio"]
    if not audio:
        return "no-audio"
    if not any(s["language"] == "eng" for s in audio):
        return "no-english-audio"
    if files["record"] is None:
        return "new"
    if found != original:
        return "different-performance"
    if not files["sidecar"].exists():
        return "delivery-missing"
    if generate.sha256(files["sidecar"].read_bytes()) != files["record"]["sha256"]:
        return "changed-outside"
    return "delivery-unfinished" if files["partial"].exists() else "current"


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is not installed")
class EpisodeFixtures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.root = pathlib.Path(cls.temporary.name)
        cls.matrix = generate.load()
        cls.cases = {c["id"]: c for c in cls.matrix["cases"]}
        cls.one = generate.build(cls.root / "one")
        cls.two = generate.build(cls.root / "elsewhere" / "two")

    def script(self, source, language="eng"):
        audio = self.matrix["sources"][source]["audio"]
        n = next(i for i, a in enumerate(audio) if a["language"] == language)
        return n, self.matrix["scripts"][audio[n]["script"]]

    def assert_words(self, video, source, language="eng", matrix=None):
        n, _ = self.script(source, language)
        matrix = matrix or self.matrix
        words = matrix["scripts"][matrix["sources"][source]["audio"][n]["script"]]
        heard = generate.heard_words(video, n)
        self.assertEqual([w[2] for w in heard], list(range(len(words))), "a word is missing, extra or out of order")
        for got, want in zip(heard, words):
            self.assertAlmostEqual(got[0], want[0], delta=TOLERANCE)
            self.assertAlmostEqual(got[1], want[1], delta=TOLERANCE)

    def test_two_copies_in_different_folders_give_the_same_evidence(self):
        for name in self.cases:
            if self.cases[name].get("keep_bytes"):
                continue
            with self.subTest(name):
                a, b = self.one[name]["video"], self.two[name]["video"]
                self.assertNotEqual(a, b)
                self.assertEqual(generate.evidence(a), generate.evidence(b))
                self.assertEqual(self.one[name]["record"], self.two[name]["record"])

    def test_every_word_is_heard_where_the_script_puts_it(self):
        for name in ("stereo", "surround", "no-translation", "changed-cut"):
            with self.subTest(name):
                self.assert_words(self.one[name]["video"], self.cases[name]["source"])
        self.assert_words(self.one["stereo"]["video"], "stereo", "jpn")

    def test_a_word_in_the_wrong_place_is_noticed(self):
        wrong = copy.deepcopy(self.matrix)
        wrong["scripts"]["dub-1"][3][0] += 0.05
        with self.assertRaises(AssertionError):
            self.assert_words(self.one["stereo"]["video"], "stereo", matrix=wrong)
        del wrong["scripts"]["dub-1"][5]
        with self.assertRaises(AssertionError):
            self.assert_words(self.one["stereo"]["video"], "stereo", matrix=wrong)

    def test_every_case_is_labelled_with_what_its_files_show(self):
        original = generate.evidence(self.one["stereo"]["video"])
        for name, case in self.cases.items():
            with self.subTest(name):
                self.assertEqual(observe(self.one[name], self.matrix, original), case["expect"]["reason"])

    def test_the_streams_are_the_ones_listed(self):
        for name, case in self.cases.items():
            if case.get("keep_bytes"):
                continue
            with self.subTest(name):
                source, found = self.matrix["sources"][case["source"]], generate.streams(self.one[name]["video"])
                self.assertEqual(
                    [(s["language"], s["channels"]) for s in found if s["kind"] == "audio"],
                    [(a["language"], a["channels"]) for a in source["audio"]],
                )
                self.assertEqual(
                    [s["title"] for s in found if s["kind"] == "subtitle"],
                    [self.matrix["subtitles"][k]["title"] for k in source["subtitles"]],
                )

    def test_uppercase_extension_and_hardlink_change_nothing_in_the_evidence(self):
        plain = generate.evidence(self.one["stereo"]["video"])
        self.assertEqual(self.one["uppercase-extension"]["video"].suffix, ".MKV")
        self.assertEqual(generate.evidence(self.one["uppercase-extension"]["video"]), plain)
        linked = self.one["hardlink"]
        self.assertTrue(linked["video"].samefile(linked["link"]))
        self.assertEqual(linked["video"].stat().st_nlink, 2)
        self.assertEqual(generate.evidence(linked["link"]), plain)

    def test_surround_has_the_same_words_in_other_audio(self):
        stereo, surround = (self.one[n]["video"] for n in ("stereo", "surround"))
        self.assertEqual(generate.heard_words(stereo, 1), generate.heard_words(surround, 1))
        self.assertNotEqual(generate.evidence(stereo)[2]["sha256"], generate.evidence(surround)[2]["sha256"])

    def test_the_changed_cut_has_the_same_name_and_length_but_other_words(self):
        old, new = self.one["delivered"], self.one["changed-cut"]
        self.assertEqual(old["video"].name, new["video"].name)
        self.assertEqual(old["record"], new["record"])
        self.assertEqual(old["sidecar"].read_bytes(), new["sidecar"].read_bytes())
        self.assertNotEqual(generate.heard_words(old["video"], 1), generate.heard_words(new["video"], 1))
        before, after = generate.evidence(old["video"]), generate.evidence(new["video"])
        self.assertEqual(before[1], after[1], "the Japanese audio is the same, so one matching stream proves nothing")
        self.assertNotEqual(before[2], after[2])

    def test_a_half_copied_video_is_shorter_than_it_claims(self):
        claimed, present = generate.lengths(self.one["video-cut-off"]["video"])
        self.assertAlmostEqual(claimed, self.matrix["duration"], delta=0.1)
        self.assertLess(present, claimed - 1)
        claimed, present = generate.lengths(self.one["stereo"]["video"])
        self.assertAlmostEqual(present, claimed, delta=0.1)

    def test_the_silent_interval_is_silent(self):
        a, b = self.cases["silent-interval"]["silence"]
        for start, end, _ in generate.heard_words(self.one["silent-interval"]["video"], 1):
            self.assertTrue(end <= a + TOLERANCE or start >= b - TOLERANCE)

    def test_an_interrupted_write_leaves_the_earlier_subtitle_whole(self):
        files = self.one["write-interrupted"]
        whole, partial = files["sidecar"].read_bytes(), files["partial"].read_bytes()
        self.assertEqual(generate.sha256(whole), files["record"]["sha256"])
        self.assertLess(len(partial), len(whole))

    def test_planted_terms_are_in_the_reference_track_only(self):
        stripped = copy.deepcopy(self.matrix)
        del stripped["planted_in_reference_only"], stripped["subtitles"]["reference-1"]
        reference = str(self.matrix["subtitles"]["reference-1"])
        for term in self.matrix["planted_in_reference_only"]:
            self.assertIn(term, reference)
            self.assertNotIn(term, str(stripped))

    def test_the_files_hold_nothing_about_this_computer(self):
        private = {str(self.root), socket.gethostname(), getpass.getuser()}
        for name, files in self.one.items():
            for path in files["video"].parent.rglob("*"):
                if path.is_file():
                    data = path.read_bytes()
                    for text in private:
                        if len(text) > 3:
                            self.assertNotIn(text.encode(), data, name)

    def test_a_folder_with_files_in_it_is_never_used(self):
        folder = self.root / "used"
        folder.mkdir()
        (folder / "keep.txt").write_text("keep")
        with self.assertRaises(FileExistsError):
            generate.build(folder)
        self.assertEqual([p.name for p in folder.iterdir()], ["keep.txt"])


if __name__ == "__main__":
    unittest.main()
