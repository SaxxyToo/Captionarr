"""The two programs for the test of names in #187, on made-up names and errors counted by hand."""

import copy
import json
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from captionarr import render
from captionarr.recognition import Word
from captionarr.repair import Reading
from tests.fixtures.episodes import generate
from tools import package_inputs, score_captions, study_names
from tools.score_captions import InvalidInput, align, check_names
from tools.study_names import check_errors, count_errors, eligible_shows, judge, make_terms, order_terms, words_of

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools/study_names.py"


def terms(*titles, small=()):
    return make_terms(titles, set(small))



class Corrections(unittest.TestCase):
    SENT = ("Orrin Vale", "The Kessa")

    def found(self, first, second, sent=SENT):
        return study_names.corrections(first.split(), second.split(), sent)

    def test_a_name_replaces_what_was_misheard(self):
        self.assertEqual(self.found("ask Orange now", "ask Orrin now"), [(1, 1, "Orrin")])
        self.assertEqual(self.found("ask or in Vale's crew", "ask Orrin Vale's crew"), [(1, 2, "Orrin")])
        self.assertEqual(self.found("ask orangeville, now", "ask Orrin Vale, now"), [(1, 1, "Orrin Vale,")])

    def test_nothing_is_added_and_nothing_taken_away(self):
        self.assertEqual(self.found("we go now", "we go Orrin now"), [])
        self.assertEqual(self.found("we go", "we go Orrin Vale Kessa Orrin Vale Kessa"), [])
        self.assertEqual(self.found("we see Orrin now", "we see now"), [])

    def test_other_differences_stay_as_heard_first(self):
        self.assertEqual(self.found("ask him now", "ask them now"), [])
        self.assertEqual(self.found("ask a man now", "ask the man now"), [])  # "the" alone is no name
        self.assertEqual(self.found("orrin's ship", "Orrin ship"), [])  # the same word to this rule

    def test_the_limits_of_length(self):
        self.assertEqual(self.found("x a1 a2 a3 a4 y", "x Orrin y"), [(1, 4, "Orrin")])
        self.assertEqual(self.found("x a1 a2 a3 a4 a5 y", "x Orrin y"), [])
        self.assertEqual(self.found("x a1 y", "x Orrin b1 y"), [(1, 1, "Orrin b1")])
        self.assertEqual(self.found("x a1 y", "x Orrin b1 b2 y"), [])

    def test_the_renderer_takes_them_as_readings_and_keeps_the_heard_time(self):
        first = [Word("ask", 0.0, 0.4), Word("or", 0.5, 0.7), Word("in", 0.7, 1.0), Word("now", 1.1, 1.4)]
        got = study_names.corrections([w.text for w in first], ["ask", "Orrin", "now"], self.SENT)
        shown = render.shown(first, readings=[Reading(*one) for one in got])
        self.assertEqual([(w.text, w.start, w.end) for w in shown][1], ("Orrin", 0.5, 1.0))

    def test_any_number_of_words_stays_inside_the_heard_stretch(self):
        first = [Word("ask", 0.0, 0.4), Word("a", 0.5, 0.7), Word("b", 0.8, 1.0), Word("now", 1.1, 1.4)]
        for text in ("Orrin", "Orrin Vale", "Orrin of Vale"):
            got = study_names.corrections([w.text for w in first], ["ask", *text.split(), "now"], self.SENT)
            shown = render.shown(first, readings=[Reading(*one) for one in got])
            with self.subTest(text):
                self.assertEqual(" ".join(w.text for w in shown), f"ask {text} now")
                self.assertEqual((shown[1].start, shown[-2].end), (0.5, 1.0))
                times = [t for w in shown for t in (w.start, w.end)]
                self.assertEqual(times, sorted(times))

    def test_the_known_faults_of_the_frozen_rule(self):
        self.assertEqual([study_names.plain(w) for w in ("José", "O'Shea", "O’Shea")], ["jos", "ohea", "ohea"])
        self.assertEqual(self.found("ask him", "ask Jos", ("José",)), [(1, 1, "Jos")])

    def test_no_names_and_no_words(self):
        self.assertEqual(self.found("ask Orange", "ask Orrin", ()), [])
        self.assertEqual(self.found("", "Orrin"), [])


