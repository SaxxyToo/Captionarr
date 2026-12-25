"""C36: signs and lyrics of a translated track as plain text at the top. All text is made up."""

import dataclasses
import hashlib
import json
import pathlib
import sqlite3
import subprocess
import tempfile
import unittest

from captionarr import render, signs
from captionarr import store as st
from captionarr.migrations import MIGRATIONS, SIGN_SETS
from captionarr.signs import Change, Line, Top
from tests.test_recognition import video


def event(text, style="Default", start=1.0, end=5.0):
    return f"Dialogue: 0,{render._clock(round(start * 100))},{render._clock(round(end * 100))},{style},,0,0,0,,{text}"


def track(*events):
    return "[Events]\n" + "\n".join(events)


def cue(text, start=100, end=500):
    return render.Cue(start, end, (text,), (0,))


TALK = [event(f"Some talk number {n}", start=10 + n, end=11 + n) for n in range(4)]


class Reading(unittest.TestCase):
    def found(self, *events, **how):
        got = signs.read(track(*events), **how)
        return [(x.kind, x.text, x.start, x.end) for x in got.lines], got.left

    def kinds(self, *events):
        return [(kind, text) for kind, text, *_ in self.found(*events)[0]]

    def test_dialogue_a_sign_and_a_song(self):
        lines, left = self.found(
            event("Where are we going?"), event("Bakery", "Signs"), event("The river never sleeps", "OP - English")
        )
        self.assertEqual(lines, [("lyric", "The river never sleeps", 100, 500), ("sign", "Bakery", 100, 500)])
        self.assertEqual(left, {})

    def test_the_name_of_a_style(self):
        for style in ("Sign", "Signs-Top", "SignsTop", "ep_title", "TS", "Next Ep Title"):
            self.assertEqual(self.kinds(event("Bakery", style)), [("sign", "Bakery")], style)
        for style in ("OP", "ED2", "OP1 English", "Song_EN", "Insert Song", "Lyrics"):
            self.assertEqual(self.kinds(event("The river", style)), [("lyric", "The river")], style)
        for style in ("Default", "Ed", "Op", "Main", "Signe", "Assigned", "Italics", "Edward", "Songbird"):
            self.assertEqual(self.kinds(event("Come here.", style)), [], style)

    def test_marks_in_the_text(self):
        for text in ("♪ The river ♪", r"{\k20}The {\k30}river", r"{\kf20}The river"):
            self.assertEqual(self.kinds(event(text)), [("lyric", "The river")], text)
        self.assertEqual(self.kinds(*TALK, event(r"{\blur2\pos(300,40)}Red\NBakery{old}")), [("sign", "Red Bakery")])
        self.assertEqual(self.found(event("♪"), event(r"{\pos(1,2)}")), ([], {}))  # nothing to show

    def test_a_brace_in_the_text_is_no_command(self):
        for raw, text in (
            (r"{\blur2}Room \{3\}{\bord1}", "Room {3}"), (r"\{\pos(1,2)\}", r"{\pos(1,2)}"),
            (r"a \{\k20\} b", r"a {\k20} b"),
            (r"\{\p1\} m", r"{\p1} m"),
        ):  # fmt: skip
            self.assertEqual(self.kinds(event(raw, "Signs")), [("sign", text)])
            self.assertEqual(self.kinds(*TALK, event(raw)), [])  # nor does it say what the line is

    def test_a_sign_does_not_make_the_same_words_in_dialogue_a_sign(self):
        talk = [event(text, start=n, end=n + 1) for n, text in enumerate(("Please come in", "Open", "Thank you"), 1)]
        for style in ("Signs", "Default"):
            got = signs.read(track(event(r"{\pos(20,20)}Open", style, 0, 1), *talk))
            self.assertEqual([(x.kind, x.text, x.start, x.end) for x in got.lines], [("sign", "Open", 0, 100)])
            self.assertEqual((got.dialogue, got.left), (3, {}))
        # Where a place says nothing, only the line that has one is doubtful.
        got = signs.read(track(event(r"{\pos(20,20)}Open", start=0, end=1), talk[1]))
        self.assertEqual((got.lines, got.dialogue, got.left), ((), 1, {"doubtful": 1}))

    def test_a_place_says_nothing_where_every_line_has_one(self):
        self.assertEqual(self.found(*(event(rf"{{\pos(9,9)}}Talk {n}") for n in range(4))), ([], {"doubtful": 4}))

    def test_a_line_that_is_only_at_the_top_is_counted_and_not_shown(self):
        for tag in (r"\an8", r"\a6"):
            self.assertEqual(self.found(event(f"{{{tag}}}Behind you!")), ([], {"doubtful": 1}))
        for tag in (r"\an2", r"\a10", r"\alpha80"):
            self.assertEqual(self.found(event(f"{{{tag}}}Behind you!")), ([], {}))

    def test_other_languages_and_drawings_are_left_out(self):
        lines, left = self.found(
            event("kawa wa nemuranai", "OP Romaji"), event("川は眠らない", "OP"), event("川", "Signs"),
            event("1998", "Signs"), event(r"{\p1}m 0 0 l 9 9", "Signs"),
        )  # fmt: skip
        self.assertEqual([text for _, text, *_ in lines], ["1998"])
        self.assertEqual(left, {"original_language": 3, "drawing": 1})

    def test_copies_of_a_sign_are_one(self):
        shadow = [event("Bakery", "Signs"), event(r"{\blur4}Bakery", "Signs"), event("Bakery", "Signs outline")]
        frames = [event("Moving", "Signs", 20 + n * 0.04, 20.04 + n * 0.04) for n in range(50)]
        again = event("Bakery", "Signs", 30, 31)
        self.assertEqual(
            self.found(*shadow, *frames, again)[0],
            [("sign", "Bakery", 100, 500), ("sign", "Moving", 2000, 2200), ("sign", "Bakery", 3000, 3100)],
        )

    def test_many_layers_of_one_sign_are_not_its_letters(self):
        layers = [event(rf"{{\\blur{n}}}Bakery", "Signs") for n in range(12)]
        self.assertEqual(self.found(*layers), ([("sign", "Bakery", 100, 500)], {}))

    def test_the_letters_of_a_typeset_line_are_no_signs(self):
        letters = [event(rf"{{\pos({n},5)}}{c}", "Signs") for n, c in enumerate("BAKERYSHO")]
        self.assertEqual(self.found(*letters), ([], {"pieces": 9}))
        self.assertEqual(len(self.found(*letters[:6])[0]), 6)
        apart = [event(f"Street {n}", "Signs", 2 * n, 2 * n + 1) for n in range(30)]
        self.assertEqual(len(self.found(*apart)[0]), 30)

    def test_times_count_from_the_picture(self):
        self.assertEqual(self.found(event("Bakery", "Signs"), start=0.5)[0], [("sign", "Bakery", 50, 450)])

    def test_text_is_not_in_a_printed_object(self):
        got = signs.read(track(event("Bakery", "Signs")))
        placed = signs.place(got.lines, [])
        self.assertNotIn("Bakery", repr(got) + repr(placed))


