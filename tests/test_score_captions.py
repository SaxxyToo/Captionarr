"""C07 proves the scorer on errors counted by hand. Every line is made up."""

import copy
import json
import random
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.fixtures.episodes import generate
from tools import package_inputs
from tools.score_captions import InvalidInput, align, compare_names, pool, pool_names, read_cards, read_words, score

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools/score_captions.py"
PAGE = ROOT / "docs/benchmarks/caption-agreement-v1.md"


def ass(*events):
    """``(start, end, text)`` or ``(start, end, text, speaker)`` in seconds."""
    return generate.ass([(e[0], e[1], e[3] if len(e) > 3 else "", e[2]) for e in events]).encode()


REFERENCE = ass(
    (1, 3, "Hold the lantern, Orrin."),
    (4, 6, "We lost the road."),
    (7, 9, "Look. There it is!"),
)


class Words(unittest.TestCase):
    def counts(self, candidate, reference=REFERENCE, **kw):
        return score(candidate, reference, **kw)

    def test_known_errors_give_exactly_those_counts(self):
        candidate = ass(
            (1, 3, "Hold on the lantern, Oren."),  # an extra word and a name spelled wrong
            (4, 6, "We lost a road."),  # a wrong word
            (7, 9, "Look. There is!"),  # a missing word
        )
        got = self.counts(candidate, names={"Orrin": []})
        want = {"reference": 12, "candidate": 12, "matched": 9, "wrong": 2, "missing": 1, "extra": 1}
        self.assertEqual(got["words"], want)
        self.assertEqual(got["names"], {"total": 1, "exact": 0, "missing": 0, "outside_list": 0})
        self.assertEqual(pool([got])["wer"], round(100 * 4 / 12, 2))

    def test_a_perfect_copy(self):
        got = pool([self.counts(REFERENCE, names={"Orrin": []})])
        self.assertEqual((got["wer"], got["names"]["exact_share"], got["same_case"]), (0, 100, 100))
        self.assertEqual((got["commas"]["f1"], got["sentence_ends"]["f1"], got["cue_breaks"]["f1"]), (100, 100, 100))

    def test_invented_words_in_silence_are_extra(self):
        silent = b"Dialogue: 0,0:00:30.00,0:00:31.00,Default,,0,0,0,,Thank you.\n"
        got = self.counts(REFERENCE + silent)
        self.assertEqual((got["words"]["extra"], got["words"]["matched"]), (2, 12))

    def test_invented_words_cannot_vanish_behind_a_mark(self):
        for line, reason in (
            ("♪ Nobody ever said this. ♪", "song_words"),
            ("(Nobody ever said this.)", "description_words"),
            ("NOBODY EVER SAID THIS: Orrin.", "label_words"),
        ):
            with self.subTest(reason=reason):
                got = self.counts(REFERENCE.replace(b"Orrin.", f"Orrin.\\N{line}".encode()))
                self.assertEqual(got["words"]["matched"], 12)
                self.assertEqual(got["left_out"]["candidate"][reason], 4)
                self.assertEqual(sum(got["left_out"]["reference"].values()), 0)
                self.assertEqual(pool([got, got])["left_out"]["candidate"][reason], 8)

    def test_a_drawn_shape_is_not_a_word(self):
        cards, left_out = read_cards(ass((1, 2, "{\\p1}m 0 0 l 10 10{\\p0}"), (3, 4, "Hold.")))
        self.assertEqual((len(cards), left_out["events"]), (1, 1))

    def test_words_beside_a_shape_are_on_screen_and_count(self):
        for text in (
            "{\\p1}m 0 0 l 10 10{\\p0} Nobody ever said this.",
            "Nobody ever {\\an8\\p2}m 0 0{\\p0\\b1}said this.",
            "{\\pos(10,20)}Nobody ever said this.{\\p1}m 0 0",
        ):
            with self.subTest(text=text):
                spoken = ass((20, 21, text)).split(b"\n")[-2]
                self.assertEqual(self.counts(REFERENCE + spoken)["words"]["extra"], 4)

    def test_an_empty_reference_is_unknown_and_an_empty_candidate_is_all_missing(self):
        got = pool([self.counts(REFERENCE, reference=ass())])
        self.assertIsNone(got["wer"])
        self.assertEqual(got["words"]["extra"], 12)
        for value in (got["commas"]["f1"], got["same_case"], got["caption_agreement"]["all"]["starts"]):
            self.assertIsNone(value)
        self.assertEqual(pool([self.counts(ass())])["wer"], 100)

    def test_equal_costs_prefer_match_then_substitution_then_deletion(self):
        self.assertEqual(align(["a", "b"], ["b"]), [(0, None), (1, 0)])
        self.assertEqual(align(["x", "a"], ["y"]), [(0, None), (1, 0)])
        self.assertEqual(align(["a"], ["a", "a"]), [(None, 0), (0, 1)])
        self.assertEqual(align([], ["a"]), [(None, 0)])
        # a-b against b-c costs 2 either way. Two substitutions come before a deletion and an insertion.
        self.assertEqual(align(["a", "b"], ["b", "c"]), [(0, 0), (1, 1)])
        # Read from the end, the missing word comes before the extra one.
        self.assertEqual(align(list("aba"), list("bab")), [(None, 0), (0, 1), (1, 2), (2, None)])

    def test_a_wrong_pair_wins_over_a_missing_and_an_extra_word_at_equal_cost(self):
        got = self.counts(ass((1, 2, "There is now.")), reference=ass((1, 2, "There it is.")))["words"]
        self.assertEqual((got["wrong"], got["missing"], got["extra"]), (2, 0, 0))

    def test_playback_order_and_casefold(self):
        reference = ass((1, 2, "Stra\u00dfe one."), (4, 5, "Road two."))
        got = self.counts(ass((4, 5, "road two."), (1, 2, "STRASSE one.")), reference=reference)
        self.assertEqual(got["words"]["matched"], 4)

    def test_word_rule(self):
        cards, _ = read_cards(ass((1, 2, "Don’t ‘go’\\Ntwenty-one 3.5 Ａnaïve")))
        self.assertEqual([w.text for w in read_words(cards)], ["don't", "go", "twenty", "one", "3", "5", "anaïve"])