class Terms(unittest.TestCase):
    def test_a_title_gives_the_whole_name_and_its_parts(self):
        got, count = terms("Orrin Vale (captain)", "Kessa_Bo", "L")
        self.assertEqual(set(got), {"Orrin Vale", "Orrin", "Vale", "Kessa Bo", "Kessa", "L"})  # "Bo" is too short
        self.assertEqual(got["Kessa Bo"], "Kessa Bo")
        self.assertEqual(count, {"titles_used": 3, "single_words_dropped": 0, "terms": 6})

    def test_titles_that_are_no_names_are_left_out(self):
        no_names = ("Unit 7", "Orrin/Kessa", "Chapter: Orrin", "List of captains", "Lists of ships", "", "(none)", "?!")
        for title in no_names:
            with self.subTest(title):
                got, count = terms(title)
                self.assertEqual((got, count["titles_left_out"]), ({}, 1))
        self.assertIn("Orrin", terms("Orrin (Season 2)")[0])  # the digit is in the qualifier
        self.assertIn("Listen", terms("Listen")[0])

    def test_an_ordinary_word_goes_and_the_whole_name_stays(self):
        small = study_names.small_words(words_of(["We hope the baron's in. HOPE", "Baron Hope"]))
        got, count = make_terms(["Hope", "Hope Vale", "The Baron", "Orrin von Vale"], small)
        self.assertEqual(set(got), {"Hope Vale", "Vale", "The Baron", "Orrin von Vale", "Orrin"})
        self.assertEqual(count["single_words_dropped"], 3)  # Hope, The and Baron, each once

    def test_spellings_that_the_scorer_reads_alike_are_one_term(self):
        same = (("Mira Vale", "Mira-Vale"), ("Mira", "Mira's"), ("Mira", "Ｍｉｒａ"))
        for pair in same:
            with self.subTest(pair):
                with self.assertRaisesRegex(InvalidInput, "invalid_names"):
                    check_names({name: [] for name in pair})
                got, back = terms(*pair)[0], terms(*reversed(pair))[0]
                self.assertEqual(got, back)
                self.assertEqual(len(check_names({name: [] for name in got.values()})), len(got))
                self.assertIn(pair[0], got.values())
        self.assertEqual(terms("Orrin Vale", "Kessa Vale")[1]["terms"], 5)

    def test_the_most_frequent_name_goes_first_and_an_episode_keeps_the_order(self):
        found, _ = terms("Orrin Vale", "Kessa", "Aldo", "Never")
        episodes = {
            "a": words_of(["Orrin Vale! Orrin Vale's here.", "Kessa, Aldo."]),
            "b": words_of(["Kessa and Orrin.", "KESSA"]),
            "c": words_of(["Nobody."]),
        }
        show, each = order_terms(found, episodes)
        # The longest name counts, so "Vale" never occurs. Equal counts go by title. Capitals must match.
        self.assertEqual(show, ["Kessa", "Orrin Vale", "Aldo", "Orrin"])
        self.assertEqual(each, {"a": ["Kessa", "Orrin Vale", "Aldo"], "b": ["Kessa", "Orrin"], "c": []})


