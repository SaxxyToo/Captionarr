"""C22: a doubtful place is settled by a choice between candidates, and by nothing else. All dialogue is made up."""

import contextlib
import dataclasses
import json
import unittest

from captionarr import recognition as rec
from captionarr import repair
from captionarr.recognition import Word
from captionarr.repair import Answer, Candidate, Doubt, Line, Reading, Unavailable, readings, settle
from captionarr.store import Store, StoreError
from tests.test_recognition import Fresh

SAID = "Stop! N-no, no, no... Gonna tell Zif Corl, okay? He knows. " + " ".join(f"w{n}" for n in range(40))
HEARD = [Word(" " + text, n * 0.5, n * 0.5 + 0.4, 0.5, 0) for n, text in enumerate(SAID.split())]
AT = next(n for n, w in enumerate(HEARD) if w.text == " Zif")
NAME = Doubt(AT, AT + 1, "sounds like a name", (Candidate("Zyphquorl", "glossary"), Candidate("Ziff Coral", "hearing")))
MEANT = Line(AT * 0.5, AT * 0.5 + 1, "I will tell the captain everything")


class Made:
    """A chooser that gives the prepared answers and remembers what it was shown."""

    def __init__(self, *answers, name="made-up 1"):
        self.name, self.answers, self.shown = name, list(answers), []

    def choose(self, question):
        self.shown.append(question)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