class Placing(unittest.TestCase):
    def test_signs_first_and_a_lyric_moves_down(self):
        got, changes = signs.place([Line("lyric", 50, 600, "The river"), Line("sign", 100, 500, "Bakery")], [])
        self.assertEqual(got, (Top("lyric", 50, 600, ("The river",), 1), Top("sign", 100, 500, ("Bakery",), 0)))
        self.assertEqual(changes, (Change(0, "moved", "another_line"),))

    def test_one_after_the_other_needs_no_second_row(self):
        got, changes = signs.place([Line("sign", 100, 300, "One"), Line("sign", 300, 500, "Two")], [])
        self.assertEqual(([t.row for t in got], changes), ([0, 0], ()))

    def test_a_full_top_shortens_one_end_and_then_leaves_out(self):
        full = [Line("sign", 100, 500, str(n)) for n in range(signs.ROWS)]
        for start, end, shown in ((300, 600, (500, 600)), (0, 300, (0, 100)), (50, 720, (500, 720)), (300, 599, None)):
            got, changes = signs.place([*full, Line("lyric", start, end, "River")], [])
            river = [(t.start, t.end) for t in got if t.kind == "lyric"]
            self.assertEqual(river, [shown] if shown else [])
            self.assertEqual(changes[-1], Change(4, "shortened" if shown else "left_out", "no_room"))

    def test_nothing_ever_overlaps(self):
        text = "a sign with some more words than one row can hold"
        lines = [
            Line(("sign", "lyric")[n % 2], start, start + 90 + n * 61 % 400, text[: 5 + n * 7 % 45].strip())
            for n, start in enumerate(n * 37 % 900 for n in range(80))
        ]
        got, changes = signs.place(lines, [])
        cells = [(t.start, t.end, t.row + i) for t in got for i in range(len(t.lines))]
        for n, (a, b, row) in enumerate(cells):
            self.assertTrue(0 <= row < signs.ROWS and a < b)
            self.assertFalse([1 for c, d, other in cells[:n] if other == row and a < d and c < b])
        self.assertEqual(len(got) + sum(c.what == "left_out" for c in changes), len(lines))
        self.assertEqual({c.what for c in changes}, {"moved", "shortened", "left_out"})

    def test_long_text(self):
        long = " ".join(["word"] * 30)  # 149 letters: more than two rows
        got, _ = signs.place([Line("sign", 0, 300, long)], [])
        self.assertEqual((len(got[0].lines), " ".join(got[0].lines)), (4, long))
        for text in (" ".join(["word"] * 40), "w" * 43):
            self.assertEqual(signs.place([Line("sign", 0, 300, text)], []), ((), (Change(0, "left_out", "too_long"),)))

    def test_a_lyric_that_was_heard_is_not_doubled(self):
        cues = [cue("The river never sleeps,"), cue("Something else", 2000, 2300)]
        gone = (Change(0, "left_out", "in_the_dialogue"),)
        for text in ("The river never sleeps", "the River never dreams", "The river runs deep"):
            self.assertEqual(signs.place([Line("lyric", 100, 500, text)], cues), ((), gone))
        for line in (
            Line("lyric", 100, 500, "A mountain sings alone"),
            Line("lyric", 2000, 2300, "The river never sleeps"),  # the words were earlier
            Line("lyric", 100, 500, "Something else"),  # or come later
            Line("sign", 100, 500, "The river never sleeps"),
        ):
            self.assertEqual(len(signs.place([line], cues)[0]), 1)

    def test_the_last_whole_hundredth_can_keep_a_lyric_on_screen(self):
        lyric = Line("lyric", 0, 435, "River")
        full = [Line("sign", 0, 335, str(n)) for n in range(signs.ROWS)]
        for duration, fits in ((4.34999, False), (4.35, True), (4.35001, True)):
            with self.subTest(duration=duration):
                top, changes = signs.place([*full, lyric], [], duration)
                shown = [(t.start, t.end) for t in top if t.kind == "lyric"]
                self.assertEqual(shown, [(335, 435)] if fits else [])
                self.assertEqual(changes[-1], Change(signs.ROWS, "shortened" if fits else "left_out", "no_room"))
        self.assertEqual(signs.place([lyric], [], 4.35), ((Top("lyric", 0, 435, ("River",), 0),), ()))

    def test_picture_duration_from_nonzero_start_keeps_the_last_second(self):
        full = [Line("sign", 0, 26291, str(n)) for n in range(signs.ROWS)]
        lyric = Line("lyric", 0, 26391, "River")
        for end, fits in ((263.930, False), (263.931, True), (263.932, True)):
            with self.subTest(end=end):
                top, _ = signs.place([*full, lyric], [], end - 0.021)
                shown = [(t.start, t.end) for t in top if t.kind == "lyric"]
                self.assertEqual(shown, [(26291, 26391)] if fits else [])

    def test_nothing_is_shown_outside_the_picture(self):
        lines = [Line("sign", -50, 200, "A"), Line("sign", 900, 1200, "B"), Line("sign", 1000, 1200, "C")]
        got, changes = signs.place(lines, [], duration=10)
        self.assertEqual([(t.start, t.end) for t in got], [(0, 200), (900, 1000)])
        cut = [Change(n, "shortened", "outside_the_picture") for n in (0, 1)]
        self.assertEqual(changes, (*cut, Change(2, "left_out", "outside_the_picture")))

    def test_every_change_to_one_line_is_told(self):
        full = [Line("sign", 1, 300, "A"), *(Line("sign", 0, 600, str(n)) for n in range(3))]
        lines = [*full, Line("lyric", -50, 500, "B")]
        got, changes = signs.place(lines, [], duration=10)
        self.assertIn(Top("lyric", 300, 500, ("B",), 3), got)
        self.assertEqual([c for c in changes if c.line == 4], [
            Change(4, "shortened", "outside_the_picture"), Change(4, "shortened", "no_room"),
            Change(4, "moved", "another_line")])  # fmt: skip


