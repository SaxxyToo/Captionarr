"""The script that runs inside the predecessor's container, with stand-ins for the predecessor (C04)."""

import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from tools import replay_inside as inside


class InsideTheContainer(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.given, self.out, library = root / "given", root / "out", root / "library"
        for folder in (self.given, self.out, library):
            folder.mkdir()
        for name in ("first", "other"):
            (self.given / f"{name}.mkv").write_text(name)
        for name, value in (("GIVEN", self.given), ("OUT", self.out), ("LIBRARY", library)):
            patch = mock.patch.object(inside, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def replay(self, cases, publishes=True):
        """Run ``main`` with a predecessor that publishes the words it has stored, and only then says so."""
        (self.given / "cases.json").write_text(json.dumps(cases))
        stored, deleted = {}, []

        def transcribe(video, script):
            stored[video] = script

        def merge(log):
            for video, script in stored.items():
                if publishes:
                    video.with_name(f"{video.stem}.eng.dubtitles.srt").write_text(script)
            stored.clear()
            log.append("merged")
            return 0

        def run(command, **_):
            video = Path(command[-1] + ".mkv")
            return types.SimpleNamespace(returncode=0 if inside.subtitle(video).exists() else 1)

        store = types.SimpleNamespace(kinds=lambda stem: ["words", "done"], delete=lambda stem, kind: deleted.append(kind))
        modules = {"dubtitlerr": types.ModuleType("dubtitlerr"), "dubtitlerr.core": types.SimpleNamespace(artifact_store=store)}
        with (
            mock.patch.dict(sys.modules, modules),
            mock.patch.object(sys, "path", list(sys.path)),
            mock.patch.object(inside, "transcribe", transcribe),
            mock.patch.object(inside, "merge", merge),
            mock.patch.object(inside.subprocess, "run", run),
        ):
            inside.main()
        return json.loads((self.out / "result.json").read_text()), deleted

    def test_each_change_happens_between_the_two_merges(self):
        plan = {"first": "first.mkv", "words": "old"}
        result, deleted = self.replay(
            {
                "same": plan,
                "replaced": {**plan, "replace_with": "other.mkv"},
                "again": {**plan, "replace_with": "other.mkv", "new_words": "new"},
                "gone": {**plan, "delete_subtitle": True},
                "reset": {**plan, "reset": True},
            }
        )
        first, changed, last = (result[k] for k in ("first", "changed", "last"))
        self.assertEqual(last["same"], first["same"])
        self.assertNotEqual(changed["replaced"]["input"], first["replaced"]["input"])
        self.assertEqual(last["replaced"]["installed"], first["replaced"]["installed"])
        self.assertEqual(changed["again"]["installed"], first["again"]["installed"], "not before the second merge")
        self.assertNotEqual(last["again"]["installed"], first["again"]["installed"])
        self.assertIsNone(last["gone"]["installed"])
        self.assertEqual(deleted, ["words", "done"])
        self.assertEqual(result["merge_exit"], [0, 0])

    def test_a_first_delivery_that_fails_stops_the_replay_and_keeps_the_log(self):
        with self.assertRaisesRegex(SystemExit, "first delivery"):
            self.replay({"same": {"first": "first.mkv", "words": "old"}}, publishes=False)
        self.assertEqual((self.out / "log.txt").read_text(), "merged")
        self.assertFalse((self.out / "result.json").exists())

    def test_two_delivered_subtitles_are_not_guessed_between(self):
        video = inside.place("same")
        video.parent.mkdir(parents=True)
        self.assertIsNone(inside.digest(inside.subtitle(video)))
        for ending in ("ass", "srt"):
            video.with_name(f"{video.stem}.eng.dubtitles.{ending}").write_text("x")
        with self.assertRaises(SystemExit):
            inside.subtitle(video)


if __name__ == "__main__":
    unittest.main()