class Repair(Fresh):
    def setUp(self):
        super().setUp()
        self.transcript = self.heard(words=HEARD)

    def settle(self, chooser, *doubts, **more):
        return settle(self.store, self.transcript, doubts or [NAME], chooser, **more)

    def rows(self):
        return [dict(r) for r in self.store._all("SELECT * FROM decision ORDER BY id")]

    def test_a_chosen_candidate_replaces_only_its_words(self):
        ids = self.settle(Made(Answer(0, "known name")))
        self.assertEqual(readings(self.store, self.transcript, ids), [Reading(AT, AT + 1, "Zyphquorl,")])
        self.assertEqual(rec.words_of(self.store, self.transcript), HEARD)
        (row,) = self.rows()
        self.assertEqual((row["result"], row["why"], row["chooser"]), ("replaced", "known name", "made-up 1"))
        kept = json.loads(row["question"])
        self.assertEqual(kept["heard"], "Zif Corl,")
        self.assertEqual([c["text"] for c in kept["candidates"]], ["Zyphquorl", "Ziff Coral"])

    def test_an_accent_belongs_to_its_letter_and_not_to_the_marks_after_it(self):
        self.assertEqual(repair._fitted("Rene\u0301,", "Zoe"), "Zoe,")
        self.assertEqual(repair._fitted('"Rene\u0301"', "Zoe\u0301"), '"Zoe\u0301"')

    def test_only_the_sentence_and_the_same_moment_are_shown(self):
        chooser = Made(Answer(None, "unsure"), Answer(None, "unsure"))
        far = [Line(0, 1, "early"), MEANT, Line(MEANT.end, 99, "late")]
        middle = Doubt(len(HEARD) - 20, len(HEARD) - 20, "unclear", (Candidate("wax", "hearing"),))
        self.settle(chooser, middle, NAME, translation=far)
        first, second = chooser.shown
        self.assertEqual((first.before, first.heard, first.after), ("Gonna tell", "Zif Corl,", "okay?"))
        self.assertEqual(first.translation, (MEANT.text,))
        self.assertEqual((len(second.before.split()), len(second.after.split())), (12, 12))
        self.assertEqual([c.text for c in second.candidates], ["wax"])  # never those of another doubt

    def test_a_quotation_mark_does_not_hide_the_end_of_a_sentence(self):
        said = '"Go now!" Zif left. (Why?) Nobody knows.'.split()
        said = [Word(" " + text, n, n + 0.5) for n, text in enumerate(said)]
        self.transcript, chooser = self.heard(words=said), Made(Answer(None, ""))
        self.settle(chooser, Doubt(2, 2, "", NAME.candidates))
        self.assertEqual((chooser.shown[0].before, chooser.shown[0].after), ("", "left."))

    def test_a_split_word_is_shown_whole(self):
        said = [Word(text, n, n + 0.5) for n, text in enumerate((" A", " five", "-star", " inn", " at", " 9", " a", ".m."))]
        self.transcript, chooser = self.heard(words=said), Made(Answer(None, ""))
        same = Doubt(1, 2, "", (Candidate("five-star", "hearing"),))
        self.settle(chooser, same, Doubt(3, 3, "", NAME.candidates))
        self.assertEqual([(q.before, q.heard, q.after) for q in chooser.shown], [("A five-star", "inn", "at 9 a.m.")])

    def test_few_translated_lines_are_shown(self):
        chooser = Made(Answer(None, ""))
        self.settle(chooser, translation=[MEANT] * 5)
        self.assertEqual(len(chooser.shown[0].translation), repair.LINES)

    def test_a_translation_never_becomes_dialogue(self):
        for answer in (Answer(MEANT.text, ""), Answer(2, ""), Answer(-1, ""), Answer(True, ""), Answer(0, None), None):
            with self.subTest(answer):
                ids = self.settle(Made(answer), translation=[MEANT])
                self.assertEqual(readings(self.store, self.transcript, ids), [])
                self.assertEqual((self.rows()[-1]["result"], self.rows()[-1]["text"]), ("refused", "Zif Corl,"))
        chooser = Made()
        with self.assertRaisesRegex(StoreError, "glossary or from another hearing"):
            self.settle(chooser, Doubt(AT, AT, "missing", (Candidate(MEANT.text, "translation"),)), translation=[MEANT])
        self.assertEqual(self.settle(chooser, Doubt(AT, AT, "missing", ()), translation=[MEANT]), [])
        self.assertEqual(chooser.shown, [])

    def test_repetition_and_informal_spelling_survive(self):
        chooser = Made(Answer(0, "name"))
        plain = [Doubt(n, n, "low confidence", ()) for n in range(1, 5)]  # "N-no, no, no... Gonna"
        ids = self.settle(chooser, *plain, NAME)
        self.assertEqual(len(chooser.shown), 1)
        self.assertEqual([(r.first, r.last) for r in readings(self.store, self.transcript, ids)], [(AT, AT + 1)])
        self.assertTrue(chooser.shown[0].before.startswith("Gonna"))

    def test_what_was_heard_is_not_an_alternative_to_itself(self):
        chooser = Made()
        same = (Candidate("Zif Corl", "glossary"), Candidate("Zif Corl,", "hearing"))
        self.assertEqual(self.settle(chooser, dataclasses.replace(NAME, candidates=same)), [])
        twice = Made(Answer(None, ""))
        self.settle(twice, dataclasses.replace(NAME, candidates=NAME.candidates[:1] * 2 + same))
        self.assertEqual(twice.shown[0].candidates, NAME.candidates[:1])

    def test_the_marks_of_the_sentence_stay(self):
        for heard, text, wanted in (
            ('"Zif', "Zyph", '"Zyph'),
            ('"Zif', '"Zyph', '"Zyph'),
            ("Zif!?", "Zyph", "Zyph!?"),
            ("Mr.", "Dr.", "Dr."),
            ("...", "Zyph", "Zyph"),
            ("Zif's", "Zyph's", "Zyph's"),
        ):
            self.assertEqual(repair._fitted(heard, text), wanted)

    def test_without_a_chooser_everything_stays_as_heard(self):
        ids = self.settle(None)
        self.assertEqual(readings(self.store, self.transcript, ids), [])
        (row,) = self.rows()
        self.assertEqual((row["result"], row["text"], row["chooser"]), ("no_chooser", "Zif Corl,", None))
        self.assertTrue(row["why"])
        self.assertEqual(self.settle(None), ids)
        self.assertNotEqual(self.settle(Made(Answer(0, "now there is one"))), ids)

    def test_a_chooser_that_is_away_is_asked_again_later(self):
        chooser = Made(Unavailable(), Answer(0, "back"))
        away = self.settle(chooser)
        self.assertEqual((readings(self.store, self.transcript, away), self.rows()[0]["result"]), ([], "unavailable"))
        self.assertEqual(len(readings(self.store, self.transcript, self.settle(chooser))), 1)

    def test_the_same_question_is_asked_once(self):
        for answer in (Answer(0, "yes"), Answer(None, "no")):
            name = answer.why
            ids = self.settle(Made(answer, name=name))
            silent = Made(name=name)
            self.assertEqual(self.settle(silent), ids)
            self.assertEqual(silent.shown, [])
        others = (
            lambda c: self.settle(c, translation=[MEANT]),
            lambda c: self.settle(c, dataclasses.replace(NAME, candidates=NAME.candidates[:1])),
            lambda c: self.settle(c, dataclasses.replace(NAME, reason="other")),
        )
        for ask in others:
            chooser = Made(Answer(None, ""), name="yes")
            ask(chooser)
            self.assertEqual(len(chooser.shown), 1)
        self.transcript = self.heard(words=HEARD)
        again = Made(Answer(None, ""), name="yes")
        self.settle(again)
        self.assertEqual(len(again.shown), 1)

    def test_two_workers_get_the_first_decision(self):
        for late in (Answer(0, "late"), Answer(None, "late"), Answer(9, "late"), Unavailable()):
            for moment in ("choosing", "go_on"):
                with self.subTest(late=late, moment=moment), contextlib.closing(Store(self.root / "state")) as other:
                    name, first = f"{late!r} {moment}", []

                    def faster(name=name, other=other, first=first):
                        first.extend(settle(other, self.transcript, [NAME], Made(Answer(1, "first"), name=name)))

                    slow = Made(late, name=name)
                    if moment == "choosing":
                        choose = slow.choose
                        slow.choose = lambda q, choose=choose, faster=faster: (faster(), choose(q))[1]
                        ids = self.settle(slow)
                    else:
                        ids = self.settle(slow, go_on=faster)
                    self.assertEqual(ids, first)
                    self.assertEqual(self.settle(Made(name=name)), first)
                    self.assertEqual([r.text for r in readings(self.store, self.transcript, ids)], ["Ziff Coral,"])
                    self.assertEqual(sum(r["chooser"] == name for r in self.rows()), 1)

    def test_a_stop_keeps_what_was_decided(self):
        calls = []

        def go_on():
            calls.append(1)
            if len(calls) == 2:
                raise InterruptedError

        second = Doubt(AT + 4, AT + 4, "unclear", (Candidate("nose", "hearing"),))
        with self.assertRaises(InterruptedError):
            self.settle(Made(Answer(0, "")), second, NAME, go_on=go_on)
        self.assertEqual([r["first"] for r in self.rows()], [AT])
        rest = Made(Answer(None, ""))
        self.assertEqual(len(self.settle(rest, second, NAME)), 2)
        self.assertEqual([q.heard for q in rest.shown], ["knows."])

    def test_doubts_that_cannot_be_are_refused(self):
        one = Candidate("x", "hearing")
        end = len(HEARD)
        for doubts in (
            [Doubt(-1, 0, "", (one,))],
            [Doubt(end, end, "", (one,))],
            [Doubt(3, 2, "", (one,))],
            [Doubt(1, 3, "", (one,)), Doubt(3, 4, "", (one,))],
            *([Doubt(1, 1, "", (Candidate(text, "hearing"),))] for text in ("", " x", "a\nb", "a  b", "a\ud800")),
        ):
            chooser = Made()
            with self.subTest(doubts), self.assertRaises(StoreError):
                self.settle(chooser, *doubts)
            self.assertEqual((chooser.shown, self.rows()), ([], []))
        self.settle(Made(Answer(0, "\ud800")))
        self.assertEqual(self.rows()[0]["result"], "refused")

    def test_words_without_a_time_have_no_translation(self):
        words = [dataclasses.replace(w, start=None, end=None) for w in HEARD]
        self.transcript = self.heard(words=words)
        chooser = Made(Answer(0, ""))
        ids = self.settle(chooser, translation=[Line(0, 999, "x")])
        self.assertEqual(chooser.shown[0].translation, ())
        self.assertEqual(len(readings(self.store, self.transcript, ids)), 1)

    def test_readings_are_in_order_and_never_overlap(self):
        first = self.settle(Made(Answer(0, "")))
        wider = self.settle(Made(Answer(0, "")), dataclasses.replace(NAME, first=AT - 1))
        later = self.settle(Made(Answer(0, "")), Doubt(AT + 4, AT + 4, "", (Candidate("nose", "hearing"),)))
        got = readings(self.store, self.transcript, later + first)
        self.assertEqual([r.text for r in got], ["Zyphquorl,", "nose."])
        with self.assertRaisesRegex(StoreError, "same words"):
            readings(self.store, self.transcript, first + wider)
        for first_word in (AT, AT + 1):  # also when they share just one word
            single = self.settle(Made(Answer(0, "")), dataclasses.replace(NAME, first=first_word, last=first_word))
            with self.assertRaisesRegex(StoreError, "same words"):
                readings(self.store, self.transcript, first + single)
        other = self.heard(words=HEARD)
        with self.assertRaisesRegex(StoreError, "no such decision"):
            readings(self.store, other, first)

    def test_decisions_never_change_and_stay_private(self):
        doubt = dataclasses.replace(NAME, reason="hidden reason")
        ids = self.settle(Made(Answer(0, "secret why")), doubt, translation=[MEANT])
        for change in ("UPDATE decision SET text = 'x'", "DELETE FROM decision"):
            with self.assertRaisesRegex(Exception, "never changes"):
                self.store.db.execute(change)
        chooser = Made(Answer(0, "secret why"), name="other")
        self.settle(chooser, doubt, translation=[MEANT])
        self.assertEqual(chooser.shown[0].reason, "hidden reason")
        self.assertIn("hidden reason", self.rows()[0]["question"])
        shown = repr([chooser.shown, doubt, MEANT, Answer(0, "secret why"), readings(self.store, self.transcript, ids)])
        for private in ("Zyph", "Zif", "Coral", "captain", "secret", "hidden", "Gonna", "okay"):
            self.assertNotIn(private, shown)


if __name__ == "__main__":
    unittest.main()