class Names(unittest.TestCase):
    def test_spelling_case_aliases_and_missing_occurrences(self):
        reference = ass((1, 5, "So Orrin's lamp, the Red Gate and Orrin. Then Orrin and Vale."))
        names = {"Orrin": ["Orin"], "Red Gate": []}
        candidate = ass((1, 5, "So Orin's lamp, the Red gate and orrin. Then and Vale."))
        got = score(candidate, reference, names=names)["names"]
        # Alias right, "Red gate" wrong case, "orrin" wrong case, the last one missing. Vale is not listed.
        self.assertEqual(got, {"total": 4, "exact": 1, "missing": 1, "outside_list": 1})

    def test_a_possessive_in_capitals_is_still_the_name(self):
        names = {"ORRIN": []}
        for text in ("ORRIN'S LAMP.", "ORRIN’S LAMP."):
            with self.subTest(text=text):
                got = score(ass((1, 5, text)), ass((1, 5, text)), names=names)["names"]
                self.assertEqual((got["total"], got["exact"]), (1, 1))
        # A plural is another word, and capitals still matter: "Orrin" is not how this show writes it.
        self.assertEqual(score(REFERENCE, ass((1, 5, "THE ORRINS' LAMP.")), names=names)["names"]["total"], 0)
        got = score(ass((1, 5, "Orrin's LAMP.")), ass((1, 5, "ORRIN'S LAMP.")), names=names)["names"]
        self.assertEqual((got["total"], got["exact"]), (1, 0))

    def test_lists_that_contradict_themselves_are_refused(self):
        for names in ({"A": ["C"], "B": ["C"]}, {"A": "B"}, {"-": []}, ["A"]):
            with self.subTest(names=names), self.assertRaisesRegex(InvalidInput, "invalid_names"):
                score(REFERENCE, REFERENCE, names=names)


class NameLens(unittest.TestCase):
    """Rules of docs/benchmarks/name-lens-v1.md. Every arm is one card, so only its words matter."""

    def lens(self, reference, baseline, candidate, names):
        files = [ass((1, 5, text)) for text in (baseline, candidate, reference)]
        got = compare_names(*files, names)
        # The identity of the page, against the share the scorer itself reports.
        exact = [score(arm, files[2], names=names)["names"] for arm in files[:2]]
        self.assertEqual({e["total"] for e in exact}, {got["occurrences"]})
        self.assertEqual(exact[1]["exact"] - exact[0]["exact"], got["fixed"] - got["broken"])
        self.assertEqual(exact[0]["exact"], got["kept_right"] + got["broken"])
        self.assertEqual(got["net"], got["fixed"] - got["broken"])
        self.assertEqual(sum(got[k] for k in ("fixed", "broken", "kept_right", "kept_wrong")), got["occurrences"])
        return got

    def inserted(self, *args):
        got = self.lens(*args)
        return got["inserted_baseline"], got["inserted_candidate"]

    def test_the_example_counted_by_hand(self):
        names = {"Orrin": [], "Zed": []}
        words = [f"w{n}" for n in range(10)]
        said = lambda right, extra: " ".join(
            f"{w} {'Orrin' if n in right else 'orin'}{extra if n == 9 else ''}" for n, w in enumerate(words)
        )
        reference = said(range(10), "")
        # Kept right 0-4, broken 5, fixed 6 and 7, kept wrong 8 and 9. Each arm invents one name.
        got = self.lens(reference, said(range(6), " so Zed"), said([0, 1, 2, 3, 4, 6, 7], " and then Zed"), names)
        want = {"occurrences": 10, "fixed": 2, "broken": 1, "kept_right": 5, "kept_wrong": 2, "net": 1}
        self.assertEqual(got, want | {"inserted_baseline": 1, "inserted_candidate": 1})

    def test_a_shorter_or_longer_accepted_spelling_carries_the_name(self):
        names = {"Mira Vale": ["Mira"]}
        long, short = "We saw Mira Vale today", "We saw Mira today"
        for reference, other in ((long, short), (short, long)):
            with self.subTest(reference=reference):
                got = self.lens(reference, other, reference, names)
                self.assertEqual((got["occurrences"], got["kept_right"]), (1, 1))
                self.assertEqual((got["inserted_baseline"], got["inserted_candidate"]), (0, 0))

    def test_a_word_added_inside_a_name_breaks_it(self):
        names = {"Mira Vale": ["Mira"]}
        got = self.lens("We saw Mira Vale today", "We saw Mira Vale today", "We saw Mira uh Vale today", names)
        self.assertEqual((got["broken"], got["kept_right"]), (1, 0))
        # "Mira" still stands at that place, so nothing was invented.
        self.assertEqual(got["inserted_candidate"], 0)

    def test_a_deleted_name_is_broken_and_not_inserted(self):
        got = self.lens("We saw Orrin today", "We saw Orrin today", "We saw today", {"Orrin": []})
        self.assertEqual((got["broken"], got["inserted_baseline"], got["inserted_candidate"]), (1, 0, 0))

    def test_insertions_are_counted_per_arm_and_never_in_the_net(self):
        names = {"Orrin": [], "Vale": []}
        plain, more = "We saw Orrin today", "We saw Orrin today with Vale"
        self.assertEqual(self.inserted(plain, more, plain, names), (1, 0))
        self.assertEqual(self.inserted(plain, plain, more, names), (0, 1))
        self.assertEqual(self.lens(plain, more, more, names)["net"], 0)

    def test_a_second_match_of_a_name_already_found_is_inserted(self):
        names = {"Mira Vale": ["Mira"]}
        # Both stand inside the place of the one name in the reference.
        self.assertEqual(self.inserted("We saw Mira Vale today", "We saw Mira Mira today", "We", names), (1, 0))
        once = "We saw Mira today"
        self.assertEqual(self.inserted(once, once, once + " Mira", names), (0, 1))

    def test_another_listed_name_in_its_place_is_wrong_and_inserted(self):
        got = self.lens("We saw Orrin today", "We saw Orrin today", "We saw Vale today", {"Orrin": [], "Vale": []})
        self.assertEqual((got["broken"], got["inserted_candidate"]), (1, 1))

    def test_a_word_outside_the_list_is_never_inserted(self):
        self.assertEqual(self.inserted("We saw Orrin", "We saw Orrin Bram", "Bram saw Orrin", {"Orrin": []}), (0, 0))

    def test_without_a_listed_name_there_is_nothing_to_compare(self):
        got = self.lens("We saw it", "We saw Orrin", "We saw it", {"Orrin": []})
        self.assertEqual((got["occurrences"], got["net"], got["inserted_baseline"]), (0, 0, 1))


