"""Black-box tests for the caption shifter. Every cue here is invented."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools/shift_cues.py"

HEAD = """[Script Info]
Title: A test
ScriptType: v4.00+

[V4+ Styles]
Format: Name, Fontname, Fontsize
Style: Dialogue,Arial,52

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def caption(text, start="0:00:01.00", end="0:00:03.00", style="Dialogue"):
    return f"Dialogue: 0,{start},{end},{style},,0,0,0,,{text}\n"


class ShiftTest(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.dir = Path(self.work.name)

    def build(self, *lines):
        path = self.dir / "in.ass"
        path.write_text(HEAD + "".join(lines), encoding="utf-8")
        return path

    def run_tool(self, *args):
        return subprocess.run(
            [sys.executable, str(TOOL), *args], cwd=self.dir, text=True, capture_output=True, check=False
        )

    def lines(self, name="out.ass"):
        return (self.dir / name).read_text(encoding="utf-8").splitlines()

    def test_a_cue_moves_by_the_amount_asked_for(self):
        self.build(caption("hello"))
        said = self.run_tool("in.ass", "--by", "300", "--out", "out.ass")
        self.assertEqual(said.returncode, 0, said.stderr)
        self.assertIn("0:00:01.30,0:00:03.30", self.lines()[10])
        self.assertIn("moved 1 cues by 300 ms", said.stdout)

    def test_nothing_but_the_two_times_changes(self):
        self.build(caption("hello, there"), caption("again", "0:00:04.00", "0:00:05.50"))
        before = (self.dir / "in.ass").read_text(encoding="utf-8").splitlines()
        self.run_tool("in.ass", "--by", "500", "--out", "out.ass")
        after = self.lines()
        self.assertEqual(len(before), len(after))
        for one, other in zip(before, after):
            if one.startswith("Dialogue:"):
                self.assertEqual(one.split(",", 3)[3], other.split(",", 3)[3])  # style, name, margins, text
            else:
                self.assertEqual(one, other)  # a header line is written back untouched

    def test_a_cue_with_commas_in_its_text_keeps_them(self):
        self.build(caption("one, two, three"))
        self.run_tool("in.ass", "--by", "-1000", "--out", "out.ass")
        self.assertTrue(self.lines()[10].endswith(",one, two, three"))

    def test_moving_earlier_is_allowed(self):
        self.build(caption("hello"))
        said = self.run_tool("in.ass", "--by", "-600", "--out", "out.ass")
        self.assertEqual(said.returncode, 0, said.stderr)
        self.assertIn("0:00:00.40,0:00:02.40", self.lines()[10])

    def test_a_shift_before_zero_is_refused_unless_clamped(self):
        self.build(caption("hello"))
        said = self.run_tool("in.ass", "--by", "-2000", "--out", "out.ass")
        self.assertEqual(said.returncode, 1)
        self.assertIn("before zero", said.stderr)
        self.assertFalse((self.dir / "out.ass").exists())
        clamped = self.run_tool("in.ass", "--by", "-2000", "--out", "out2.ass", "--clamp")
        self.assertEqual(clamped.returncode, 0, clamped.stderr)
        self.assertIn("0:00:00.00,0:00:01.00", self.lines("out2.ass")[10])
        self.assertIn("1 held at zero", clamped.stdout)

    def test_an_amount_that_is_not_a_centisecond_is_refused(self):
        self.build(caption("hello"))
        said = self.run_tool("in.ass", "--by", "5", "--out", "out.ass")
        self.assertEqual(said.returncode, 1)
        self.assertIn("multiple of 10", said.stderr)

    def test_a_file_that_is_not_a_subtitle_is_refused(self):
        path = self.dir / "in.ass"
        path.write_text("just some text\n", encoding="utf-8")
        said = self.run_tool("in.ass", "--by", "300", "--out", "out.ass")
        self.assertEqual(said.returncode, 1)
        self.assertIn("[Events]", said.stderr)

    def test_a_refusal_never_echoes_what_was_in_the_file(self):
        # a misordered Format can put dialogue into the clock field, so a refusal must not quote it
        self.build("Dialogue: 0,CANARY_NOT_A_CLOCK,0:00:03.00,Dialogue,,0,0,0,,hello\n")
        said = self.run_tool("in.ass", "--by", "300", "--out", "out.ass")
        self.assertEqual(said.returncode, 1)
        self.assertIn("refused", said.stderr)
        self.assertNotIn("CANARY", said.stdout)
        self.assertNotIn("CANARY", said.stderr)

    def test_a_successful_run_does_not_name_the_file(self):
        # the name of a caption file can identify a show; only counts and a digest go to output
        self.build(caption("hello"))
        said = self.run_tool("in.ass", "--by", "300", "--out", "out.ass")
        self.assertEqual(said.returncode, 0, said.stderr)
        self.assertNotIn("out.ass", said.stdout)
        self.assertNotIn("in.ass", said.stdout)
        self.assertIn("sha256", said.stdout)

    def test_a_hard_linked_output_is_replaced_rather_than_written_through(self):
        # a seeded caption may be hard linked; writing in place would change the other name's file too
        source = self.build(caption("hello"))
        seeded = self.dir / "seeded.ass"
        seeded.hardlink_to(source)
        said = self.run_tool("in.ass", "--by", "300", "--out", "seeded.ass")
        self.assertEqual(said.returncode, 0, said.stderr)
        self.assertIn("0:00:01.00", source.read_text(encoding="utf-8"))
        self.assertIn("0:00:01.30", seeded.read_text(encoding="utf-8"))

    def test_a_crlf_file_stays_crlf(self):
        source = self.dir / "in.ass"
        source.write_bytes((HEAD + caption("hello")).replace("\n", "\r\n").encode("utf-8"))
        said = self.run_tool("in.ass", "--by", "300", "--out", "out.ass")
        self.assertEqual(said.returncode, 0, said.stderr)
        written = (self.dir / "out.ass").read_bytes()
        self.assertIn(b"\r\n", written)
        self.assertNotIn(b"\x00", written)
        self.assertEqual(written.count(b"\r\n"), written.count(b"\n"))

    def test_an_input_named_like_the_old_staging_file_survives(self):
        # the staging name used to be fixed, so an input with that name was written over and then renamed away
        path = self.dir / ".result.ass.writing"
        path.write_text(HEAD + caption("hello"), encoding="utf-8")
        said = self.run_tool(".result.ass.writing", "--by", "300", "--out", "result.ass")
        self.assertEqual(said.returncode, 0, said.stderr)
        self.assertIn("0:00:01.00", path.read_text(encoding="utf-8"))
        self.assertIn("0:00:01.30", (self.dir / "result.ass").read_text(encoding="utf-8"))

    def test_a_stranger_at_the_old_staging_name_is_untouched(self):
        sentinel = self.dir / ".out.ass.writing"
        sentinel.write_text("not ours\n", encoding="utf-8")
        self.build(caption("hello"))
        said = self.run_tool("in.ass", "--by", "300", "--out", "out.ass")
        self.assertEqual(said.returncode, 0, said.stderr)
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "not ours\n")

    def test_the_input_is_never_overwritten(self):
        self.build(caption("hello"))
        said = self.run_tool("in.ass", "--by", "300", "--out", "in.ass")
        self.assertEqual(said.returncode, 1)
        self.assertIn("would be the input", said.stderr)

    def test_without_an_output_name_a_new_file_is_made(self):
        self.build(caption("hello"))
        said = self.run_tool("in.ass", "--by", "300")
        self.assertEqual(said.returncode, 0, said.stderr)
        self.assertTrue((self.dir / "in.shifted.ass").exists())


if __name__ == "__main__":
    unittest.main()