class Writing(unittest.TestCase):
    CUES = (render.Cue(100, 480, ("I thought you said", "they'd be open."), (0, 1)),)
    TEXT = ("The river", "Bakery {1}", r"A\B C:\new 50%} {off")
    TOP = signs.place([Line("sign", 100, 500, TEXT[1]), Line("lyric", 50, 600, TEXT[0])], CUES)[0]

    def test_the_dialogue_stays_as_it_was(self):
        self.assertEqual(signs.ass(self.CUES), render.ass(self.CUES))
        plain, both = render.ass(self.CUES).decode(), signs.ass(self.CUES, self.TOP).decode()
        self.assertEqual([x for x in both.splitlines() if x not in plain.splitlines()], [
            *signs.STYLES.splitlines(),
            "Dialogue: 1,0:00:00.50,0:00:06.00,Lyric,,0,0,90,,The river",
            r"Dialogue: 1,0:00:01.00,0:00:05.00,Sign,,0,0,40,,Bakery \{1\}",
        ])  # fmt: skip
        self.assertEqual([x for x in plain.splitlines() if x not in both.splitlines()], [])
        events = [x for x in both.splitlines() if x.startswith("Dialogue:")]
        self.assertEqual([x[10] for x in events], ["1", "0", "1"])  # by time, and dialogue first at the same moment
        self.assertEqual(signs.ass((), self.TOP).decode().count("Dialogue:"), 2)

    def test_another_look_needs_another_version(self):
        """If this fails, raise ``signs.VERSION``: otherwise finished files keep the old look, or are held."""
        lines = [Line(("sign", "lyric")[n % 2], n * 40, n * 40 + 300, "some words " * (1 + n % 5)) for n in range(20)]
        top, _ = signs.place(lines, self.CUES, 8)
        made = hashlib.sha256(signs.ass(self.CUES, top)).hexdigest()[:16]
        self.assertEqual((signs.VERSION, made), (2, "fd8f277274ca47af"))

    def test_the_way_through_ffmpeg(self):
        """What it writes for a track with styles is what is read, and it reads what we write."""
        with tempfile.TemporaryDirectory() as folder:
            made, out = pathlib.Path(folder, "made.ass"), pathlib.Path(folder, "out.ass")
            top, _ = signs.place([Line("sign", 700, 800, self.TEXT[2])], self.CUES)
            made.write_bytes(signs.ass(self.CUES, self.TOP + top))
            subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", made, out], check=True)
            got = signs.read(out.read_text(encoding="utf-8"))
        self.assertEqual(
            [(x.kind, x.start, x.end, x.text) for x in got.lines],
            [(kind, a, b, text) for (kind, a, b), text in zip(
                (("lyric", 50, 600), ("sign", 100, 500), ("sign", 700, 800)), self.TEXT, strict=True)],
        )  # fmt: skip

    def test_a_player_keeps_all_of_it_in_the_picture_and_apart(self):
        """The widest letters in every row, at two sizes, drawn by the library that players use."""
        wide = "WWMWWMWW WWMWWMWW WWMWWMWW WWMWWMWW WWMWWM"
        top, _ = signs.place([Line("sign", 0, 300, wide) for _ in range(signs.ROWS)], [])
        self.assertEqual(len(top), signs.ROWS)
        dialogue = [render.Cue(0, 300, ("I thought you said they'd be", "open today. What now?"), (0,))]
        for width, height in ((640, 480), (640, 360)):
            with tempfile.TemporaryDirectory() as folder:
                pathlib.Path(folder, "made.ass").write_bytes(signs.ass(dialogue, top))
                raw = subprocess.run(
                    ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=black:s={width}x{height}:r=25:d=2",
                     "-vf", f"ass={folder}/made.ass", "-ss", "1", "-frames:v", "1", "-pix_fmt", "gray",
                     "-f", "rawvideo", "-"], capture_output=True, check=True,
                ).stdout  # fmt: skip
            used = [y for y in range(height) if max(raw[y * width : (y + 1) * width]) > 60]
            columns = [x for x in range(width) if max(raw[x::width]) > 60]
            self.assertGreater(columns[0], 0)
            self.assertLess(columns[-1], width - 1)
            above, below = [y for y in used if y < height // 2], [y for y in used if y >= height // 2]
            self.assertGreater(above[0], 0)
            self.assertLess(above[-1], height * 0.25)
            self.assertGreater(below[0], height * 0.75)
            bands = 1 + sum(b - a > 1 for a, b in zip(above, above[1:]))
            self.assertEqual(bands, signs.ROWS)  # no row touches the next


class Keeping(unittest.TestCase):
    LINES = Line("sign", 100, 500, "Bäckerei {1}"), Line("lyric", 50, 600, "The river")
    FOUND = signs.Found(LINES, {"doubtful": 2}, 7)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = st.Store(folder.name)
        self.addCleanup(self.store.close)
        self.source, self.other = (
            self.store.record(pathlib.Path(folder.name, f"{n}.mkv"), video(picture=n, sound=n)).source for n in "ab"
        )

    def test_the_same_answer_is_stored_once_and_belongs_to_its_source(self):
        number = signs.keep(self.store, self.source, 2, self.FOUND)
        self.assertEqual(signs.keep(self.store, self.source, 2, self.FOUND), number)
        self.assertEqual(signs.kept(self.store, number, self.source), self.FOUND.lines)
        row = self.store._one("SELECT * FROM sign_set")
        self.assertEqual((row["stream"], json.loads(row["not_taken"])), (2, {"dialogue": 7, "doubtful": 2}))
        self.assertNotEqual(signs.keep(self.store, self.other, 2, self.FOUND), number)
        for wrong in ((number, self.other), (99, self.source)):
            with self.assertRaises(st.StoreError):
                signs.kept(self.store, *wrong)

    def test_what_was_read_never_changes(self):
        signs.keep(self.store, self.source, 2, self.FOUND)
        for change in ("UPDATE sign_set SET lines = '[]'", "DELETE FROM sign_set"):
            with self.subTest(change=change), self.assertRaises(sqlite3.IntegrityError):
                self.store.db.execute(change)

    def test_an_older_database_gets_the_table_and_a_step_back_leaves_a_copy(self):
        signs.keep(self.store, self.source, 2, self.FOUND)
        st.migrate(self.store.db, self.store.folder, MIGRATIONS.index(SIGN_SETS))
        self.assertEqual(self.store._all("SELECT name FROM sqlite_master WHERE name LIKE 'sign_set%'"), [])
        self.assertEqual(len(list(self.store.folder.glob("before-change-*.db"))), 1)
        st.migrate(self.store.db, self.store.folder)
        self.assertEqual(self.store._all("SELECT * FROM sign_set"), [])

    def test_the_name_of_the_look_follows_the_lines_alone(self):
        lines = self.FOUND.lines
        self.assertEqual(signs.revision(()), "")
        names = {signs.revision(x) for x in (lines, lines[:1], lines[1:], (dataclasses.replace(lines[0], end=501),))}
        self.assertEqual(len(names), 4)

    def test_the_track_with_the_most_signs_is_chosen_alone(self):
        one, two = event("Bakery", "Signs"), event("Station", "Signs") + "\n" + event("Exit", "Signs")
        self.assertEqual(signs.choose({4: one, 2: two, 3: two})[0], 2)
        self.assertEqual([x.text for x in signs.choose({4: one, 3: two})[1].lines], ["Exit", "Station"])
        self.assertIsNone(signs.choose({}))

    def test_lines_that_nothing_marks_are_counted_as_dialogue(self):
        got = signs.read("\n".join([event("Bakery", "Signs"), *TALK]))
        self.assertEqual((len(got.lines), got.dialogue, got.left), (1, len(TALK), {}))
        talk = {("dialogue", f"Some talk number {n}") for n in range(4)}
        self.assertEqual({(x.kind, x.text) for x in got.others}, talk)
        self.assertNotIn("talk", repr(got))

    def test_a_control_character_does_not_stop_the_whole_file(self):
        self.assertEqual([x.text for x in signs.read(event("Ba\x07kery", "Signs")).lines], ["Bakery"])


if __name__ == "__main__":
    unittest.main()
