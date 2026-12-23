"""Nothing of a hidden reference reaches the copy an episode is tested with (C02).

    python3 -m unittest -v tests.test_package_inputs

Needs FFmpeg. Uses the made-up episodes of C01, whose reference has terms, a voice and times found nowhere else."""

import contextlib
import io
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tests.fixtures.episodes import generate
from tools import package_inputs as tool

ROOT = pathlib.Path(__file__).resolve().parents[1]
PICTURE, JAPANESE, ENGLISH, TRANSLATION, REFERENCE = range(5)


def remux(source, target, *before, after=()):
    base = ["ffmpeg", "-v", "error", "-nostdin", "-i", str(source), *map(str, before)]
    subprocess.run([*base, "-c", "copy", *map(str, after), str(target)], check=True)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is not installed")
class HiddenReference(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.shared = pathlib.Path(cls.temporary.name)
        cls.matrix = generate.load()
        cls.built = generate.build(cls.shared / "episodes")
        cls.planted = cls.matrix["planted_in_reference_only"]
        reference, translation = (cls.matrix["subtitles"][k]["events"] for k in ("reference-1", "translation-1"))
        times = lambda events: {generate._clock(t) for e in events for t in e[:2]}
        cls.reference_times = times(reference) - times(translation)

    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp(dir=self.shared))
        self.given, self.hidden = self.root / "run" / "input", self.root / "answers" / "withheld"

    def package(self, video, translation=TRANSLATION, reference=REFERENCE, audio=(ENGLISH,)):
        return tool.package(video, list(audio), translation, reference, self.given, self.hidden)

    def refused(self, reason, *args, **kwargs):
        with self.assertRaisesRegex(tool.Refused, reason):
            self.package(*args, **kwargs)
        self.assertFalse(self.given.exists() or self.hidden.exists())
        self.assertEqual([p for p in self.root.rglob("*") if ".making-" in p.name], [], "half a copy was left behind")

    def everything_given(self):
        """All the system under test could read: names, raw bytes, and each stream and tag after decoding."""
        parts = []
        for path in self.given.rglob("*"):
            parts.append(path.name)
            parts.append(path.read_bytes().decode("latin-1"))
        video = self.given / "episode.mkv"
        info = tool.probe(video)
        parts.append(json.dumps(info))
        for s in info["streams"]:
            if s["codec_type"] == "subtitle":
                parts.append(
                    generate._run(
                        "ffmpeg", "-v", "error", "-i", video, "-map", f"0:{s['index']}", "-f", "ass", "-"
                    ).decode()
                )
        return "\n".join(parts)

    def assert_clean(self):
        given = self.everything_given()
        for term in [*self.planted, "English Dub"]:
            self.assertNotIn(term.casefold(), given.casefold())
        for time in self.reference_times:
            self.assertNotIn(time, given)

    # --- what must not get through

    def test_planted_term_voice_and_times_are_nowhere_in_the_copy(self):
        for case in ("stereo", "surround"):
            with self.subTest(case):
                self.setUp()
                source = self.built[case]["video"]
                decoded = str(tool.lines(source, REFERENCE))
                for sign in [*self.planted, *self.reference_times]:
                    self.assertIn(sign, decoded, "the episode itself must have it, or this proves nothing")
                self.package(source)
                self.assert_clean()

    def test_a_second_copy_of_the_captions_under_another_title_is_left_out(self):
        video = self.root / "episode.mkv"
        remux(self.built["stereo"]["video"], video, "-map", 0, "-map", "0:4", "-metadata:s:5", "title=Full Subtitles")
        self.package(video)
        self.assert_clean()

    def test_naming_that_copy_as_the_translation_is_refused(self):
        video = self.root / "episode.mkv"
        remux(self.built["stereo"]["video"], video, "-map", 0, "-map", "0:4", "-metadata:s:5", "title=Full Subtitles")
        self.refused("repeats the reference", video, translation=5)

    def test_captions_mixed_into_the_translation_are_refused(self):
        both = self.matrix["subtitles"]["translation-1"]["events"] + self.matrix["subtitles"]["reference-1"]["events"]
        (self.root / "both.ass").write_text(generate.ass(sorted(both)), encoding="utf-8")
        video = self.root / "episode.mkv"
        remux(self.built["stereo"]["video"], video, "-i", self.root / "both.ass", "-map", 0, "-map", "1:0")
        self.refused("repeats the reference", video, translation=5)

    def test_captions_with_other_line_breaks_are_refused(self):
        """No whole line is the same any more, but the wording is."""
        said = " ".join(e[3].replace("\\N", " ") for e in self.matrix["subtitles"]["reference-1"]["events"]).split()
        cut = [[float(n), n + 0.9, "", " ".join(said[n * 5 + 2 : n * 5 + 7])] for n in range(5)]
        (self.root / "cut.ass").write_text(generate.ass(cut), encoding="utf-8")
        video = self.root / "episode.mkv"
        remux(self.built["stereo"]["video"], video, "-i", self.root / "cut.ass", "-map", 0, "-map", "1:0")
        self.assertLess(tool.copied_lines(tool.lines(video, 5), tool.lines(video, REFERENCE)), tool.LINES_LIMIT)
        self.refused("repeats the reference", video, translation=5)

    def test_titles_chapters_attachments_and_files_beside_it_stay_behind(self):
        term = self.planted[0]
        (self.root / "chapters.txt").write_text(
            f";FFMETADATA1\ntitle={term}\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=5000\ntitle={term}\n",
            encoding="utf-8",
        )
        (self.root / "font.ttf").write_text(term, encoding="utf-8")
        video = self.root / "episode.mkv"
        attach = (
            "-attach",
            self.root / "font.ttf",
            "-metadata:s:t",
            "mimetype=font/ttf",
            "-metadata:s:3",
            f"title={term}",
        )
        remux(
            self.built["stereo"]["video"],
            video,
            "-i",
            self.root / "chapters.txt",
            "-map",
            0,
            "-map_metadata",
            1,
            after=attach,
        )
        (self.root / "episode.eng.ass").write_text(term, encoding="utf-8")
        self.assertIn(term, json.dumps(tool.probe(video)))
        self.package(video)
        self.assert_clean()

    def test_captions_inside_the_picture_are_refused(self):
        real = tool.probe

        def with_captions(video):
            info = real(video)
            info["streams"][0]["closed_captions"] = 1
            return info

        with mock.patch.object(tool, "probe", with_captions):
            self.refused("inside the picture", self.built["stereo"]["video"])

    def test_a_leak_through_a_title_is_noticed_in_the_finished_copy(self):
        """The last check must work on its own, whatever the step before it did."""
        self.package(self.built["stereo"]["video"])
        video = self.given / "episode.mkv"
        remux(video, self.root / "leaky.mkv", "-map", 0, "-metadata:s:2", f"title={self.planted[0]}")
        shutil.move(self.root / "leaky.mkv", video)
        source = self.built["stereo"]["video"]
        expected = json.loads((self.given / "manifest.json").read_text())["streams"]
        with self.assertRaisesRegex(tool.Refused, "only the reference has"):
            tool.verify(self.given, expected, tool.lines(source, REFERENCE), [tool.lines(source, TRANSLATION)])

    # --- what must still work

    def test_the_scorer_reads_the_reference_afterwards(self):
        self.package(self.built["stereo"]["video"])
        text = tool.reference_for(self.given, self.hidden).read_text(encoding="utf-8")
        for term in self.planted:
            self.assertIn(term, text)

    def test_a_reference_of_another_episode_or_a_changed_one_is_refused(self):
        self.package(self.built["stereo"]["video"])
        other = self.root / "other"
        tool.package(self.built["surround"]["video"], [ENGLISH], TRANSLATION, REFERENCE, other / "in", other / "out")
        with self.assertRaisesRegex(tool.Refused, "another input"):
            tool.reference_for(self.given, other / "out")
        with open(self.hidden / "reference.ass", "a", encoding="utf-8") as f:
            f.write("\n")
        with self.assertRaisesRegex(tool.Refused, "changed"):
            tool.reference_for(self.given, self.hidden)

    def test_without_a_translation_no_subtitle_is_given_at_all(self):
        manifest = self.package(self.built["stereo"]["video"], translation=None)
        self.assertEqual(manifest["condition"], "audio_only")
        self.assertEqual(
            [s["codec_type"] for s in tool.probe(self.given / "episode.mkv")["streams"]], ["video", "audio"]
        )
        self.assert_clean()
        self.assertNotIn("lamp", self.everything_given())

    def test_the_dub_and_the_translation_arrive_unchanged(self):
        source = self.built["surround"]["video"]
        self.package(source)
        copy = self.given / "episode.mkv"
        self.assertEqual(generate.heard_words(copy, 0), generate.heard_words(source, 1))
        self.assertEqual(tool.lines(copy, 2), tool.lines(source, TRANSLATION))

    def test_an_episode_that_does_not_start_at_zero_keeps_its_times(self):
        video = self.root / "episode.mkv"
        remux(self.built["stereo"]["video"], video, "-map", 0, "-output_ts_offset", "2.5")
        self.package(video)
        self.assertEqual(tool.lines(self.given / "episode.mkv", 2), tool.lines(video, TRANSLATION))
        self.assertEqual(tool.lines(video, TRANSLATION)[0][0], "0:00:03.50")
        self.assertIn("0:00:03.50", tool.reference_for(self.given, self.hidden).read_text(encoding="utf-8"))

    def test_an_ordinary_word_in_the_reference_is_no_leak(self):
        events = [[1.0, 3.0, "s1", "Which language, duration, video and episode index was that? Lavf matroska."]]
        (self.root / "plain.ass").write_text(generate.ass(events), encoding="utf-8")
        video = self.root / "episode.mkv"
        remux(self.built["stereo"]["video"], video, "-i", self.root / "plain.ass", "-map", 0, "-map", "1:0")
        self.package(video, reference=5)

    def test_the_episode_is_only_read(self):
        source = self.built["stereo"]["video"]
        before = source.read_bytes(), source.stat().st_mtime_ns, sorted(source.parent.iterdir())
        self.package(source)
        self.assertEqual((source.read_bytes(), source.stat().st_mtime_ns, sorted(source.parent.iterdir())), before)

    # --- what is refused

    def test_half_an_episode_is_refused(self):
        self.refused("shorter than it claims", self.built["video-cut-off"]["video"])

    def test_wrong_streams_are_refused(self):
        source = self.built["stereo"]["video"]
        self.refused("named twice", source, translation=REFERENCE)
        self.refused("named twice", source, audio=(ENGLISH, ENGLISH))
        self.refused("audio stream is not", source, audio=(TRANSLATION,))
        self.refused("reference stream is not", source, reference=JAPANESE)
        self.refused("translation stream is not", source, translation=99)
        self.refused("at least one audio", source, audio=())

    def test_the_folders_must_be_new_and_apart(self):
        source = self.built["stereo"]["video"]
        with self.assertRaisesRegex(tool.Refused, "apart"):
            tool.package(source, [ENGLISH], TRANSLATION, REFERENCE, self.given, self.given / "answers")
        self.given.mkdir(parents=True)
        (self.given / "mine.txt").write_text("keep")
        with self.assertRaisesRegex(tool.Refused, "must be new"):
            self.package(source)
        self.assertEqual((self.given / "mine.txt").read_text(), "keep")

    def test_the_command_says_why_without_paths_or_subtitle_text(self):
        command = [sys.executable, "tools/package_inputs.py", str(self.built["stereo"]["video"]), "--audio", "2"]
        command += [
            "--translation",
            "4",
            "--reference",
            "4",
            "--input",
            str(self.given),
            "--withheld",
            str(self.hidden),
        ]
        done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (2, "", "refused: a stream is named twice\n"))
        broken = self.root / "secret-name.mkv"
        broken.write_text("not a video")
        errors = io.StringIO()
        argv = [
            "x",
            str(broken),
            "--audio",
            "2",
            "--reference",
            "4",
            "--input",
            str(self.given),
            "--withheld",
            str(self.hidden),
        ]
        with mock.patch.object(sys, "argv", argv), contextlib.redirect_stderr(errors):
            self.assertEqual(tool.main(), 2)
        self.assertNotIn("secret-name", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
