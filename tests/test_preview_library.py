"""C43: the preview of a library reads names and nothing else. All names are made up."""

import contextlib
import io
import os
import pathlib
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tools import preview_library as tool

SHOW, FILM = "The Lanterns of Sable Harbor", "Clockwork Orchard (2016)"


class Preview(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = pathlib.Path(folder.name)
        self.anime, self.films, self.names = self.top / "anime", self.top / "films", self.top / "names.txt"
        for name in (
            *(f"anime/{SHOW}/Season 1/{SHOW} - S01E{n:02}.mkv" for n in (1, 2, 3, 5)),
            f"anime/{SHOW}/Season 1/{SHOW} - S01E05 [1080p].mkv",
            f"anime/{SHOW}/Season 1/OVA 1.mkv",
            f"anime/{SHOW}/Specials/{SHOW} - S00E01.mkv",
            f"anime/{SHOW}/Extras/A Door.mkv",
            f"anime/{SHOW}/Kapitän's Door 12.mkv",
            "anime/Paper Boats/Paper Boats - 07.mkv",
            f"films/{FILM}/{FILM}.mkv",
        ):
            path = self.top / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x")
        (self.films / FILM / "movie.nfo").write_text("<movie><genre>Crime</genre></movie>")

    def run_tool(self, *more, folders=True):
        given = ["--anime", str(self.anime), "--mixed", str(self.films)] if folders else []
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = tool.main([*given, *map(str, more)])
        return code, out.getvalue(), err.getvalue()

    def test_what_it_prints(self):
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0)
        lines = [" ".join(line.split()) for line in out.splitlines()]
        self.assertRegex(lines[0], r"^11 videos in [\d.]+ seconds, 3 shows and films$")
        for line in (
            "8 understood, would be read next", "1 left out: extras, trailers and samples",
            "1 asks whether the show is anime", "1 asks which episode it is", "5 episodes", "1 specials", "1 films",
            "1 OVAs, ONAs and specials by name", "1 episodes without a season",
            "1 episodes or films with more than one file", "1 a a a a a/a a 0.a",
        ):  # fmt: skip
            self.assertIn(line, lines)

    def test_no_name_is_printed(self):
        printed = " ".join(self.run_tool("--names", self.names)[1:])
        for word in ("Lanterns", "Sable", "Kapit", "Door", "Clockwork", "Paper", "2016", str(self.top)):
            self.assertNotIn(word, printed)

    def test_the_file_with_the_names(self):
        self.run_tool("--names", self.names)
        text = self.names.read_text()
        self.assertIn(f"{SHOW}\n    Specials: 1\n    Season 1: 1 to 3, 5, OVA 1\n", text)
        self.assertIn("Paper Boats\n    No season: 7\n", text)
        self.assertIn("Kapitän's Door 12.mkv", text.split("Asks which episode it is:")[1])
        self.assertEqual(text.split("More than one file")[1].split("Left out")[0].count("S01E05"), 2)
        self.assertEqual(stat.S_IMODE(self.names.stat().st_mode), 0o600)

    def test_the_file_with_the_names_is_new_and_outside_the_library(self):
        self.names.write_text("mine")
        for place in (self.names, self.anime / "names.txt", self.top / "nowhere" / "names.txt"):
            code, out, err = self.run_tool("--names", place)
            self.assertEqual((code, out), (1, ""))
            self.assertNotIn(str(self.top), err)
        self.assertEqual((self.names.read_text(), (self.anime / "names.txt").exists()), ("mine", False))

    def test_nothing_is_opened_or_changed(self):
        def state():
            return [(p, p.stat().st_mtime_ns, p.stat().st_mode, p.stat().st_size) for p in sorted(self.top.rglob("*"))]

        opened, before = [], state()
        real = (open, os.open)

        def watch(which):
            def run(path, *a, **k):
                opened.append(str(path))
                return real[which](path, *a, **k)

            return run

        with mock.patch("builtins.open", watch(0)), mock.patch("os.open", watch(1)):
            with mock.patch("subprocess.Popen", side_effect=AssertionError("no program is needed")):
                self.assertEqual(self.run_tool()[0], 0)
                self.assertEqual([p for p in opened if str(self.top) in p], [])
                _, out, _ = self.run_tool("--nfo")
        self.assertEqual({p for p in opened if str(self.top) in p and not p.endswith(".nfo")}, set())
        self.assertIn("left out: the .nfo file names other genres", out)
        self.assertEqual(state(), before)

    def test_folders_that_cannot_be_read(self):
        real, closed = os.scandir, str(self.anime / "Paper Boats")

        def scan(path):
            if path == closed:
                raise PermissionError
            return real(path)

        with mock.patch("captionarr.library.os.scandir", scan):
            self.assertIn("1 folders within them cannot be read", self.run_tool()[1])
        code, out, err = self.run_tool("--anime", self.top / "nowhere")
        self.assertEqual((code, out, err), (1, "", "Stopped: there is no such folder\n"))
        with self.assertRaises(SystemExit):
            self.run_tool(folders=False)

    def test_a_name_that_is_not_text(self):
        folder = os.fsencode(self.anime / SHOW)
        for name in (b"A Door \xff\x1b[2J.mkv", "A Door ・ 1.mkv".encode()):
            pathlib.Path(os.fsdecode(folder + b"/" + name)).write_bytes(b"x")
        given = ["-B", tool.__file__, "--anime", str(self.anime), "--names", str(self.names)]
        for encoding in ("utf-8", "ascii"):
            environment = {**os.environ, "PYTHONIOENCODING": encoding}
            done = subprocess.run([sys.executable, *given], capture_output=True, env=environment, check=False)
            self.assertEqual((done.returncode, done.stderr), (0, b""))
            self.assertIn(b"a a a a a/a a ??[0a.a", done.stdout)
            self.assertIn(b"A Door", self.names.read_bytes())
            self.names.unlink()

    def test_shapes(self):
        for name, wanted in (
            ("Größe_2/[Ab] x's 01v2.mkv", "a_0/[a] a 0a0.a"),
            ("Ame\u0301lie.mkv", "a.a"),
            ("灯台 - 第3話.mkv", "a - a0a.a"),
        ):
            self.assertEqual(tool.shape(name), wanted)
