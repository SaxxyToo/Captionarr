"""M2's exit test: one made-up episode from import to playback, again, and after another cut took its place.

    python3 -m unittest -v tests.test_demonstrate_episode

Tones stand for words, and a stand-in for the speech model names them. Everything else is the real thing."""

import array
import contextlib
import io
import json
import os
import pathlib
import shutil
import tempfile
import unittest
from unittest import mock

from captionarr import exports, jobs, publish, recognition, render, speech
from captionarr.recognition import Request, Word
from captionarr.store import Store
from tests.fixtures.episodes import generate
from tools import demonstrate_episode as tool

SECRET = "zyphquorl"
SECONDS, RATE = 60, 16000


def script(word, count=128, late=1.0):
    """Sentences of eight words, each as long as a tone."""
    out, at = [], late
    for n in range(count):
        out.append((round(at, 2), round(at + 0.2, 2), f"{word}{n}" + ("." if n % 8 == 7 else "")))
        at += 0.35 + (0.55 if n % 8 == 7 else 0)
    return out


DUB, OTHER = script(SECRET), script("another", late=1.6)


def lines(words):
    return [[part[0][0], part[-1][1], "", " ".join(w[2] for w in part)] for part in
            (words[n : n + 8] for n in range(0, len(words), 8))]  # fmt: skip


def episode(path, words=DUB, text=None, picture="navy", fps=24):
    with tempfile.TemporaryDirectory() as folder:
        work = pathlib.Path(folder)
        generate._write_audio(work / "dub.wav", words, 2, RATE, SECONDS)
        args = ["-f", "lavfi", "-i", f"color=c={picture}:s=320x180:r={fps}:d={SECONDS}", "-i", work / "dub.wav"]
        maps = ["-map", "0:v", "-map", "1:a", "-metadata:s:a:0", "language=eng"]
        if text:
            (work / "text.ass").write_text(generate.ass(lines(text)), encoding="utf-8")
            args += ["-i", work / "text.ass"]
            maps += ["-map", "2:s", "-metadata:s:s:0", "language=eng", "-metadata:s:s:0", f"title={SECRET}"]
        made = work / "made.mkv"
        generate._run("ffmpeg", "-v", "error", "-nostdin", *args, *maps, "-c:v", "ffv1", "-c:a", "flac", made)
        shutil.copyfile(made, path)


class Killed(BaseException):
    """Stops the program at once, as far as it can tell."""


class Listener:
    """Names the tones in order. ``broken`` stops it, like a model that runs out of memory."""

    def __init__(self, words=DUB, broken=False):
        self.words, self.broken, self.heard = words, broken, 0

    def request(self):
        return Request("tones 1", "made-up", "1", "en", f"Names: {SECRET}", {}, {"beam": 5})

    def hear(self, samples):
        if self.broken:
            raise RuntimeError(f"private: {SECRET}")
        self.heard += 1
        values, step, found, start = array.array("h", samples), speech.RATE // 100, [], None
        for n, on in enumerate([*(max(map(abs, values[k : k + step])) > 1000 for k in range(0, len(values), step)), 0]):
            if on and start is None:
                start = n
            elif not on and start is not None:
                found.append((start / 100, n / 100))
                start = None
        assert len(found) == len(self.words), len(found)
        return [Word(" " + w[2], a, b, 0.9) for (a, b), w in zip(found, self.words, strict=True)]