class OtherWords(unittest.TestCase):
    NAMES = {"Mira Vale": [], "Mira": [], "Vale": [], "Orrin": []}

    def errors(self, reference, arm, names=None):
        return count_errors(words_of([reference]), words_of([arm]), check_names(names or self.NAMES))

    def test_one_name_fixed_and_one_word_broken_is_seen(self):
        reference = "Orrin saw the old red boat"
        before = self.errors(reference, "Oren saw the old red boat")
        after = self.errors(reference, "Orrin saw the cold red boat")
        self.assertEqual((before["wrong"], after["wrong"]), (1, 1))  # the word error is the same
        self.assertEqual((before["other_wrong"], after["other_wrong"]), (0, 1))

    def test_a_listed_name_in_place_of_a_word_is_an_error_in_that_word(self):
        got = self.errors("We saw them today", "We saw Orrin today")
        self.assertEqual((got["wrong"], got["other_wrong"], got["inserted_at_a_name"]), (1, 1, 0))

    def test_only_added_names_and_words_inside_a_name_are_exempt(self):
        got = self.errors("We saw Mira Vale today", "We saw Mira uh Vale today")
        self.assertEqual((got["extra"], got["other_extra"], got["inserted_at_a_name"]), (1, 0, 2))
        got = self.errors("We saw Mira Vale today", "We saw Mira today")
        self.assertEqual((got["missing"], got["other_missing"], got["inserted_at_a_name"]), (1, 0, 1))
        got = self.errors("We left", "We left Orrin um")
        self.assertEqual((got["extra"], got["other_extra"], got["inserted_at_a_name"]), (2, 1, 0))
        got = self.errors("We left the boat", "We the boat")
        self.assertEqual((got["missing"], got["other_missing"]), (1, 1))

    def test_the_errors_are_those_of_the_scorer(self):
        draw, some = random.Random(4), "Mira Vale Orrin saw the boat uh".split()
        for _ in range(300):
            ref, arm = (words_of([" ".join(draw.choices(some, k=draw.randint(1, 9)))]) for _ in range(2))
            got = count_errors(ref, arm, check_names(self.NAMES))
            pairs = align([w.text for w in ref], [w.text for w in arm])
            wrong = sum(None not in p and ref[p[0]].text != arm[p[1]].text for p in pairs)
            gone, extra = sum(j is None for _, j in pairs), sum(i is None for i, _ in pairs)
            self.assertEqual((got["wrong"], got["missing"], got["extra"]), (wrong, gone, extra))
            names = sum(size for _, size, _ in score_captions.find_names(ref, check_names(self.NAMES)))
            arms = {"baseline": got, "candidate": got}
            check_errors({"words": len(ref), "other_words": len(ref) - names, **arms})


def study(shows=8, **change):
    """Shows with two episodes of 1000 words, 100 of them in names. The candidate fixes five names in each."""
    none = dict.fromkeys(("wrong", "missing", "extra", "other_wrong", "other_missing", "other_extra"), 10)
    none["inserted_at_a_name"] = 0
    out = []
    for n in range(shows * 2):
        place = {"franchise": f"f{n // 2}", "show": f"s{n // 2}", "source": f"e{n}"}
        counts = {"occurrences": 100, "fixed": 5, "broken": 0, "kept_right": 95, "kept_wrong": 0, "net": 5}
        counts |= {"inserted_baseline": 0, "inserted_candidate": 0}
        out.append((place, counts, {"words": 1000, "other_words": 900, "baseline": none, "candidate": dict(none)}))
    return copy.deepcopy(out)


def answer(episodes, missing=0):
    names = score_captions.pool_names([(p, c) for p, c, _ in episodes], study_names.MAX_SHOW_NAME_LOSS)
    return judge(names | {"episodes_missing": missing}, [(p, e) for p, _, e in episodes])