class PooledNames(unittest.TestCase):
    """Intervals and decisions of protocol v2, on counts made up here."""

    def study(self, *episodes, limit=1):
        """Every episode is ``(franchise, show, source, fixed, broken, kept_right)``."""
        made = []
        for franchise, show, source, fixed, broken, right in episodes:
            counts = {"occurrences": fixed + broken + right, "fixed": fixed, "broken": broken, "kept_right": right}
            counts |= {"kept_wrong": 0, "net": fixed - broken, "inserted_baseline": 1, "inserted_candidate": 2}
            made.append(({"franchise": franchise, "show": show, "source": source}, counts))
        return pool_names(made, limit)

    def loss(self, show, over="all_episodes"):
        return show[over]["loss_pp"], show[over]["loss_95"]

    def test_counts_add_up_and_a_clean_gain_passes(self):
        got = self.study(*((f"f{n}", f"s{n}", f"{n}{e}", 3, 1, 96) for n in range(3) for e in "ab"))
        pooled = got["pooled"]
        self.assertEqual((pooled["episodes"], pooled["franchises"], pooled["occurrences"]), (6, 3, 600))
        self.assertEqual((pooled["fixed"], pooled["broken"], pooled["net"]), (18, 6, 12))
        self.assertEqual((pooled["inserted_baseline"], pooled["inserted_candidate"]), (6, 12))
        self.assertEqual((pooled["baseline_share"], pooled["candidate_share"], pooled["gain_pp"]), (97, 99, 2))
        # Every cluster is the same, so every draw is too.
        self.assertEqual((pooled["net_95"], pooled["gain_95"]), ([12, 12], [2, 2]))
        shows = [(*self.loss(s), s["decision"]) for s in got["shows"]]
        self.assertEqual(shows, [(-2, [-2, -2], "clear")] * 3)
        self.assertTrue(got["passes"])

    def test_two_clusters_give_the_interval_worked_out_by_hand(self):
        # Draws of two from nets +10 and -2: 20 and -4 a quarter of the time each, else 8.
        got = self.study(("f1", "s1", "a", 10, 0, 90), ("f2", "s2", "b", 0, 2, 98))
        self.assertEqual((got["pooled"]["net"], got["pooled"]["net_95"]), (8, [-4, 20]))
        self.assertEqual(got["pooled"]["gain_95"], [-2, 10])
        self.assertFalse(got["passes"])

    def test_the_draws_are_those_of_the_protocol(self):
        # Uneven enough that another seed gives other ends.
        nets = [503, -311, 907, 13, 229, -641, 1409, 77]
        got = self.study(*((f"f{n}", f"s{n}", f"e{n}", max(x, 0), max(-x, 0), 50) for n, x in enumerate(nets)))
        draw = random.Random(0)
        values = sorted(sum(draw.choices(nets, k=8)) for _ in range(10_000))
        self.assertEqual(got["pooled"]["net_95"], [values[249], values[9749]])

    def test_the_order_of_the_reports_does_not_matter(self):
        rows = [(f"f{n % 3}", f"s{n % 3}", f"e{n}", n, 7 - n, 40) for n in range(8)]
        self.assertEqual(self.study(*rows), self.study(*rows[::-1]))

    def test_whole_franchises_are_drawn_and_not_shows(self):
        rows = [("f1", "s1", "a", 9, 0, 91), ("f1", "s2", "b", 9, 0, 91)]
        self.assertIsNone(self.study(*rows)["pooled"]["net_95"])
        self.assertEqual(self.study(*rows, ("f2", "s3", "c", 0, 4, 96))["pooled"]["net_95"], [-8, 36])

    def test_all_dubs_of_a_source_stay_together(self):
        show = self.study(("f1", "s1", "a", 0, 5, 95), ("f1", "s1", "a", 5, 0, 95))["shows"][0]
        self.assertEqual((show["episodes"], self.loss(show)[1], show["decision"]), (2, None, "inconclusive"))

    def test_a_show_is_judged_by_its_share_against_the_limit(self):
        for broken, limit, decision in ((1, 1, "clear"), (2, 1, "worse"), (3, 3, "clear"), (0, 0, "clear")):
            with self.subTest(broken=broken, limit=limit):
                got = self.study(*(("f1", "s1", e, 0, broken, 100 - broken) for e in "abc"), limit=limit)
                self.assertEqual(got["shows"][0]["decision"], decision)
        got = self.study(("f1", "s1", "a", 0, 4, 96), ("f1", "s1", "b", 4, 0, 96))
        self.assertEqual((self.loss(got["shows"][0])[1], got["shows"][0]["decision"]), ([-4, 4], "inconclusive"))

    def test_a_limit_met_exactly_is_not_exceeded(self):
        got = self.study(*(("f1", "s1", e, 0, 3, 997) for e in "ab"), limit=0.3)
        self.assertEqual(got["shows"][0]["decision"], "clear")

    def test_a_gain_that_may_be_nothing_does_not_pass(self):
        got = self.study(*((f"f{n}", f"s{n}", f"{n}{e}", 5 * (n > 1), 0, 95) for n in range(3) for e in "ab"))
        self.assertEqual({s["decision"] for s in got["shows"]}, {"clear"})
        self.assertEqual((got["pooled"]["net"], got["pooled"]["net_95"][0], got["passes"]), (10, 0, False))

    def test_a_gain_in_a_narrow_episode_does_not_hide_a_loss(self):
        got = self.study(*(("f1", "s1", e, 0, 20, 380) for e in "ab"), ("f1", "s1", "c", 10, 0, 0))
        show = got["shows"][0]
        self.assertEqual((self.loss(show, "without_narrow"), show["decision"]), ((5, [5, 5]), "worse"))
        self.assertEqual((self.loss(show), show["all_episodes"]["decision"]), ((3.7, [-100, 5]), "inconclusive"))
        self.assertEqual((show["episodes"], show["narrow_episodes"], show["occurrences"]), (3, 1, 810))
        self.assertEqual([show[k]["occurrences"] for k in ("without_narrow", "all_episodes")], [800, 810])
        self.assertEqual((show["net"], got["pooled"]["net"]), (-30, -30))

    def test_a_loss_in_a_narrow_episode_does_not_stay_hidden(self):
        rows = [(f"f{i}", f"s{i}", f"{i}{j}", 10 if i else 0, 0, 20) for i in range(6) for j in "ab"]
        self.assertTrue(self.study(*rows)["passes"])
        got = self.study(*rows, ("f0", "s0", "0c", 0, 10, 0))
        show = got["shows"][0]
        self.assertGreater(got["pooled"]["net_95"][0], 0)
        self.assertEqual(self.loss(show, "without_narrow"), (0, [0, 0]))
        self.assertEqual(show["without_narrow"]["decision"], "clear")
        self.assertEqual((self.loss(show)[0], show["decision"], got["passes"]), (20, "inconclusive", False))
        # Here every draw is a loss, so it is shown and not only possible.
        got = self.study(*(("f1", "s1", e, 0, 0, 20) for e in "ab"), *(("f1", "s1", e, 0, 10, 0) for e in "ab"))
        show = got["shows"][0]
        self.assertEqual((show["without_narrow"]["decision"], show["decision"]), ("clear", "worse"))

    def test_twenty_names_are_enough_and_dubs_are_sorted_one_by_one(self):
        rows = [("f1", "s1", "a", 0, 1, 19), ("f1", "s1", "b", 0, 1, 19), ("f1", "s1", "b", 0, 19, 0)]
        show = self.study(*rows)["shows"][0]
        self.assertEqual((self.loss(show, "without_narrow"), show["narrow_episodes"]), ((5, [5, 5]), 1))

    def test_a_show_with_only_narrow_episodes_stays_inconclusive(self):
        for fixed, broken in ((5, 0), (0, 5)):
            with self.subTest(fixed=fixed):
                show = self.study(*(("f1", "s1", e, fixed, broken, 5) for e in "abc"))["shows"][0]
                self.assertEqual((self.loss(show, "without_narrow"), show["decision"]), ((None, None), "inconclusive"))

    def test_one_harmed_show_is_not_pooled_away(self):
        good = [(f"f{n}", f"s{n}", f"{n}{e}", 20, 0, 80) for n in range(4) for e in "ab"]
        self.assertTrue(self.study(*good)["passes"])
        got = self.study(*good, *(("f9", "s9", e, 0, 5, 95) for e in "xy"))
        self.assertGreater(got["pooled"]["net_95"][0], 0)
        self.assertEqual((got["shows"][-1]["decision"], got["passes"]), ("worse", False))

    def test_without_names_nothing_is_known(self):
        got = self.study(("f1", "s1", "a", 0, 0, 0), ("f2", "s2", "b", 9, 0, 11))
        self.assertIsNone(got["pooled"]["net_95"])
        self.assertEqual((self.loss(got["shows"][0]), got["shows"][0]["decision"]), ((None, None), "inconclusive"))
        self.assertEqual([s["narrow_episodes"] for s in got["shows"]], [1, 0])
        # A draw can hold only the franchise without names, and then it has no share.
        rows = [("f1", "s1", "a", 0, 0, 0), ("f2", "s2", "b", 9, 0, 91), ("f3", "s3", "c", 9, 0, 91)]
        pooled = self.study(*rows)["pooled"]
        self.assertEqual((pooled["gain_95"], pooled["net_95"]), (None, [0, 27]))


