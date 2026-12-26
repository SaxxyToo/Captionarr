"""The program for the test of signs in #195, on made-up lines and shares counted by hand."""

import contextlib
import hashlib
import io
import json
import pathlib
import tempfile
import unittest
from unittest import mock

from captionarr import render, signs
from captionarr.signs import Line
from captionarr.store import Store
from tests import test_demonstrate_episode as demo
from tools import demonstrate_episode, study_signs
from tools.study_signs import Refused, draw, score

PRIVATE = "zyphquorl"


def lines(kind, count):
    return tuple(Line(kind, n * 100, n * 100 + 90, f"{PRIVATE} {kind} {n}") for n in range(count))


def found(sign=0, lyric=0, dialogue=0, doubtful=0):
    shown = lines("sign", sign) + lines("lyric", lyric)
    return signs.Found(shown, {}, dialogue, lines("dialogue", dialogue) + lines("doubtful", doubtful))


class Drawing(unittest.TestCase):
    def test_the_same_lines_every_time_mixed_and_without_the_answer(self):
        many = found(50, 5, 300, 21)
        sheet, key = draw(many, "A1")
        self.assertEqual((sheet, key), draw(many, "A1"))
        self.assertNotEqual(sheet, draw(many, "A2")[0])
        self.assertEqual(key["of"], {"sign": 50, "lyric": 5, "dialogue": 300, "doubtful": 21})
        self.assertEqual([key["kinds"].count(k) for k in study_signs.SAMPLE], [20, 5, 40, 20])
        self.assertGreater(sum(a != b for a, b in zip(key["kinds"], key["kinds"][1:])), 20)  # mixed
        self.assertEqual({tuple(row) for row in sheet}, {("n", "start", "end", "text", "answer")})
        for kind, row in zip(key["kinds"], sheet, strict=True):
            self.assertIn(kind, row["text"])  # the key fits the line
        self.assertEqual((len(key["second"]), len(set(key["second"]) & set(range(85)))), (9, 9))
        self.assertNotEqual(key["second"], draw(many, "A2")[1]["second"])
        self.assertEqual([len(draw(found(n), "A1")[1]["second"]) for n in (0, 1, 10, 11)], [0, 1, 1, 2])

    def test_what_is_compared_by_eye(self):
        def cue(a, b, text):
            return render.Cue(a, b, (text,), ())

        song = [Line("lyric", n * 1000, n * 1000 + 300, f"river{n} stone{n} light{n}") for n in range(4)]
        labels = [Line("sign", 200 + n * 1000, 400 + n * 1000, f"Shop {n}") for n in range(9)]
        cues = [cue(0, 300, "river0 stone0 light0!"), cue(1000, 1300, "river1 stone1 light1"), cue(8300, 8500, "Yes?")]
        top, changes = signs.place([*song, *labels], cues)
        eyes = study_signs.by_eye([*song, *labels], cues, top, changes, "A1")
        self.assertEqual(eyes, study_signs.by_eye([*song, *labels], cues, top, changes, "A1"))
        self.assertEqual([(x["text"], x["dialogue"]) for x in eyes["lyrics"]],
                         [("river0 stone0 light0", ["river0 stone0 light0!"]),
                          ("river1 stone1 light1", ["river1 stone1 light1"])])  # fmt: skip
        # The three that share time with dialogue, at the middle of that time
        self.assertEqual(sorted(p["at"] for p in eyes["pictures"]), [2.5, 12.5, 83.5])
        two = study_signs.by_eye([*song, *labels], cues[1:], *signs.place([*song, *labels], cues[1:]), "A1")
        moments = [p["at"] for p in two["pictures"]]
        self.assertEqual((sorted(moments[:2]), len(set(moments))), ([12.5, 83.5], 3))
        self.assertEqual(len(study_signs.by_eye(song[:1], [], *signs.place(song[:1], []), "A1")["pictures"]), 1)