class Decision(unittest.TestCase):
    def failed(self, got):
        self.assertFalse(got["passes"])
        return [name for name, holds in got["conditions"].items() if not holds]

    def test_a_clear_gain_passes(self):
        got = answer(study())
        self.assertTrue(got["passes"], got["conditions"])
        self.assertEqual(got["word_error"], {"rise_pp": 0, "rise_95": [0, 0]})
        self.assertEqual(got["errors"]["baseline"]["wrong"], 160)

    def test_too_few_shows_or_a_missing_episode_do_not_pass(self):
        for got in (answer(study(7)), answer(study(), missing=1)):
            self.assertEqual(self.failed(got), [])

    def test_each_limit_is_exact(self):
        for kind, base, limit, name in (
            ("wrong", "words", 2, "word_error"),
            ("other_extra", "other_words", 2, "errors_in_other_words"),
        ):
            for more, holds in ((limit, True), (limit + 1, False)):
                episodes = study()
                for _, _, e in episodes:
                    e[base] = 1000
                    e["candidate"][kind] += more
                self.assertEqual(answer(episodes)["conditions"][name], holds, (kind, more))

    def test_an_interval_that_ends_too_high_does_not_pass(self):
        episodes = study()
        for _, _, e in episodes[:4]:  # two shows of eight are 1.0 worse, the others a little better
            e["candidate"]["extra"] += 10
        for _, _, e in episodes[4:]:
            e["candidate"]["wrong"] -= 1
        got = answer(episodes)
        self.assertLessEqual(got["word_error"]["rise_pp"], 0.2)
        self.assertGreater(got["word_error"]["rise_95"][1], 0.5)
        self.assertEqual(self.failed(got), ["word_error"])

    def test_one_show_that_gets_worse_stops_it(self):
        episodes = study()
        for more, holds in ((10, True), (11, False)):
            for _, _, e in episodes[:2]:
                e["candidate"]["extra"] = 10 + more
            self.assertEqual(answer(episodes)["conditions"]["no_show_worse_on_words"], holds)
        episodes = study()
        for _, c, _ in episodes[:2]:
            c.update(fixed=0, broken=5, kept_right=90, kept_wrong=5, net=-5)
        self.assertEqual(self.failed(answer(episodes)), ["no_show_loses_names"])

    def test_added_names_may_be_half_of_the_gain(self):
        for more, before, holds in ((40, 0, True), (41, 0, False), (45, 5, True), (0, 30, True)):
            episodes = study()  # together 80 names more are right
            episodes[0][1].update(inserted_candidate=more, inserted_baseline=before)
            self.assertEqual(answer(episodes)["conditions"]["inserted_names"], holds, (more, before))

    def test_a_gain_that_may_be_chance_does_not_pass(self):
        episodes = study()
        for _, c, _ in episodes[:14]:
            c.update(fixed=0, kept_right=100, net=0)
        self.assertEqual(self.failed(answer(episodes)), ["names_improve"])

    def test_counts_that_cannot_be_are_refused(self):
        good = study(1)[0][2]
        check_errors(good)
        arm = good["baseline"]
        for bad in (
            None,
            good | {"other_words": 1001},
            good | {"words": True},
            good | {"baseline": arm | {"wrong": -1}},
            good | {"baseline": arm | {"other_wrong": 11}},
            good | {"baseline": arm | {"missing": 991}},
            good | {"candidate": {"wrong": 1}},
        ):
            with self.assertRaisesRegex(InvalidInput, "not_a_word_comparison"):
                check_errors(bad)

    def test_a_show_needs_two_episodes_with_enough_names(self):
        place = lambda show, source: {"franchise": f"f{show // 2}", "show": f"s{show}", "source": source}
        full = [(place(n, f"{n}-{k}"), 20) for n in range(8) for k in range(2)]
        got = eligible_shows(full)
        self.assertEqual((got["shows_in"], got["franchises_in"], got["starts"]), (8, 4, True))
        got = eligible_shows([(full[0][0], 19), *full[1:]])
        self.assertEqual((got["shows_in"], got["starts"], got["shows"][0]["in"]), (7, False, False))
        got = eligible_shows([(place(0, "0-1"), 20), *full[1:]])  # two dubs of one episode
        self.assertEqual(got["shows"][0], {"show": 1, "full_episodes": 1, "in": False})


def cards(*rows):
    """An ASS file of ``(start, end, text)`` in hundredths of a second."""
    clock = lambda t: f"0:{t // 6000:02}:{t // 100 % 60:02}.{t % 100:02}"
    lines = "".join(f"Dialogue: 0,{clock(a)},{clock(b)},Default,,0,0,0,,{text}\n" for a, b, text in rows)
    form = "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    return ("[Script Info]\nScriptType: v4.00+\n\n[Events]\n" + form + lines).encode()