class Demonstration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.made = pathlib.Path(folder.name)
        episode(cls.made / "plain.mkv")
        episode(cls.made / "translated.mkv", text=script("meaning"))
        episode(cls.made / "captioned.mkv", text=DUB)
        episode(cls.made / "cut.mkv", OTHER, picture="maroon")

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = pathlib.Path(folder.name)
        self.folder = self.root / "demo"
        self.listener, self.steps = Listener(), []

    def go(self, name="plain", listener=None, videos=False, **changes):
        """One run of the tool on a copy, with what it printed kept for the test on private text."""
        self.steps, sample = [], pathlib.Path(tool._copy(self.made / f"{name}.mkv", self.folder))
        self.video, self.subtitle = sample, sample.with_suffix(".eng.ass")
        self.embedded = self.folder / "with-subtitles" / "episode.eng.mkv"

        def trace(step, **found):
            self.steps.append((step, json.loads(json.dumps(found))))

        with Store(self.folder / "state") as store:
            result = tool.run(store, sample, listener or self.listener, trace,
                              videos=self.embedded.parent if videos else None, **changes)  # fmt: skip
        self.assertNotIn(SECRET, repr(self.steps))
        self.assertNotIn(str(self.root), repr(self.steps))
        return result

    def of(self, step):
        return [found for name, found in self.steps if name == step]

    def installed(self):
        return [(found["current"], found["reason"]) for found in self.of("installed")]

    def work(self, output="subtitle"):
        return [p["work"] for p in self.of("plan") if p["output"] == output]

    def test_an_episode_without_a_translation_from_import_to_playback(self):
        before = (self.made / "plain.mkv").read_bytes()
        self.assertEqual(self.go(videos=True), "done")
        self.assertEqual(self.work(), ["decode", "correct", "render", "skip"])
        self.assertEqual(self.work("video"), ["correct", "render", "skip"])  # the speech is there already
        self.assertEqual(self.of("playback"), [{"drawn": True, "clean_before": True}])
        self.assertEqual(self.installed(), [(True, "current")] * 2)
        self.assertEqual(self.listener.heard, 1)
        text = self.subtitle.read_text("utf-8")
        self.assertEqual(text.count(SECRET), len(DUB))
        inside = generate._run("ffmpeg", "-v", "error", "-i", self.embedded, "-map", "0:s:0", "-f", "ass", "-")
        self.assertEqual(inside.decode().count(SECRET), len(DUB))
        self.assertEqual((self.made / "plain.mkv").read_bytes(), before)
        self.assertEqual(self.video.read_bytes(), before)

    def test_a_translation_changes_nothing_and_captions_of_the_dub_are_respected(self):
        self.assertEqual(self.go("translated"), "done")
        self.assertEqual(self.of("captions"), [{"verdicts": ["different"], "result": "process", "reason": "no_captions"}])
        with_translation = self.subtitle.read_bytes()
        self.folder = self.root / "plain"
        self.assertEqual(self.go(), "done")
        self.assertEqual(self.subtitle.read_bytes(), with_translation)
        self.folder = self.root / "captioned"
        self.assertEqual(self.go("captioned"), "official_captions")
        self.assertFalse(self.subtitle.exists())

    def test_a_repeat_hears_nothing_and_writes_nothing(self):
        for name in ("plain", "translated"):
            with self.subTest(name):
                self.folder, first = self.root / name, Listener()
                self.assertEqual(self.go(name, first, videos=True), "done")
                files = [self.subtitle, self.embedded]
                before = [(f.stat().st_ino, f.stat().st_mtime_ns) for f in files]
                again = Listener(broken=True)
                with mock.patch.object(speech, "_decode", side_effect=AssertionError):
                    self.assertEqual(self.go(name, again, videos=True), "done")
                self.assertEqual((self.work(), self.work("video")), (["skip"], ["skip"]))
                self.assertEqual([(f.stat().st_ino, f.stat().st_mtime_ns) for f in files], before)

    def test_picture_rate_sets_the_gap_unless_layout_is_explicit(self):
        episode(self.made / "fast.mkv", fps=30)
        with mock.patch.object(render, "cues", wraps=render.cues) as cues:
            self.assertEqual(self.go("fast"), "done")
            self.assertEqual(cues.call_args.args[1].frames(2), 7)
            override = render.Layout(fps=25)
            self.assertEqual(self.go("fast", listener=Listener(broken=True), layout=override), "done")
            self.assertEqual(cues.call_args.args[1], override)

    def test_a_new_layout_uses_the_old_words(self):
        self.go()
        before = self.subtitle.read_bytes()
        with mock.patch.object(speech, "_decode", side_effect=AssertionError):
            self.assertEqual(self.go(listener=Listener(broken=True), layout=render.Layout(width=16)), "done")
        self.assertEqual(self.work(), ["render", "skip"])
        self.assertTrue(self.subtitle.read_bytes() != before)

    def test_silence_is_only_skipped_when_the_layout_asks_for_it(self):
        self.go()
        before = self.subtitle.read_bytes()
        with mock.patch.object(speech, "silence_of", side_effect=lambda store, n: [0.1] * len(recognition.words_of(store, n))):
            self.assertEqual(self.go(listener=Listener(broken=True)), "done")
            self.assertEqual((self.work(), self.subtitle.read_bytes()), (["skip"], before))
            layout = render.Layout(skip_silence=True)
            self.assertEqual(self.go(listener=Listener(broken=True), layout=layout), "done")
        self.assertEqual(self.work(), ["render", "skip"])
        self.assertNotEqual(self.subtitle.read_bytes(), before)

    def test_a_lost_subtitle_is_restored_and_a_changed_one_is_left_alone(self):
        self.go()
        before = self.subtitle.read_bytes()
        self.subtitle.unlink()
        self.assertEqual(self.go(listener=Listener(broken=True)), "done")
        self.assertEqual((self.work(), self.subtitle.read_bytes()), (["restore", "skip"], before))
        self.subtitle.write_bytes(before + b"; mine\n")
        self.assertNotEqual(self.go(), "done")
        self.assertEqual(self.subtitle.read_bytes(), before + b"; mine\n")

    def test_after_a_new_cut_a_failure_keeps_the_old_file_and_never_counts_it(self):
        self.go(videos=True)
        old = self.subtitle.read_bytes(), self.embedded.read_bytes()
        self.assertEqual(self.go("cut", Listener(OTHER, broken=True), videos=True), "RuntimeError")
        self.assertEqual(self.of("plan"), [
            {"output": "subtitle", "work": "decode", "reason": "source_changed", "visible": "incompatible"}])  # fmt: skip
        self.assertEqual(self.installed(), [(False, "revision_changed")] * 2)
        self.assertEqual((self.of("publish"), self.of("playback")), ([], []))
        self.assertEqual((self.subtitle.read_bytes(), self.embedded.read_bytes()), old)
        # The same again with a model that works. The failed job does not stand in the way.
        self.assertEqual(self.go("cut", Listener(OTHER), videos=True), "done")
        self.assertEqual(self.installed(), [(True, "current")] * 2)
        self.assertNotIn(SECRET.encode(), self.subtitle.read_bytes())
        self.assertNotIn(SECRET.encode(), self.embedded.read_bytes())

    def test_a_write_that_fails_keeps_the_file_that_was_there(self):
        self.go()
        before = self.subtitle.read_bytes()
        with mock.patch.object(publish, "_replace", side_effect=OSError(f"private: {SECRET}")):
            self.assertNotEqual(self.go("cut", Listener(OTHER)), "done")
        self.assertEqual(self.subtitle.read_bytes(), before)
        self.assertFalse(self.of("installed")[0]["current"])
        self.assertEqual(self.go("cut", Listener(OTHER)), "done")

    def test_a_write_that_nobody_could_settle_stops_the_next_one(self):
        self.go()
        before, tried = self.subtitle.read_bytes(), {"layout": render.Layout(width=16)}
        with mock.patch.object(publish, "_replace", side_effect=Killed), self.assertRaises(Killed):
            self.go(**tried)
        self.subtitle.write_bytes(b"; somebody was here meanwhile\n")
        self.assertEqual(self.go(**tried), "captions_doubtful")  # a text that is not ours is a question first
        self.subtitle.write_bytes(before)  # our own bytes again, and still nobody knows what happened
        self.assertEqual(self.go(**tried), "interrupted")
        self.assertEqual((self.work(), self.subtitle.read_bytes()), (["recover"], before))

    def test_a_subtitle_that_a_player_does_not_draw_is_a_failure(self):
        with mock.patch.object(tool, "_frame", return_value="the same picture"):
            self.assertEqual(self.go(), "not_shown")

    def test_a_worker_that_was_killed_does_not_block_the_next_run(self):
        with mock.patch.object(Listener, "hear", side_effect=Killed), self.assertRaises(Killed):
            self.go()
        self.assertEqual(self.go(), "another_worker")  # its claim is still good
        with mock.patch.object(jobs.time, "time", return_value=jobs.time.time() + tool.LEASE + 1):
            self.assertEqual(self.go(), "done")

    def test_what_cannot_be_right_stops_before_the_publisher(self):
        self.assertEqual(self.go(listener=mock.Mock(request=Listener().request, hear=lambda _: [])), "coverage")
        self.assertFalse(self.subtitle.exists())
        self.assertEqual(self.installed(), [(False, "nothing")])

    def test_the_folder_and_the_video_are_never_mixed_up(self):
        self.folder.mkdir()
        (self.folder / "mine.txt").write_text("mine")
        with self.assertRaisesRegex(tool.Held, "folder_not_empty"):
            tool._copy(self.made / "plain.mkv", self.folder)
        with self.assertRaisesRegex(tool.Held, "video_inside_folder"):
            tool._copy(self.made / "plain.mkv", self.made)

    def test_the_command_prints_no_text_and_no_path(self):
        out = io.StringIO()
        args = ["demonstrate", str(self.made / "plain.mkv"), str(self.folder), "--model", str(self.root)]
        with (mock.patch("captionarr.whisper.Whisper", side_effect=RuntimeError(SECRET)),
              mock.patch("sys.argv", args), contextlib.redirect_stdout(out)):  # fmt: skip
            self.assertEqual(tool.main(), 1)
        self.assertEqual(json.loads(out.getvalue())["result"], "RuntimeError")
        self.assertNotIn(SECRET, out.getvalue())


class Connections(unittest.TestCase):
    def test_nothing_delivered_and_nothing_heard_are_no_answer(self):
        with tempfile.TemporaryDirectory() as folder, Store(folder) as store:
            self.assertIsNone(exports.published(store, os.path.join(folder, "a.eng.ass")))


if __name__ == "__main__":
    unittest.main()