class Scoring(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = pathlib.Path(folder.name)

    def episode(self, name, of, wrong=None, eyes=((), ()), **facts):
        """Every line gets the right answer, except the first ones of a kind that ``wrong`` names with their answer."""
        sheet, key = draw(found(**of), name)
        right, wrong = {"sign": "sign", "lyric": "sung"}, {k: list(v) for k, v in (wrong or {}).items()}
        for kind, row in zip(key["kinds"], sheet, strict=True):
            row["answer"] = wrong[kind].pop() if wrong.get(kind) else right.get(kind, "spoken")
        shown = of.get("sign", 0) + of.get("lyric", 0)
        key |= {"show": name.rstrip("0123456789"), "picture": f"{PRIVATE} picture {name}", "found": shown,
                "not_taken": {}, "changes": {}, "no_place": 0, "accepted": True,
                "dialogue_same": True} | facts  # fmt: skip
        rows = dict(zip(("lyrics", "pictures"), ([{"n": n, "answer": x} for n, x in enumerate(y)] for y in eyes)))
        key |= {"eyes": study_signs._asked(rows), "lyrics": len(eyes[0]), "pictures": len(eyes[1])}
        second = [sheet[n] for n in key["second"]]
        for part, data in (("sheet", sheet), ("second", second), ("eyes", rows), ("key", key)):
            (self.folder / f"{name}.{part}.json").write_text(json.dumps(data))
        return sheet

    def whole(self, **last):
        """Eight shows and 20 episodes without an error, and what one more episode of show A does to them."""
        for n in range(20):
            self.episode(f"{'ABCDEFGH'[n % 8]}{n}", {"sign": 10, "lyric": 10, "dialogue": 40})
        if last:
            self.episode("A99", **last)
        return score(self.folder)

    def test_each_line_counts_for_its_share_of_all_lines(self):
        # 20 of 100 signs judged, 1 spoken: 5 of 100. 40 of 400 dialogue lines, 2 signs: 20 missed. 10 lyrics all right.
        self.episode("A1", {"sign": 100, "lyric": 10, "dialogue": 400},
                     {"sign": ["spoken"], "dialogue": ["sign", "sung"]}, no_place=11)  # fmt: skip
        got = score(self.folder)
        self.assertAlmostEqual(got["over_all"]["spoken_at_the_top"], 5 / 110)
        self.assertAlmostEqual(got["over_all"]["found"], 105 / 125)
        self.assertAlmostEqual(got["over_all"]["without_a_place"], 0.1)
        self.assertEqual(got["by_show"], {"A": got["over_all"]})
        self.assertEqual((got["judged"], got["result"]), (70, "fail"))

    def test_cannot_tell_counts_in_neither_direction(self):
        self.episode("A1", {"sign": 20, "dialogue": 40}, {"sign": ["cannot tell"] * 10 + ["spoken"]})
        got = score(self.folder)
        self.assertAlmostEqual(got["over_all"]["spoken_at_the_top"], 0.1)
        self.assertEqual(got["cannot_tell"], 10)

    def test_the_limits(self):
        self.assertEqual(self.whole()["result"], "limits hold")
        few = {"sign": 10, "dialogue": 40}
        for name, last in {
            "spoken_at_the_top": {"of": few, "wrong": {"sign": ["spoken"] * 9}},
            "found": {"of": {"sign": 10, "dialogue": 4000}, "wrong": {"dialogue": ["sign"] * 2}},
            "without_a_place": {"of": few, "no_place": 30},
            "not_in_the_dialogue": {"of": few, "eyes": (["held"] * 18 + ["not held"], [])},
            "every_file_accepted": {"of": few, "accepted": False},
            "every_picture_fine": {"of": few, "eyes": ([], ["fine", "fine", "not fine"])},
        }.items():
            with self.subTest(name):
                got = self.whole(**last)
                broken = [n for n, holds in got["limits"].items() if not holds]
                self.assertEqual((got["result"], broken), ("fail", [name]))

    def test_what_was_seen_counts_and_needs_every_answer(self):
        self.episode("A1", {"sign": 5}, eyes=(["held"] * 19 + ["not held"], ["fine"] * 3))
        got = score(self.folder)
        self.assertEqual(got["by_eye"], {"lyrics": 20, "not_held": 1, "pictures": 3, "not_fine": 0})
        self.assertEqual((got["over_all"]["not_in_the_dialogue"], got["limits"]["not_in_the_dialogue"]), (0.05, True))
        path = self.folder / "A1.eyes.json"
        eyes = json.loads(path.read_text())
        for case, change in enumerate((
            {**eyes, "pictures": [{"n": 0, "answer": ""}, *eyes["pictures"][1:]]},
            {**eyes, "lyrics": eyes["lyrics"][1:]},
            {**eyes, "pictures": [{"n": n, "answer": "held"} for n in range(3)]}, {**eyes, "more": []}, [],
            {**eyes, "lyrics": ["held"] * 20}, {**eyes, "pictures": None},
            {**eyes, "lyrics": [{**eyes["lyrics"][0], "answer": ["held"]}, *eyes["lyrics"][1:]]},
        )):  # fmt: skip
            path.write_text(json.dumps(change))
            with self.subTest(case=case), self.assertRaises(Refused):
                score(self.folder)

    def test_an_episode_without_one_of_its_sheets_is_refused(self):
        for part in ("sheet", "second", "eyes"):
            self.episode("A1", {"sign": 5})
            (self.folder / f"A1.{part}.json").unlink()
            with self.subTest(part), self.assertRaises(Refused):
                score(self.folder)

    def test_a_folder_of_an_older_version_is_refused(self):
        self.episode("A1", {"sign": 5})
        path = self.folder / "A1.key.json"
        key = json.loads(path.read_text())
        for name in ("second", "eyes", "lyrics", "pictures", "dialogue_same"):
            path.write_text(json.dumps({k: v for k, v in key.items() if k != name}))
            for command in (study_signs.count, score):
                with self.subTest(name, command=command.__name__), self.assertRaisesRegex(Refused, "older version"):
                    command(self.folder)

    def test_one_bad_show_fails_although_the_whole_is_fine(self):
        for n in range(20):
            self.episode(f"{'ABCDEFGH'[n % 8]}{n}", {"sign": 100, "dialogue": 40})
        self.episode("Z1", {"sign": 5, "dialogue": 40}, {"sign": ["spoken"]})
        got = score(self.folder)
        self.assertLess(got["over_all"]["spoken_at_the_top"], study_signs.SPOKEN)
        self.assertEqual((got["result"], got["limits"]["spoken_at_the_top"]), ("fail", False))

    def test_too_little_is_no_pass(self):
        self.whole()
        for path in self.folder.glob("H*"):
            path.unlink()
        got = score(self.folder)
        self.assertEqual((got["shows"], got["result"]), (7, "too little to pass"))
        for n in range(20, 23):  # enough episodes, one show too few
            self.episode(f"A{n}", {"sign": 10, "dialogue": 40})
        self.assertEqual(score(self.folder)["result"], "too little to pass")
        self.episode("H1", {"sign": 10, "dialogue": 40})
        self.assertEqual(score(self.folder)["result"], "limits hold")
        for n in range(20, 23):
            (self.folder / f"A{n}.key.json").unlink()
        got = score(self.folder)  # enough shows, too few episodes
        self.assertEqual((got["shows"], got["episodes"], got["result"]), (8, 19, "too little to pass"))
        self.whole(of={"lyric": 1, "sign": 5, "dialogue": 40}, wrong={"lyric": ["cannot tell"]})
        got = score(self.folder)
        self.assertEqual((got["result"], got["kinds_without_an_answer"]), ("too little to pass", 1))

    def test_what_does_not_belong_together_is_refused(self):
        sheet = self.episode("A1", {"sign": 5})
        path = self.folder / "A1.sheet.json"
        for change in ({"answer": ""}, {"answer": "maybe"}, {"text": "another"}, {"start": 7}):
            path.write_text(json.dumps([{**sheet[0], **change}, *sheet[1:]]))
            with self.subTest(change), self.assertRaises(Refused) as error:
                score(self.folder)
            self.assertNotIn(PRIVATE, str(error.exception))
        path.write_text(json.dumps(sheet))
        (self.folder / "A1.second.json").write_text(json.dumps([{**sheet[0], "text": "another"}]))
        with self.assertRaises(Refused):
            score(self.folder)
        with tempfile.TemporaryDirectory() as empty, self.assertRaises(Refused):
            score(empty)

    def test_one_episode_under_many_names_is_refused(self):
        for show in "ABCDEFGH":
            self.episode(f"{show}1", {"sign": 10, "lyric": 10, "dialogue": 40})
        counted = study_signs.count(self.folder)
        episodes = {"drawn": 8, "to_judge": 480, "to_judge_again": 48}
        self.assertEqual((counted["shows"], counted["over_all"]["episodes"]), (8, episodes))
        self.assertEqual(score(self.folder)["result"], "too little to pass")
        for results in (counted, score(self.folder)):
            self.assertNotIn(PRIVATE, json.dumps(results))
        parts = "key", "sheet", "second", "eyes"
        key, sheet, second, eyes = (json.loads((self.folder / f"A1.{part}.json").read_text()) for part in parts)
        another = {"A2": key, "B2": {**key, "show": "B"}, "C2": {**key, "picture": ""}}
        another["D2"] = {name: value for name, value in key.items() if name != "picture"}
        for name, copy in another.items():
            for part, data in zip(parts, (copy, sheet, second, eyes), strict=True):
                (self.folder / f"{name}.{part}.json").write_text(json.dumps(data))
            for command in (study_signs.count, score):
                with self.subTest(name, command=command.__name__), self.assertRaises(Refused) as error:
                    command(self.folder)
                self.assertNotIn(PRIVATE, str(error.exception))
            (self.folder / f"{name}.key.json").unlink()
        # Two episodes can have the same lines
        self.episode("A2", {"sign": 10, "lyric": 10, "dialogue": 40})
        counted = study_signs.count(self.folder)
        self.assertEqual((counted["over_all"]["episodes"]["drawn"], counted["over_all"]["lines"]["sign"]), (9, 90))
        self.assertEqual(counted["by_show"]["A"]["lines"], {"sign": 20, "lyric": 20, "dialogue": 80, "doubtful": 0})
        self.assertEqual(score(self.folder)["episodes"], 9)

    def test_second_answers_must_be_for_distinct_original_events(self):
        row = self.episode("A1", {"sign": 1})[0]
        path = self.folder / "A1.second.json"
        invalid = (
            [row] * 10, [row, dict(row, answer="spoken")], [dict(row, n=False)], [dict(row, n=1)],
            [dict(row, start=row["start"] + 30)], [dict(row, end=row["end"] + 30)],
            [{k: v for k, v in row.items() if k != "start"}], [dict(row, answer="")],
            [dict(row, start=False)], [None], {},
        )
        for case, rows in enumerate(invalid):
            with self.subTest(case=case):
                path.write_text(json.dumps(rows))
                with self.assertRaises(Refused) as error:
                    score(self.folder)
                self.assertNotIn(PRIVATE, str(error.exception))

    def test_one_answer_from_the_second_judge_gives_integer_counts(self):
        row = self.episode("A1", {"sign": 1})[0]
        for answer, same in (("sign", 1), ("spoken", 0)):
            (self.folder / "A1.second.json").write_text(json.dumps([dict(row, answer=answer)]))
            counts = score(self.folder)["second_judge"]
            self.assertEqual(counts, {"lines": 1, "same": same})
            self.assertIs(type(counts["same"]), int)

    def test_the_second_judge_is_compared_and_decides_nothing(self):
        sheet = self.episode("A1", {"sign": 20})
        before = score(self.folder)
        path = self.folder / "A1.second.json"
        one, two = json.loads(path.read_text())
        path.write_text(json.dumps([{**two, "answer": "spoken"}, one]))  # in any order
        self.assertEqual(score(self.folder), before | {"second_judge": {"lines": 2, "same": 1}})
        other = next(row for row in sheet if row not in (one, two))
        for rows in ([one], [one, two, other], [one, other]):  # only the lines that were chosen, and all of them
            path.write_text(json.dumps(rows))
            with self.subTest(lines=len(rows)), self.assertRaises(Refused):
                score(self.folder)


class Pictures(unittest.TestCase):
    def test_the_moment_counts_from_the_start_of_the_picture(self):
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            demo.generate._run(  # white for one second, 20 s after a picture that starts 3 s after the sound
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=33", "-filter_complex",
                "color=black:s=64x36:r=10:d=20[a];color=white:s=64x36:r=10:d=1[b];color=black:s=64x36:r=10:d=9[c];"
                "[a][b][c]concat=n=3,setpts=PTS+3/TB[v]",
                "-map", "[v]", "-map", "0:a", "-c:v", "ffv1", "-c:a", "flac", root / "a.mkv")  # fmt: skip
            start = study_signs.observe(str(root / "a.mkv")).picture.start
            self.assertAlmostEqual(start, 3, places=1)

            def bright(at, text=()):
                cues = [render.Cue(0, 2900, text, (0,))] if text else []
                study_signs._picture(root / "a.mkv", start, at, signs.ass(cues), {360: root / "p.png"})
                gray = "-f", "rawvideo", "-pix_fmt", "gray", "-"
                raw = demo.generate._run("ffmpeg", "-v", "error", "-i", root / "p.png", *gray)
                self.assertEqual(len(raw), 640 * 360)
                return sum(raw) / len(raw)

            self.assertEqual([bright(at) > 128 for at in (0, 5, 19.5, 20.5, 21.5)], [False, False, False, True, False])
            self.assertGreater(bright(5, ("A long line of text",)), bright(5))
            with self.assertRaises(Refused):
                bright(50)


class WholeWay(unittest.TestCase):
    def test_from_an_episode_to_the_numbers(self):
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            rows = [("Signs", 1, 4, f"Bakery {PRIVATE}"), ("OP", 2, 5, "A river"), ("Default", 5, 6, r"{\an8}Perhaps")]
            demo.episode(root / "a.mkv", text=demo.styled(*rows))
            steps, out = [], io.StringIO()
            with Store(root / "state") as store:
                for _ in range(2):  # the second run finds everything done
                    steps.append([])
                    result = demonstrate_episode.run(
                        store, root / "a.mkv", demo.Listener(), lambda s, **k: steps[-1].append({"step": s, **k}),
                        signs_too=True)  # fmt: skip
                    steps[-1].append({"step": "result", "result": result})  # as its command line does

            def trace(rows):
                (root / "trace").write_text("\n".join(map(json.dumps, rows)))

            trace(steps[0])

            def command(*args):
                with (mock.patch("sys.argv", ["study_signs", *map(str, args)]), contextlib.redirect_stdout(out),
                      contextlib.redirect_stderr(out)):  # fmt: skip
                    return study_signs.main()

            made = root / "a.eng.ass"
            draws = "draw", root / "a.mkv", made, root / "trace", root / "out", "--show", "A", "--episode", "1"
            self.assertEqual(command(*draws), 0, out.getvalue())
            self.assertEqual(command(*draws), 1)  # never drawn again over answers
            key = json.loads((root / "out/A1.key.json").read_text())
            count = len(demo.lines(demo.DUB))
            self.assertEqual(key["of"], {"sign": 1, "lyric": 1, "dialogue": count, "doubtful": 1})
            self.assertEqual((key["found"], key["no_place"], key["accepted"]), (2, 0, True))
            self.assertEqual(command("count", root / "out"), 0)  # nothing is judged yet
            self.assertEqual(study_signs.count(root / "out")["over_all"], {
                "episodes": {"drawn": 1, "to_judge": count + 3, "to_judge_again": 2, "pictures": 2},
                "lines": key["of"], "not_taken": {"doubtful": 1},
                "changes": {"moved_another_line": 1}})  # fmt: skip
            sheet = json.loads((root / "out/A1.sheet.json").read_text())
            for row in sheet:
                row["answer"] = {"A river": "sung", f"Bakery {PRIVATE}": "sign"}.get(row["text"], "spoken")
            (root / "out/A1.sheet.json").write_text(json.dumps(sheet))
            self.assertEqual(command("score", root / "out"), 1)  # the other two sheets have no answers yet
            second, eyes = (json.loads((root / f"out/A1.{part}.json").read_text()) for part in ("second", "eyes"))
            self.assertEqual({(row["answer"], sheet[row["n"]]["text"] == row["text"]) for row in second}, {("", True)})
            (root / "out/A1.second.json").write_text(json.dumps([sheet[row["n"]] for row in second]))
            for row in eyes["pictures"]:
                row["answer"] = "fine"
                for height, plain in ((720, 1280), (1080, 1920)):
                    png = (root / f"out/A1.{row['n']}.{height}.png").read_bytes()
                    self.assertEqual([int.from_bytes(png[n : n + 4]) for n in (16, 20)], [plain, height])
            (root / "out/A1.eyes.json").write_text(json.dumps(eyes))
            self.assertEqual(command("score", root / "out"), 0, out.getvalue())
            self.assertIn('"found": 1.0', out.getvalue())
            for again in (("A", "2"), ("B", "1")):  # the same video under another name
                self.assertEqual(command(*draws[:5], "--show", again[0], "--episode", again[1]), 1)
            self.assertEqual(out.getvalue().count("drawn before, under another name"), 2)
            self.assertEqual(len(list((root / "out").iterdir())), 8)  # four files and two pictures at two sizes
            self.assertNotIn(key["picture"], out.getvalue() + (root / "out/A1.sheet.json").read_text())
            draws = *draws[:4], root / "more", *draws[5:]
            # A trace of another run, and a letter that says too much
            twice = [s for s in steps[0] if s["step"] == "signs"] + steps[0]
            # Another episode with as many lines of each kind
            demo.episode(root / "b.mkv", text=demo.styled(("Signs", 1, 4, "Butcher"), *rows[1:]))
            self.assertEqual(command("draw", root / "b.mkv", *draws[2:-1], "2"), 1)
            self.assertIn("another video", out.getvalue())
            old = [{k: v for k, v in s.items() if k != "read"} for s in steps[0]]
            for rows in (old, steps[1], twice):
                trace(rows)
                self.assertEqual(command(*draws[:-1], "2"), 1)
            self.assertIn("kept an earlier subtitle", out.getvalue())
            silent = [s for s in steps[0] if s["step"] != "dialogue"]
            wrong, word = root / "wrong.ass", demo.lines(demo.DUB)[0][3].split()[0].encode()
            changed = made.read_bytes().replace(b"river", b"rover")
            other_words = made.read_bytes().replace(word, b"Quite")  # the signs are where they were
            self.assertNotIn(made.read_bytes(), (changed, other_words))
            told = [{**s, "file": hashlib.sha256(changed).hexdigest()} if s["step"] == "dialogue" else s
                    for s in steps[0]]  # fmt: skip
            for rows, data, said in (
                (silent, changed, "does not say"), (steps[0], changed, "not the one of this trace"),
                (steps[0], other_words, "not the one of this trace"), (told, changed, "in another way"),
            ):  # fmt: skip
                trace(rows)
                wrong.write_bytes(data)
                before = len(out.getvalue())
                self.assertEqual(command("draw", root / "a.mkv", wrong, *draws[3:-1], "2"), 1)
                self.assertIn(said, out.getvalue()[before:])
            changed = [{**s, "same": False} if s["step"] == "dialogue" else s for s in steps[0]]
            trace(changed)
            self.assertEqual(command(*draws[:4], root / "changed", *draws[5:]), 0)
            self.assertFalse(json.loads((root / "changed/A1.key.json").read_text())["accepted"])
            left = {"left_out_no_room": 1, "left_out_too_long": 1, "left_out_in_the_dialogue": 5, "moved_no_room": 5}
            trace([{**s, **left} if s["step"] == "top" else s for s in steps[0]])
            self.assertEqual(command(*draws[:-1], "2"), 1)  # the subtitle tells of other changes
            trace([{**s, **left} if s["step"] == "top" else {**s, "result": "not_shown"} if s["step"] == "result" else s
                   for s in changed])  # fmt: skip
            self.assertEqual(command(*draws[:-1], "2"), 0)
            self.assertEqual(study_signs.count(root / "more")["over_all"]["episodes"]["other_dialogue"], 1)
            self.assertFalse(json.loads((root / "more/A2.key.json").read_text())["accepted"])
            self.assertEqual(json.loads((root / "more/A2.key.json").read_text())["no_place"], 2)
            counted = study_signs.count(root / "more")
            self.assertEqual(counted["over_all"]["changes"], {**left, "moved_another_line": 1})
            trace(steps[0])
            self.assertEqual(command(*draws[:5], "--show", "Title", "--episode", "3"), 1)
            self.assertEqual([command(name, root / "nothing") for name in ("score", "count")], [1, 1])
            for word in (PRIVATE, "river", str(root)):
                self.assertNotIn(word, out.getvalue())


if __name__ == "__main__":
    unittest.main()