class Times(unittest.TestCase):
    REFERENCE = ((100, 200, "Orrin"), (300, 400, "lantern"), (500, 600, "harbour"))

    def test_a_better_spelling_at_the_same_times_changes_nothing(self):
        heard = ((140, 240, "Orin"), (300, 400, "lantern"), (500, 600, "harbour"))
        better = ((140, 240, "Orrin"), *heard[1:])
        got = study_names.compare_times(*(cards(*rows) for rows in (self.REFERENCE, heard, better)))
        for kind in ("starts", "ends"):
            self.assertEqual(
                got[kind],
                {"boundaries": 2, "near_baseline": 2, "near_candidate": 2, "lost": 0, "new": 1, "new_near": 0},
            )
        raw = score_captions.score(cards(*better), cards(*self.REFERENCE))["agreement"]
        self.assertEqual((raw["starts_near"], raw["starts"]), (2, 3))  # what the scorer alone would have said

    def test_a_lost_boundary_is_a_miss(self):
        heard = self.REFERENCE
        joined = ((100, 400, "Orrin lantern"), heard[2])
        got = study_names.compare_times(*(cards(*rows) for rows in (self.REFERENCE, heard, joined)))
        self.assertEqual(
            got["starts"],
            {"boundaries": 3, "near_baseline": 3, "near_candidate": 2, "lost": 1, "new": 0, "new_near": 0},
        )
        self.assertEqual((got["ends"]["near_candidate"], got["ends"]["lost"]), (2, 1))

    def test_losing_one_of_two_near_boundaries(self):
        heard = (self.REFERENCE[0], self.REFERENCE[1])
        other = (heard[0], (300, 400, "lantana"))
        got = study_names.compare_times(*(cards(*rows) for rows in (self.REFERENCE, heard, other)))
        for kind in ("starts", "ends"):
            self.assertEqual([got[kind][k] for k in ("boundaries", "near_baseline", "near_candidate")], [2, 2, 1])

    def test_both_arms_get_the_offset_of_the_baseline(self):
        move = lambda by: [(a + by, b + by, text) for a, b, text in self.REFERENCE]
        got = study_names.compare_times(cards(*self.REFERENCE), cards(*move(60)), cards(*move(0)))
        self.assertEqual((got["offset_ms"], got["starts"]["near_baseline"], got["starts"]["near_candidate"]), (600, 3, 0))
        got = study_names.compare_times(cards(*self.REFERENCE), cards(*move(0)), cards(*move(60)))
        self.assertEqual((got["offset_ms"], got["starts"]["near_baseline"], got["starts"]["near_candidate"]), (0, 3, 0))

    def test_a_card_is_fast_above_20_characters_a_second(self):
        slow, fast = ((100, 200, "x" * 20),), ((100, 200, "x" * 21),)
        got = study_names.compare_times(*(cards(*rows) for rows in (self.REFERENCE, slow, fast)))
        self.assertEqual((got["baseline"], got["candidate"]), ({"cards": 1, "fast": 0}, {"cards": 1, "fast": 1}))
        self.assertEqual(got["starts"]["boundaries"], 0)


def corrected(episodes=8, shows=2, names=25, **change):
    """Equal episodes in which 5 of 25 names are fixed and nothing else changes. ``change`` holds for show 0 alone."""
    out = []
    for n in range(episodes * shows):
        show = n % shows
        at = lambda key, value, show=show: change.get(key, value) if show == 0 else value
        state = {"fixed": at("fixed", 5), "broken": at("broken", 0), "kept_right": 10}
        state["kept_wrong"] = names - sum(state.values())
        counts = {"occurrences": names, **state, "net": state["fixed"] - state["broken"]}
        counts |= {"inserted_baseline": 1, "inserted_candidate": 1 + at("added", 0)}
        kinds = ("wrong", "missing", "extra")
        arm = {**dict.fromkeys((*kinds, *(f"other_{k}" for k in kinds)), 10), "inserted_at_a_name": 0}
        more = {**arm, "extra": 10 + at("extra", 0), "other_extra": 10 + at("other_extra", 0)}
        errors = {"words": 1000, "other_words": 1000, "baseline": arm, "candidate": more}
        one = {"boundaries": 200, "near_baseline": 150, "lost": 0, "new": 0, "new_near": 0}
        times = {
            "offset_ms": 0,
            **{k: {**one, "near_candidate": 150 - at(k, 0)} for k in ("starts", "ends")},
            "baseline": {"cards": 200, "fast": 10},
            "candidate": {"cards": 200, "fast": 10 + at("fast", 0)},
        }
        place = {"franchise": f"f{show}", "show": f"s{show}", "source": f"e{n:03}"}
        out.append((place, counts, errors, times))
    return out


