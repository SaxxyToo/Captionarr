"""C31: a second hearing with names corrects the first at a name, and nowhere else. All made up."""

import random
import unittest

from captionarr import render
from captionarr.recognition import Word
from captionarr.repair import Answer, Candidate, Question, Unavailable, readings, settle
from captionarr.second import Names, doubts
from tests.test_names import said
from tests.test_recognition import Fresh

SENT = ("Orrin", "Sable of Harbor", "José", "O'Shea")


def found(first, second, sent=SENT):
    return [(d.first, d.last, d.candidates[0].text) for d in doubts(said(first), said(second), sent)]


class Doubts(unittest.TestCase):
    def test_a_name_in_place_of_other_words_is_a_doubt(self):
        self.assertEqual(found("Go orange now", "Go Orrin now"), [(1, 1, "Orrin")])
        self.assertEqual(found("Go or in now", "Go Orrin now"), [(1, 2, "Orrin")])
        self.assertEqual(found("Go oranges ship", "Go Orrin's ship"), [(1, 1, "Orrin's")])
        self.assertEqual(found("Go orange now", "Go Orrin never now"), [(1, 1, "Orrin never")])

    def test_nothing_is_added_or_removed_and_long_stretches_stay(self):
        for first, second in (
            ("Go now", "Go Orrin now"), ("Go orange now", "Go now"), ("Go - now", "Go Orrin now"),
            ("Go one two three four five now", "Go Orrin now"), ("Go orange now", "Go Orrin so far now"),
        ):  # fmt: skip
            with self.subTest(second=second, first=first):
                self.assertEqual(found(first, second), [])

    def test_only_a_sent_name_counts_and_a_small_part_of_one_does_not(self):
        self.assertEqual(found("Go orange now", "Go Brakka now"), [])
        self.assertEqual(found("Go orange now", "Go of now"), [])
        self.assertEqual(found("Go able now", "Go Sable now"), [(1, 1, "Sable")])
        self.assertEqual(found("Go orange now", "Go Orrin now", ()), [])

    def test_case_marks_accents_and_a_possessive_are_no_difference(self):
        for first, second in (("Go orrin now", "Go Orrin! now"), ("Go Jose now", "Go José now"),
                              ("Go O’Shea now", "Go O'Shea now"), ("Go Orrin now", "Go Orrin's now"),
                              ("Go José now", "Go José now")):  # fmt: skip
            with self.subTest(second=second):
                self.assertEqual(found(first, second), [])

    def test_accents_and_inner_apostrophes_are_found_and_kept(self):
        self.assertEqual(found("Go hosay now", "Go José, now"), [(1, 1, "José")])
        self.assertEqual(found("Go oh shay now", "Go O'Shea now"), [(1, 2, "O'Shea")])

    def test_a_stammer_stays_and_a_wrong_name_behind_one_is_found(self):
        self.assertEqual(found("Go O-Orrin! now", "Go Orrin now"), [])
        self.assertEqual(found("Go Orrin-like now", "Go Orrin like now"), [])
        self.assertEqual(found("Go O-Oren! now", "Go O-Orrin! now"), [(1, 1, "O-Orrin")])

    def test_a_word_in_pieces_is_one_word(self):
        first = [Word(" Go", 0, 0.4), Word(" oran", 0.5, 0.7), Word("-ge", 0.7, 0.9), Word(" now", 1, 1.4)]
        self.assertEqual([(d.first, d.last) for d in doubts(first, said("Go Orrin now"), SENT)], [(1, 2)])

    def test_doubts_never_overlap_and_the_same_input_gives_the_same(self):
        rng, pool = random.Random(206), "Orrin orange or in go now - José's Sable. of, never".split()
        for _ in range(500):
            a, b = (said(" ".join(rng.choices(pool, k=rng.randrange(20)))) for _ in range(2))
            got = doubts(a, b, SENT)
            self.assertEqual(got, doubts(a, b, SENT))
            self.assertTrue(all(x.last < y.first for x, y in zip(got, got[1:], strict=False)))
            self.assertTrue(all(0 <= d.first <= d.last < len(a) and d.candidates[0].text for d in got))

    def test_nothing_private_is_printed(self):
        self.assertNotIn("Orrin", repr(doubts(said("Go orange now"), said("Go Orrin now"), SENT)))


class Chosen(Fresh):
    def read(self, first, second):
        transcript = self.heard(words=said(first))
        self.decisions = settle(self.store, transcript, doubts(said(first), said(second), SENT), Names())
        got = readings(self.store, transcript, self.decisions)
        return " ".join(s.text.strip() for s in render.shown(said(first), readings=got))

    def results(self):
        return [self.store._one("SELECT result FROM decision WHERE id = ?", n)["result"] for n in self.decisions]

    def test_the_marks_of_the_first_hearing_stay(self):
        self.assertEqual(self.read("Is it Orange?", "Is it Orrin."), "Is it Orrin?")
        self.assertEqual(self.read("It is Orange.", "It is Orrin,"), "It is Orrin.")
        self.assertEqual(self.read('Say "orange", now.', "Say Orrin! now."), 'Say "Orrin", now.')
        self.assertEqual(self.read("It is hosay's.", "It is José's"), "It is José's.")

    def test_only_one_word_for_one_word_is_taken_and_the_rest_is_left_open(self):
        self.assertEqual(self.read("Go orange now", "Go Orrin now"), "Go Orrin now")
        self.assertEqual(self.results(), ["replaced"])
        for first, second in (
            ("I said no Orange", "I said yes Orrin"), ("I saw no Orange", "I saw Orrin"),
            ("I never liked Orange", "I always loved Orrin"), ("Go or in now", "Go Orrin now"),
            ("Go orange now", "Go Orrin never now"), ("Go so. Orange now", "Go Orrin now"),
        ):  # fmt: skip
            with self.subTest(first):
                self.assertEqual(self.read(first, second), first)
                self.assertEqual(self.results(), ["unavailable"])  # which the last check lists for review

    def test_pieces_of_a_word_are_one_word(self):
        words = [Word(" oran", 0.5, 0.7), Word("-ge", 0.7, 0.9)]
        transcript = self.heard(words=words)
        decisions = settle(self.store, transcript, doubts(words, said("Orrin"), SENT), Names())
        self.assertEqual([(r.first, r.last, r.text) for r in readings(self.store, transcript, decisions)],
                         [(0, 1, "Orrin")])  # fmt: skip

    def test_it_never_answers_another_question(self):
        glossary, hearing = Candidate("Orrin", "glossary"), Candidate("Orrin", "hearing")
        for options in ((glossary,), (hearing, glossary), ()):
            with self.subTest(options=len(options)), self.assertRaises(Unavailable):
                Names().choose(Question("", "orange", "", "", options, ()))
        self.assertIsInstance(Names().choose(Question("", "orange", "", "", (hearing,), ())), Answer)


if __name__ == "__main__":
    unittest.main()