class Marks(unittest.TestCase):
    def test_marks_count_by_kind_at_matched_words(self):
        reference = ass((1, 5, "Well, go now. Really? Stop! Wait... It is 3.5 miles."))
        candidate = ass((1, 5, "Well go, now. really! Stop! Wait. It is 3.5 miles."))
        got = score(candidate, reference)
        self.assertEqual(got["commas"], [0, 1, 1])
        self.assertEqual(score(ass((1, 2, "Wait...no.")), ass((1, 2, "Wait\u2026 no.")))["sentence_ends"], [2, 0, 0])
        # Right after now, Stop and miles. "?" became "!" and "..." became ".", each one wrong and one missed.
        self.assertEqual(got["sentence_ends"], [3, 2, 2])
        self.assertEqual((got["same_case"], got["words"]["matched"]), (10, 11))


class Turns(unittest.TestCase):
    reference = ass((1, 3, "- Why?\\N- Quiet."), (4, 5, "We lost it.", "a"), (6, 7, "Look there.", "b"))

    def test_separated_changes_and_false_dashes(self):
        # Both changes joined in one line, and a dash inside one voice.
        candidate = ass((1, 3, "Why? Quiet."), (4, 7, "- We lost\\N- it. Look there."))
        got = score(candidate, self.reference)["turns"]
        want = {"changes": 2, "both_sides": 2, "separated": 0, "missing_side": 0}
        self.assertEqual(got, want | {"dashes": 1, "dashes_judged": 1, "dashes_false": 1})
        # The same voices apart, one by a dash and one by its own card.
        got = score(self.reference, self.reference)["turns"]
        want |= {"separated": 2, "dashes": 1, "dashes_judged": 1, "dashes_false": 0}
        self.assertEqual(got, want)

    def test_a_missing_voice_is_not_a_joined_one(self):
        got = score(ass((1, 3, "Why?"), (4, 5, "We lost it."), (6, 7, "Look there.")), self.reference)["turns"]
        self.assertEqual((got["changes"], got["both_sides"], got["separated"], got["missing_side"]), (2, 1, 1, 1))

    def test_a_dash_between_cards_without_names_is_not_judged(self):
        reference = ass((1, 2, "Why?"), (3, 4, "Quiet."))
        got = score(ass((1, 4, "- Why?\\N- Quiet.")), reference)["turns"]
        self.assertEqual((got["changes"], got["dashes"], got["dashes_judged"]), (0, 1, 0))


class SpeechTiming(unittest.TestCase):
    speech = [[1000, 1500, "Hold it."], [4000, 4800, "We lost it."], [9000, 9500, "Run!"]]

    def test_errors_against_annotated_speech(self):
        candidate = ass((1.1, 1.9, "Hold it."), (3.9, 4.4, "We lost"), (4.4, 5.0, "it."))
        got = score(candidate, candidate, speech=self.speech)
        timing = got["speech_timing"]
        # "it" starts and "lost" ends inside an interval, where nobody wrote down a time.
        self.assertEqual((timing["start_ms"], timing["end_ms"]), ([100, -100], [400, 200]))
        self.assertEqual((timing["intervals"], timing["intervals_unmatched"]), (3, 1))
        scores = pool([got])
        want = {"measured": 2, "median_ms": 100, "p95_ms": 100, "signed_median_ms": 0}
        self.assertEqual(scores["speech_start"], want)
        self.assertEqual(scores["speech_unmatched"], 1)

    def test_p95_is_the_nearest_rank(self):
        # 21 cards, late by 0, 10 ... 200 ms. The rank is ceil(0.95 x 21) = 20.
        speech = [[3000 * n, 3000 * n + 1000, f"Word{n}"] for n in range(21)]
        cards = ass(*((3 * n + n / 100, 3 * n + 1, f"Word{n}") for n in range(21)))
        got = pool([score(cards, cards, speech=speech)])["speech_start"]
        self.assertEqual((got["measured"], got["median_ms"], got["p95_ms"]), (21, 100, 190))

    def test_without_annotations_timing_stays_unknown(self):
        got = pool([score(REFERENCE, REFERENCE)])
        self.assertIsNone(got["speech_start"])
        with self.assertRaisesRegex(InvalidInput, "invalid_speech"):
            score(REFERENCE, REFERENCE, speech=[[5, 1, "Hold"]])

    def test_cue_breaks_only_count_in_the_annotated_part(self):
        reference = ass((1, 2, "One two."), (3, 4, "Three."), (5, 6, "Four."))
        candidate = ass((1, 2, "One two. Three."), (5, 6, "Four."))
        self.assertEqual(score(candidate, reference)["cue_breaks"], [1, 0, 1])
        self.assertEqual(score(candidate, reference, speech=[[3000, 5500, "Three four"]])["cue_breaks"], [1, 0, 0])


