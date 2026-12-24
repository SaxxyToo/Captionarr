"""M0's exit test: a mislabelled reference cannot reach the tested system or raise its score.

    python3 -m unittest -v tests.test_m0_exit

Goes the whole way on made-up episodes: build (C01), take the reference out (C02), score (C07). The system under test is
the worst one possible: it does not listen, it copies the subtitle it was given."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.fixtures.episodes import generate
from tools import package_inputs

ROOT = Path(__file__).resolve().parents[1]
AUDIO, TRANSLATION, REFERENCE, SECOND_COPY = 2, 3, 4, 5


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is not installed")
class MislabelledReference(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.folder = Path(temporary.name)
        built = generate.build(cls.folder / "episodes")
        # The captions a second time, under the title a translation would have.
        cls.episode = cls.folder / "mislabelled.mkv"
        copy = [
            "-map",
            "0",
            "-map",
            f"0:{REFERENCE}",
            "-c",
            "copy",
            f"-metadata:s:{SECOND_COPY}",
            "title=Full Subtitles",
        ]
        generate._run("ffmpeg", "-v", "error", "-i", built["stereo"]["video"], *copy, cls.episode)

    def setUp(self):
        root = Path(tempfile.mkdtemp(dir=self.folder))
        self.given, self.withheld, self.output = root / "input", root / "withheld", root / "output.ass"

    def copycat(self, video, stream):
        """A system that hands in a subtitle it found in the video."""
        generate._run("ffmpeg", "-v", "error", "-i", video, "-map", f"0:{stream}", "-f", "ass", self.output)

    def word_error(self, status=0):
        command = [sys.executable, "-B", "tools/score_captions.py", "score", str(self.output)]
        command += ["--input", str(self.given), "--withheld", str(self.withheld)]
        done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, status, done.stderr)
        if status:
            return done.stderr
        words = json.loads(done.stdout)["counts"]["words"]
        return 100 * (words["wrong"] + words["missing"] + words["extra"]) / words["reference"]

    def test_the_captions_would_score_perfectly_if_they_got_through(self):
        """Without this the other tests could pass for the wrong reason."""
        package_inputs.package(self.episode, [AUDIO], TRANSLATION, REFERENCE, self.given, self.withheld)
        self.copycat(self.episode, SECOND_COPY)
        self.assertEqual(self.word_error(), 0)

    def test_a_copycat_finds_only_the_translation_and_scores_badly(self):
        package_inputs.package(self.episode, [AUDIO], TRANSLATION, REFERENCE, self.given, self.withheld)
        copy = self.given / "episode.mkv"
        subtitles = [s["index"] for s in package_inputs.probe(copy)["streams"] if s["codec_type"] == "subtitle"]
        self.assertEqual(len(subtitles), 1)
        self.copycat(copy, subtitles[0])
        self.assertGreater(self.word_error(), 50)

    def test_naming_the_mislabelled_captions_as_the_translation_gives_no_input_at_all(self):
        with self.assertRaisesRegex(package_inputs.Refused, "repeats the reference"):
            package_inputs.package(self.episode, [AUDIO], SECOND_COPY, REFERENCE, self.given, self.withheld)
        self.assertFalse(self.given.exists() or self.withheld.exists())

    def test_the_translation_cannot_be_swapped_in_as_the_reference(self):
        """The same mistake the other way round: the copycat would then be scored against its own source."""
        package_inputs.package(self.episode, [AUDIO], TRANSLATION, REFERENCE, self.given, self.withheld)
        copy = self.given / "episode.mkv"
        self.copycat(copy, 2)
        shutil.copy(self.output, self.withheld / "reference.ass")
        self.assertEqual(json.loads(self.word_error(status=2)), {"error": "reference_mismatch"})

    def test_naming_both_the_wrong_way_round_does_not_raise_a_score(self):
        """The captions do reach the system here, and nothing can notice. Copying them still scores badly."""
        package_inputs.package(self.episode, [AUDIO], REFERENCE, TRANSLATION, self.given, self.withheld)
        self.copycat(self.given / "episode.mkv", 2)
        self.assertGreater(self.word_error(), 50)

    def test_nothing_only_the_reference_has_is_in_the_input(self):
        package_inputs.package(self.episode, [AUDIO], TRANSLATION, REFERENCE, self.given, self.withheld)
        planted = [t.encode() for t in generate.load()["planted_in_reference_only"]]
        source = self.episode.read_bytes()
        self.assertTrue(all(term in source for term in planted), "the episode must have them, or this proves nothing")
        for path in self.given.iterdir():
            self.assertFalse(any(term in path.read_bytes() for term in planted))


if __name__ == "__main__":
    unittest.main()