def corrections_answer(episodes, missing=0):
    pooled = score_captions.pool_names([(e[0], e[1]) for e in episodes], study_names.MAX_SHOW_NAME_LOSS)
    return study_names.judge_corrections({**pooled, "episodes_missing": missing}, episodes)


class CorrectionsDecision(unittest.TestCase):
    def failed(self, got):
        return [[k for k, held in s["conditions"].items() if not held] for s in got["shows"]]

    def test_a_clear_gain_in_both_shows_passes(self):
        got = corrections_answer(corrected())
        self.assertEqual((got["passes"], self.failed(got)), (True, [[], []]))
        self.assertEqual(got["shows"][0]["net_95"], [40, 40])

    def test_one_show_that_fails_a_condition_stops_it(self):
        cases = (
            ({"starts": 1}, []),  # 0.5 points
            ({"starts": 2}, ["starts"]),
            ({"ends": 2}, ["ends"]),
            ({"fast": 1}, []),
            ({"fast": 2}, ["fast_cards"]),
            ({"extra": 2}, []),  # 0.2 points
            ({"extra": 3}, ["word_error"]),
            ({"extra": 3, "other_extra": 3}, ["word_error", "errors_in_other_words"]),
            ({"added": 2}, []),
            ({"added": 3}, ["inserted_names"]),
            ({"fixed": 0}, ["names_improve"]),
            ({"fixed": 0, "broken": 2}, ["names_improve", "no_names_lost", "inserted_names"]),
        )
        for change, want in cases:
            with self.subTest(change):
                got = corrections_answer(corrected(**change))
                self.assertEqual((self.failed(got), got["passes"]), ([want, []], not want))

    def test_a_limit_of_half_a_point_is_exact(self):
        # 214 - 189 of 5000 is 0.5 points, but 0.5000000000000004 if two rounded shares are subtracted.
        for fast, holds in ((214, True), (215, False)):
            episodes = corrected()
            for n, (*_, times) in enumerate(episodes[::2]):
                for arm, count in (("baseline", 189), ("candidate", fast)):
                    times[arm] = {"cards": 625, "fast": count // 8 + (n < count % 8)}
            with self.subTest(fast):
                got = corrections_answer(episodes)
                self.assertEqual((got["shows"][0]["conditions"]["fast_cards"], got["passes"]), (holds, holds))
        episodes = corrected()
        for *_, times in episodes[::2]:
            times["candidate"] = {"cards": 0, "fast": 0}
        self.assertEqual(self.failed(corrections_answer(episodes)), [["fast_cards"], []])

    def test_too_little_to_decide_does_not_pass(self):
        self.assertFalse(corrections_answer(corrected(episodes=7))["passes"])
        self.assertFalse(corrections_answer(corrected(names=19))["passes"])
        self.assertFalse(corrections_answer(corrected(shows=1))["passes"])
        self.assertFalse(corrections_answer(corrected(shows=3))["passes"])
        self.assertFalse(corrections_answer(corrected(), missing=1)["passes"])

    def test_nothing_to_measure_does_not_pass(self):
        episodes = corrected()
        for *_, times in episodes[::2]:
            times["ends"] = dict.fromkeys(times["ends"], 0)
        self.assertEqual(self.failed(corrections_answer(episodes)), [["ends"], []])

    def test_times_that_cannot_be_are_refused(self):
        good = corrected()[0][3]
        self.assertIs(study_names.check_times(good), good)
        changes = (("starts", "near_baseline", 201), ("starts", "lost", 51), ("ends", "new_near", 1))
        for part, key, value in (*changes, ("candidate", "fast", 201), ("ends", "new", -1), ("ends", "lost", True)):
            bad = copy.deepcopy(good)
            bad[part][key] = value
            with self.subTest((part, key)), self.assertRaisesRegex(InvalidInput, "not_a_time_comparison"):
                study_names.check_times(bad)
        for bad in (None, {}, {**good, "more": 1}, {**good, "starts": {}}):
            with self.assertRaisesRegex(InvalidInput, "not_a_time_comparison"):
                study_names.check_times(bad)


class CommandLine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        matrix = generate.load()
        matrix["cases"] = [c for c in matrix["cases"] if c["id"] == "delivered"]
        built = generate.build(cls.root / "made", matrix)["delivered"]
        streams = generate.streams(built["video"])
        at = lambda **want: next(n for n, s in enumerate(streams) if all(s[k] == v for k, v in want.items()))
        audio, given, hidden = (
            at(kind="audio", language="eng"),
            at(kind="subtitle", title="Full Subtitles"),
            at(kind="subtitle", title="English Dub"),
        )
        cls.place = [cls.root / "input", cls.root / "withheld"]
        cls.without = [cls.root / "input-audio", cls.root / "withheld-audio"]
        package_inputs.package(built["video"], [audio], given, hidden, *cls.place)
        package_inputs.package(built["video"], [audio], None, hidden, *cls.without)
        cls.finished = built["sidecar"]

    def run_tool(self, *args, code=0):
        done = subprocess.run(
            [sys.executable, "-B", str(TOOL), *map(str, args)], capture_output=True, text=True, timeout=60, check=False
        )
        for leak in ("Traceback", "lantern", "Orrin", str(self.root)):
            self.assertNotIn(leak, done.stdout + done.stderr)
        self.assertEqual(done.returncode, code, done.stderr)
        return json.loads(done.stderr if code else done.stdout)

    def test_from_titles_to_a_decision(self):
        titles, out = self.root / "titles.json", self.root / "terms"
        titles.write_text(json.dumps(["Orrin Vale", "Orrin (captain)", "Nobody Else"]), encoding="utf-8")
        made = self.run_tool("terms", titles, "--out", out, self.place[0])
        sent = json.loads((out / "sent.json").read_text(encoding="utf-8"))
        self.assertEqual(sent["show"], ["Orrin"])
        ((given, names),) = sent["episodes"].items()
        self.assertEqual((names, made["episodes"]), (["Orrin"], {given: 1}))
        self.assertIn("Nobody Else", json.loads((out / "names.json").read_text(encoding="utf-8")))
        again = self.run_tool("terms", titles, "--out", out, self.place[0], code=2)
        self.assertEqual(again, {"error": "unreadable_input"})  # frozen lists are never written over

        pair = ("--input", self.place[0], "--withheld", self.place[1], "--names", out / "names.json")
        one = self.run_tool("compare", self.finished, self.finished, *pair)
        self.assertEqual((one["names_sha256"], one["input_sha256"]), (made["names_sha256"], given))
        # The captions hold one word that nobody says.
        self.assertEqual((one["errors"]["words"], one["errors"]["candidate"]["other_missing"]), (17, 1))
        self.assertEqual(one["errors"]["words"] - one["errors"]["other_words"], one["counts"]["occurrences"])
        cohort, report = self.root / "cohort.json", self.root / "one.json"
        cohort.write_text(json.dumps({given: {"franchise": "f", "show": "s", "source": "e"}}), encoding="utf-8")
        report.write_text(json.dumps(one), encoding="utf-8")
        got = self.run_tool("decide", "--cohort", cohort, report)
        self.assertEqual((got["passes"], got["enough_shows"], got["word_error"]["rise_95"]), (False, False, None))
        report.write_text(json.dumps({k: v for k, v in one.items() if k != "errors"}), encoding="utf-8")
        got = self.run_tool("decide", "--cohort", cohort, report, code=2)
        self.assertEqual(got, {"error": "not_a_word_comparison"})

        got = self.run_tool("decide-corrections", "--cohort", cohort, report, code=2)
        self.assertEqual(got, {"error": "not_a_word_comparison"})
        report.write_text(json.dumps(one), encoding="utf-8")
        got = self.run_tool("decide-corrections", "--cohort", cohort, report, code=2)
        self.assertEqual(got, {"error": "not_a_time_comparison"})
        timed = self.run_tool("compare", self.finished, self.finished, *pair, "--times")
        self.assertEqual({k: v for k, v in timed.items() if k != "times"}, one)
        report.write_text(json.dumps(timed), encoding="utf-8")
        got = self.run_tool("decide-corrections", "--cohort", cohort, report)
        self.assertEqual((got["passes"], got["enough_shows"], got["shows"][0]["enough"]), (False, False, False))

        got = self.run_tool("eligible", "--cohort", cohort, "--episode", *self.place, out / "names.json")
        self.assertEqual((got["episodes"], got["shows_in"], got["starts"]), (1, 0, False))

    def test_a_file_that_changes_meanwhile_cannot_mix_two_lists(self):
        """Each file is replaced as soon as it was read once. A second look would see the other one."""
        folder = self.root / "swapped"
        folder.mkdir()
        good = {"names": b'{"Orrin": []}', "titles": b'["Orrin"]', "baseline": Path(self.finished).read_bytes()}
        good["candidate"] = good["baseline"]
        paths = {name: folder / name for name in (*good, "cohort", "report")}
        real = Path.read_bytes, Path.read_text

        def once(read):
            def swapping(path, *args, **kw):
                content = read(path, *args, **kw)
                if path in paths.values():
                    path.write_bytes(b"{}")
                return content

            return swapping

        def run(command, **args):
            with (
                mock.patch.object(Path, "read_bytes", once(real[0])),
                mock.patch.object(Path, "read_text", once(real[1])),
            ):
                return command(SimpleNamespace(style=None, reference_style=None, **args))

        for name, content in good.items():
            paths[name].write_bytes(content)
        three = {name: paths[name] for name in ("names", "baseline", "candidate")}
        one = run(study_names.compare, **three, input=self.place[0], withheld=self.place[1])
        errors = one["errors"]
        self.assertEqual((one["counts"]["occurrences"], errors["words"], errors["other_words"]), (2, 17, 15))
        self.assertEqual((errors["baseline"], errors["candidate"]["wrong"]), (errors["candidate"], 0))
        place = {one["input_sha256"]: {"franchise": "f", "show": "s", "source": "e"}}
        paths["cohort"].write_text(json.dumps(place), encoding="utf-8")
        paths["report"].write_text(json.dumps(one), encoding="utf-8")
        got = run(study_names.decide, cohort=paths["cohort"], reports=[paths["report"]])
        self.assertEqual((got["names"]["pooled"]["occurrences"], got["errors"]["baseline"]["missing"]), (2, 1))
        made = run(study_names.terms_of_show, titles=paths["titles"], out=folder / "out", inputs=[self.place[0]])
        self.assertEqual(made["titles_sha256"], score_captions.digest(good["titles"]))

    def test_an_input_without_a_translation_is_refused(self):
        titles = self.root / "some.json"
        titles.write_text('["Orrin"]', encoding="utf-8")
        for folder, titled, code in (
            (self.without[0], '["Orrin"]', "no_translation"),
            (self.place[0], '{"Orrin": 1}', "invalid_titles"),
        ):
            titles.write_text(titled, encoding="utf-8")
            got = self.run_tool("terms", titles, "--out", self.root / "nothing", folder, code=2)
            self.assertEqual(got, {"error": code})
            self.assertFalse((self.root / "nothing").exists())


if __name__ == "__main__":
    unittest.main()