class Agreement(unittest.TestCase):
    def test_the_example_on_the_page_gives_its_numbers(self):
        table = PAGE.read_text(encoding="utf-8").split("## Counted by hand")[1].split("- **Starts")[0]
        sides = ([], [])
        for row in table.splitlines():
            for cell, side in zip(row.strip("|").split("|"), sides):
                found = re.match(r"\s*([\d.]+)–([\d.]+) (.*?)\s*$", cell)
                if found:
                    side.append((float(found[1]), float(found[2]), found[3]))
        captions, candidate = sides
        self.assertEqual((len(captions), len(candidate)), (4, 6))
        got = score(ass(*candidate), ass(*captions))["agreement"]
        self.assertEqual((got["starts_near"], got["starts"], got["ends_near"], got["ends"]), (3, 4, 3, 4))
        self.assertEqual((got["breaks"], got["offset_ms"]), ([3, 2, 0], 0))
        self.assertEqual(got["candidate"], {"cards": 6, "one_word": 2, "under_1s": 5})
        rates = pool([score(ass(*candidate), ass(*captions))])["caption_agreement"]
        self.assertEqual((rates["breaks_f1"], rates["candidate"]["one_word"]), (75.0, 33.33))

    def test_limits_are_inclusive_where_the_page_says_so(self):
        reference = ass((1, 2, "One."), (3, 4, "Two."), (5, 6, "Three."))
        got = score(ass((1.25, 2, "One."), (3.26, 4.25, "Two."), (5, 6.26, "Three.")), reference)["agreement"]
        self.assertEqual((got["starts_near"], got["ends_near"]), (2, 2))
        # 0.75, 0.99 and 1.26 seconds. A full second is not under a second.
        self.assertEqual(got["candidate"]["under_1s"], 2)
        self.assertEqual(got["captions"]["under_1s"], 0)

    def test_a_known_shift_is_reported_and_taken_out(self):
        base = [(3 * n, 3 * n + 2, f"Word{n} here.") for n in range(1, 61)]
        moved = lambda by: ass(*((a + by, b + by, t) for a, b, t in base))
        got = score(moved(0.4), ass(*base))["agreement"]
        self.assertEqual((got["offset_ms"], got["starts_near"], got["starts"]), (0, 0, 60))
        got = score(moved(2), ass(*base))["agreement"]
        self.assertEqual((got["offset_ms"], got["starts_near"], got["ends_near"], got["drift_ms"]), (2000, 60, 60, 0))

    def test_a_drifting_episode_counts_and_is_also_left_out(self):
        base = [(3 * n, 3 * n + 2, f"Word{n} here.") for n in range(1, 61)]
        later = [(a + (0.45 if a > 90 else 0), b, t) for a, b, t in base]
        drifting, steady = score(ass(*later), ass(*base)), score(ass(*base), ass(*base))
        self.assertEqual((drifting["agreement"]["drift_ms"], drifting["agreement"]["starts_near"]), (450, 30))
        got = pool([drifting, steady])["caption_agreement"]
        self.assertEqual((got["all"]["episodes"], got["all"]["starts"]), (2, 75.0))
        self.assertEqual((got["without_drifting"]["episodes"], got["without_drifting"]["starts"]), (1, 100.0))
        few = score(ass(*later[25:]), ass(*base[25:]))["agreement"]
        self.assertIsNone(few["drift_ms"])

    def test_drift_is_the_widest_spread_and_300_ms_is_allowed(self):
        base = [(3 * n, 3 * n + 2, f"Word{n} here.") for n in range(1, 61)]
        for late, kept in ((0.3, 1), (0.31, 0)):
            # Late in the middle only, so the first and the last group agree.
            middle = [(a + (late if 60 < a <= 120 else 0), b, t) for a, b, t in base]
            got = score(ass(*middle), ass(*base))
            self.assertEqual(got["agreement"]["drift_ms"], round(late * 1000))
            self.assertEqual(pool([got])["caption_agreement"]["without_drifting"]["episodes"], kept)

    def test_missing_cards_cannot_hide_behind_good_timing(self):
        reference = ass((1, 2, "First line."), (3, 4, "Second row."), (5, 6, "Third part."))
        got = pool([score(ass((1, 2, "First line.")), reference)])["caption_agreement"]
        self.assertEqual((got["all"]["starts"], got["all"]["ends"]), (100, 100))
        for key in ("starts_left_out", "ends_left_out"):
            self.assertEqual(got[key], {"candidate": 0, "captions": 2})

    def test_one_moved_break(self):
        reference = ass((1, 2, "One two three."), (3, 4, "Four five six."))
        got = score(ass((1, 2, "One two."), (3, 4, "Three four five six.")), reference)
        self.assertEqual((got["agreement"]["breaks"], got["cue_breaks"]), ([0, 1, 1], [0, 1, 1]))

    def test_extra_cards_before_and_after_all_matched_words_count(self):
        reference = ass((3, 4, "One two."))
        got = score(ass((1, 2, "Uh."), (3, 4, "One two."), (5, 6, "Oh.")), reference)
        self.assertEqual(got["agreement"]["breaks"], [0, 2, 0])

    def test_what_is_not_dialogue(self):
        captions = ass(
            (1, 2, "[sighs] ANNA: Hi."),
            (2, 3, "GUARD 2: Halt."),
            (3, 4, "- MR. SMITH: Me?\\N- (quietly) You."),
            (4, 5, "[door\\Nslams]"),
            (5, 6, "♪ La la la ♪"),
            (6, 7, "Listen: go."),
        )
        cards, left_out = read_cards(captions)
        self.assertEqual([w.text for w in read_words(cards)], ["hi", "halt", "me", "you", "listen", "go"])
        words = {"style_words": 0, "song_words": 3, "description_words": 4, "label_words": 5}
        self.assertEqual((len(cards), left_out), (4, {"events": 2} | words))
        got = score(captions, captions)
        self.assertEqual(got["agreement"]["captions"]["one_word"], 2)
        self.assertEqual(got["turns"]["dashes"], 1)

    def test_twenty_one_is_one_word_on_a_card(self):
        got = score(ass((1, 2, "Twenty-one.")), ass((1, 2, "Twenty-one.")))
        self.assertEqual((got["agreement"]["candidate"]["one_word"], got["words"]["reference"]), (1, 2))


class Layout(unittest.TestCase):
    def test_limits(self):
        cards = ass(
            (1, 9, "Eight seconds."),
            (8.5, 9.5, "x" * 43),
            (9.5, 10, "One\\Ntwo\\Nthree"),
            (10.08, 10.91, "Twenty frames."),
        )
        got = score(cards, cards, fps=24000 / 1001)["layout"]
        want = {"cards": 4, "over_two_lines": 1, "over_42_characters": 1, "over_seven_seconds": 1, "overlapping": 1}
        self.assertEqual({k: got[k] for k in want}, want)
        # Only the third card is too short, and only the gap of zero is too small.
        self.assertEqual((got["under_20_frames"], got["gaps_under_two_frames"], got["over_20_per_second"]), (1, 1, 2))
        self.assertIsNone(score(cards, cards)["layout"]["under_20_frames"])


class Styles(unittest.TestCase):
    def test_signs_are_never_guessed(self):
        both = ass((1, 2, "Hello."), (3, 4, "EXIT (north)")).replace(b"0:00:04.00,Default", b"0:00:04.00,Signs")
        with self.assertRaisesRegex(InvalidInput, "dialogue_styles_not_named"):
            score(both, both)
        got = score(both, both, styles=["Default"], reference_styles=["Default"])
        self.assertEqual(got["words"]["reference"], 1)
        for side in ("reference", "candidate"):
            self.assertEqual((got["left_out"][side]["events"], got["left_out"][side]["style_words"]), (1, 2))
        with self.assertRaisesRegex(InvalidInput, "unknown_style"):
            score(both, both, styles=["Dialog"], reference_styles=["Default"])
        # A style of the show that this episode defines and does not use.
        spare = both.replace(b"Style: Default,", b"Style: Thoughts,Arial,20\nStyle: Default,")
        got = score(spare, both, styles=["Default", "Thoughts"], reference_styles=["Default"])
        self.assertEqual(got["words"]["matched"], 1)


class CommandLine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        matrix = generate.load()
        matrix["cases"] = [c for c in matrix["cases"] if c["id"] in ("delivered", "surround")]
        built = generate.build(cls.root / "made", matrix)
        cls.folders = {}
        for name, files in built.items():
            streams = generate.streams(files["video"])
            at = lambda **want: next(n for n, s in enumerate(streams) if all(s[k] == v for k, v in want.items()))
            place = [cls.root / f"{name}-{part}" for part in ("input", "withheld")]
            package_inputs.package(
                files["video"],
                [at(kind="audio", language="eng")],
                at(kind="subtitle", title="Full Subtitles"),
                at(kind="subtitle", title="English Dub"),
                *place,
            )
            cls.folders[name] = place
        cls.finished = built["delivered"]["sidecar"]

    def run_tool(self, *args):
        done = subprocess.run(
            [sys.executable, "-B", str(TOOL), *map(str, args)], capture_output=True, text=True, timeout=60, check=False
        )
        self.assertNotIn("Traceback", done.stderr)
        for leak in ("lantern", "Orrin", "Zyphquorl", "planted-voice", str(self.root)):
            self.assertNotIn(leak, done.stdout + done.stderr)
        return done

    def score(self, name="delivered", candidate=None, withheld=None, *more):
        own = self.folders[name]
        return self.run_tool(
            "score", candidate or self.finished, "--input", own[0], "--withheld", withheld or own[1], *more
        )

    def refused(self, done, code):
        self.assertEqual((done.returncode, done.stdout), (2, ""))
        self.assertEqual(json.loads(done.stderr), {"error": code})

    def test_a_delivered_episode(self):
        names = self.root / "names.json"
        names.write_text('{"Orrin": []}', encoding="utf-8")
        done = self.score("delivered", None, None, "--names", names)
        self.assertEqual(done.returncode, 0, done.stderr)
        report = json.loads(done.stdout)
        # The captions hold one word that nobody says.
        want = {"reference": 17, "candidate": 16, "matched": 16, "wrong": 0, "missing": 1, "extra": 0}
        self.assertEqual(report["counts"]["words"], want)
        self.assertEqual((report["condition"], report["scores"]["names"]["exact_share"]), ("translated", 100.0))

    def test_names_of_two_arms(self):
        names, spoiled = self.root / "pair.json", self.root / "spoiled.ass"
        names.write_text('{"Orrin": []}', encoding="utf-8")
        text = Path(self.finished).read_text(encoding="utf-8")
        self.assertIn("Orrin", text)
        spoiled.write_text(text.replace("Orrin", "Oren"), encoding="utf-8")
        own = self.folders["delivered"]
        run = lambda withheld, *more: self.run_tool(
            "names", spoiled, self.finished, "--input", own[0], "--withheld", withheld, *more
        )
        done = run(own[1], "--names", names)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("Oren", done.stdout + done.stderr)
        report = json.loads(done.stdout)
        counts = report["counts"]
        self.assertGreater(counts["fixed"], 0)
        self.assertEqual((counts["fixed"], counts["broken"]), (counts["occurrences"], 0))
        self.assertEqual((report["baseline_share"], report["candidate_share"], report["narrow"]), (0, 100, True))
        # A comparison is not a score, so it cannot be pooled as one.
        path = self.root / "compared.json"
        path.write_text(done.stdout, encoding="utf-8")
        self.refused(self.run_tool("pool", path), "not_a_score")
        self.refused(run(self.folders["surround"][1], "--names", names), "reference_mismatch")
        names.write_text('{"Orrin": "lantern"}', encoding="utf-8")
        self.refused(run(own[1], "--names", names), "invalid_names")

    def test_a_study_of_names(self):
        names, cohort = self.root / "study.json", self.root / "cohort.json"
        names.write_text('{"Orrin": []}', encoding="utf-8")
        paths, place = [], {}
        for n, (name, own) in enumerate(self.folders.items()):
            done = self.run_tool(
                *("names", self.finished, self.finished, "--input", own[0], "--withheld", own[1], "--names", names)
            )
            paths.append(self.root / f"names-{name}.json")
            # The two made episodes share their captions. Real ones do not, so each gets its own digest.
            report = json.loads(done.stdout) | {"reference_sha256": f"made-{n}"}
            paths[-1].write_text(json.dumps(report), encoding="utf-8")
            franchise = {"franchise": f"planted-voice-{n}", "show": f"planted-voice-{n}", "source": str(n)}
            place[json.loads(done.stdout)["input_sha256"]] = franchise
        cohort.write_text(json.dumps(place), encoding="utf-8")
        run = lambda *more, limit=1: self.run_tool("pool-names", "--cohort", cohort, "--max-show-loss", limit, *more)
        done = run(*paths)
        self.assertEqual(done.returncode, 0, done.stderr)
        report = json.loads(done.stdout)
        self.assertEqual((report["episodes_missing"], report["pooled"]["net_95"], report["passes"]), (0, [0, 0], False))
        self.assertEqual([s["show"] for s in report["shows"]], [1, 2])
        self.assertEqual(json.loads(run(paths[0]).stdout)["episodes_missing"], 1)
        self.refused(run(paths[0], paths[0]), "episode_repeated")
        self.refused(run(self.folders["delivered"][0] / "manifest.json"), "not_a_name_comparison")
        for limit in (-1, 101, "nan"):
            self.refused(run(*paths, limit=limit), "invalid_limit")
        good, broken = json.loads(paths[0].read_text(encoding="utf-8")), self.root / "broken-names.json"
        for change, code in (
            ({"counts": good["counts"] | {"fixed": good["counts"]["fixed"] + 1}}, "not_a_name_comparison"),
            ({"counts": good["counts"] | {"inserted_baseline": True}}, "not_a_name_comparison"),
            ({"counts": good["counts"] | {"inserted_baseline": -1}}, "not_a_name_comparison"),
            ({"counts": None}, "not_a_name_comparison"),
            ({"lens": "other"}, "another_scorer"),
            ({"condition": "audio_only"}, "mixed_conditions"),
            ({"input_sha256": "elsewhere"}, "episode_not_in_cohort"),
            ({"input_sha256": 5}, "not_a_name_comparison"),
            ({"names_sha256": None}, "not_a_name_comparison"),
            ({"reference_sha256": None}, "not_a_name_comparison"),
            ({"reference_sha256": ""}, "not_a_name_comparison"),
        ):
            with self.subTest(change=code):
                broken.write_text(json.dumps(good | change), encoding="utf-8")
                self.refused(run(paths[1], broken), code)
        # Four episodes that pass. With a fifth in the cohort and no report for it, they do not.
        gain = {"occurrences": 100, "fixed": 5, "broken": 0, "kept_right": 95, "kept_wrong": 0, "net": 5}
        gain |= {"inserted_baseline": 0, "inserted_candidate": 0}
        study, made = {}, []
        for n in range(5):
            study[str(n)] = {"franchise": str(n // 2), "show": str(n // 2), "source": str(n)}
            made.append(self.root / f"made-{n}.json")
            own = {"input_sha256": str(n), "reference_sha256": f"r{n}", "counts": gain}
            made[-1].write_text(json.dumps(good | own), encoding="utf-8")
        for listed, passes in ((4, True), (5, False)):
            cohort.write_text(json.dumps(dict(list(study.items())[:listed])), encoding="utf-8")
            report = json.loads(run(*made[:4]).stdout)
            self.assertEqual((report["episodes_missing"], report["passes"]), (listed - 4, passes))
        # One show has one list of names. Another show may have another.
        for n, code in ((1, "names_differ_in_show"), (0, None)):
            other = json.loads(made[n].read_text(encoding="utf-8")) | {"names_sha256": "0" * 64}
            made[n].write_text(json.dumps(other), encoding="utf-8")
            done = run(*made[:4])
            self.assertEqual(done.returncode, 2 if code else 0, done.stderr)
            if code:
                self.refused(done, code)
        # One reference is one dub of one video, so a second report on it is no new evidence. Not even as another dub.
        again = json.loads(made[3].read_text(encoding="utf-8")) | {"reference_sha256": "r2"}
        made[3].write_text(json.dumps(again), encoding="utf-8")
        self.refused(run(*made[:4]), "reference_repeated")
        cohort.write_text(json.dumps(study | {"3": study["2"]}), encoding="utf-8")
        self.refused(run(*made[:4]), "reference_repeated")
        one, two = place.values()
        for wrong in (
            {},
            [],
            {"a": {"show": "s"}},
            {"a": one | {"show": ""}},
            {"a": one, "b": two | {"show": one["show"]}},
            {"a": one, "b": two | {"source": one["source"]}},
        ):
            with self.subTest(cohort=wrong):
                cohort.write_text(json.dumps(wrong), encoding="utf-8")
                self.refused(run(*paths), "invalid_cohort")

    def test_another_or_a_changed_reference_gives_no_score(self):
        other = self.folders["surround"][1]
        self.refused(self.score(withheld=other), "reference_mismatch")
        copy = self.root / "changed"
        copy.mkdir()
        for path in self.folders["delivered"][1].iterdir():
            (copy / path.name).write_bytes(path.read_bytes())
        with (copy / "reference.ass").open("ab") as f:
            f.write(b"\n")
        self.refused(self.score(withheld=copy), "reference_mismatch")

    def test_unreadable_candidates_give_a_neutral_code(self):
        bad = self.root / "bad.ass"
        for data, code in (
            (b"[Events]\nDialogue: 0,lantern,0:00:02.00,Default,,0,0,0,,Orrin\n", "invalid_time"),
            (b"[Events]\nDialogue: Orrin\n", "invalid_event"),
            (b"1\n00:00:01,000 --> 00:00:02,000\nOrrin\n", "not_ass"),
            (b"\xff\xfe\x00", "not_utf8"),
        ):
            with self.subTest(code=code):
                bad.write_bytes(data)
                self.refused(self.score(candidate=bad), code)
        self.refused(self.score(candidate=self.root / "missing.ass"), "unreadable_input")

    def test_pooling_refuses_a_missing_unknown_or_empty_field_anywhere(self):
        whole = score(REFERENCE, REFERENCE, names={"Orrin": []}, speech=[[1000, 3000, "Hold the lantern, Orrin."]], fps=24)
        plain = score(REFERENCE, REFERENCE)
        self.assertEqual(pool([whole, plain])["episodes"], 2)
        self.assertEqual(pool([plain, whole])["episodes"], 2)

        def places(part, path=()):
            if isinstance(part, dict):
                for key, value in part.items():
                    yield (*path, key)
                    yield from places(value, (*path, key))

        may_be_null = {"names", "speech_timing", "under_20_frames", "gaps_under_two_frames", "drift_ms"}
        found = list(places(whole))
        self.assertGreater(len(found), 50)
        for *path, key in found:
            changes = {"missing": lambda d, k: d.pop(k), "unknown": lambda d, k: d.update({f"{k}?": 1}),
                       "text": lambda d, k: d.update({k: "1"}), "true": lambda d, k: d.update({k: True}),
                       "infinite": lambda d, k: d.update({k: float("inf")})}  # fmt: skip
            if key not in may_be_null:
                changes["null"] = lambda d, k: d.update({k: None})
            for change, apply in changes.items():
                bad = copy.deepcopy(whole)
                part = bad
                for step in path:
                    part = part[step]
                apply(part, key)
                for name, order in (("alone", [bad]), ("first", [bad, whole]), ("last", [whole, bad])):
                    with self.subTest(field=".".join((*path, key)), change=change, place=name):
                        with self.assertRaisesRegex(InvalidInput, "^not_a_score$"):
                            pool(order)
        for marks in ([1, 0], [1, 0, 0, 0], [1, 0, None], [1, 0, False], [1, 0, 0.5]):
            with self.subTest(marks=marks), self.assertRaisesRegex(InvalidInput, "^not_a_score$"):
                pool([whole | {"commas": marks}])
        for speed in (True, float("nan"), "13"):
            with self.subTest(speed=speed), self.assertRaisesRegex(InvalidInput, "^not_a_score$"):
                pool([whole | {"layout": whole["layout"] | {"characters_per_second": [13.5, speed]}}])
        for wrong in (0.5, 1.0):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(InvalidInput, "^not_a_score$"):
                pool([whole | {"words": whole["words"] | {"wrong": wrong}}])
        halves = whole["agreement"] | {"offset_ms": -612.5, "drift_ms": 40.5}
        self.assertEqual(pool([whole | {"agreement": halves}])["caption_agreement"]["moved_episodes"], 1)

    def test_negative_counts_cannot_cancel_errors_but_times_stay_signed(self):
        good = score(REFERENCE, REFERENCE, fps=24, speech=[])
        good["agreement"]["offset_ms"] = -612.5
        good["speech_timing"]["start_ms"] = [-90]
        self.assertEqual(pool([good])["speech_start"]["signed_median_ms"], -90)
        for field, key in (("words", "wrong"), ("commas", 0), ("layout", "under_20_frames"),
                           ("layout", "gaps_under_two_frames")):
            bad = copy.deepcopy(good)
            bad[field][key] = -1
            for reports in ([bad], [good, bad], [bad, good]):
                with self.subTest(field=field, key=key), self.assertRaisesRegex(InvalidInput, "^not_a_score$"):
                    pool(reports)

    def test_frame_counts_are_integers_or_unknown(self):
        measured = score(REFERENCE, REFERENCE, fps=24)
        unknown = score(REFERENCE, REFERENCE)
        for key in ("under_20_frames", "gaps_under_two_frames"):
            self.assertIsNone(pool([measured, unknown])["layout"][key])
            for value in (0.5, 1.0):
                bad = measured | {"layout": measured["layout"] | {key: value}}
                for reports in ([bad], [bad, unknown], [unknown, bad]):
                    with self.subTest(key=key, value=value), self.assertRaisesRegex(InvalidInput, "^not_a_score$"):
                        pool(reports)

    def test_a_number_without_end_gives_no_result(self):
        path, report = self.root / "huge.json", json.loads(self.score("delivered").stdout)
        report["counts"]["agreement"]["offset_ms"] = "HUGE"
        for number in ("1e999", "NaN", "1" + 400 * "0"):
            with self.subTest(number=number[:5]):
                path.write_text(json.dumps(report).replace('"HUGE"', number), encoding="utf-8")
                self.refused(self.run_tool("pool", path), "not_a_score")

    def test_pooling_requires_layout_fields_even_when_fps_is_unknown(self):
        first, second = self.root / "first.json", self.root / "second.json"
        report = json.loads(self.score("delivered").stdout)
        first.write_text(json.dumps(report), encoding="utf-8")
        second.write_text(self.score("surround", None, None, "--fps", "30").stdout, encoding="utf-8")
        pooled = json.loads(self.run_tool("pool", first, second).stdout)
        self.assertIsNone(pooled["layout"]["under_20_frames"])

        del report["counts"]["layout"]["under_20_frames"]
        first.write_text(json.dumps(report), encoding="utf-8")
        for paths in ((first,), (first, second), (second, first)):
            with self.subTest(order=[p.name for p in paths]):
                self.refused(self.run_tool("pool", *paths), "not_a_score")

    def test_pooling_adds_counts_and_refuses_a_repeated_episode(self):
        paths = []
        for name in self.folders:
            paths.append(self.root / f"{name}.json")
            paths[-1].write_text(self.score(name).stdout, encoding="utf-8")
        done = self.run_tool("pool", *paths)
        report = json.loads(done.stdout)
        self.assertEqual((report["episodes"], report["words"]["reference"], report["wer"]), (2, 34, 5.88))
        self.refused(self.run_tool("pool", paths[0], paths[0]), "episode_repeated")
        report = json.loads(paths[1].read_text(encoding="utf-8"))
        good = json.loads(paths[0].read_text(encoding="utf-8"))
        broken = self.root / "broken.json"
        for change, code in (
            ({"scorer": "other"}, "another_scorer"),
            ({"input_sha256": ["x"]}, "not_a_score"),
            ({"counts": {}}, "not_a_score"),
            ({"counts": None}, "not_a_score"),
            ({"counts": report["counts"] | {"words": {"reference": "x"}}}, "not_a_score"),
            ({"counts": report["counts"] | {"commas": [1]}}, "not_a_score"),
        ):
            with self.subTest(change=code):
                broken.write_text(json.dumps(report | change), encoding="utf-8")
                self.refused(self.run_tool("pool", paths[0], broken), code)
        for whole in ({"schema": good["schema"]}, [], None):
            broken.write_text(json.dumps(whole), encoding="utf-8")
            self.refused(self.run_tool("pool", broken), "not_a_score")
        paths[1].write_text(json.dumps(report | {"condition": "audio_only"}), encoding="utf-8")
        self.refused(self.run_tool("pool", *paths), "mixed_conditions")
        self.refused(self.run_tool("pool", self.folders["delivered"][0] / "manifest.json"), "not_a_score")
