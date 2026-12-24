"""Asking for a plan after every step leads to a delivery. Finished work is never done twice."""

import itertools
import unittest
from dataclasses import replace

from captionarr.planner import Delivery, plan
from tests.test_planner_contract import BASE, OLD, V1

NEW = replace(BASE, published=None, installed=None, generation=0, saved_render=None)
FRESH_WORDS = replace(V1, transcript="words-b", correction="text-b", render="layout-b")
STARTS = {
    "a new episode": replace(NEW, words_available=False, corrections_available=False),
    "another cut": replace(BASE, desired=replace(FRESH_WORDS, cut="cut-b")),
    "another dub": replace(BASE, desired=replace(FRESH_WORDS, performance="dub-b")),
    "newer words": replace(BASE, desired=FRESH_WORDS),
}


class Steps(unittest.TestCase):
    def follow(self, request, limit=8):
        """Does what each plan says, as a worker would, until nothing is left."""
        done = []
        for _ in range(limit):
            work = plan(request).work
            if work == "skip":
                return done
            done.append(work)
            if work == "decode":
                request = replace(request, ready="words")
            elif work == "correct":
                request = replace(request, ready="text")
            elif work == "render":  # a render that passes its checks is delivered
                delivery = Delivery(request.desired, f"bytes-{len(done)}", request.generation + 1)
                request = replace(
                    request,
                    published=delivery,
                    installed=delivery.digest,
                    generation=delivery.generation,
                    words_available=True,
                    corrections_available=True,
                    ready="nothing",
                )
            else:
                self.fail(f"unexpected step: {work}")
        self.fail(f"never finished: {done}")

    def test_every_start_reaches_a_delivery_with_one_transcription(self):
        for name, start in STARTS.items():
            with self.subTest(name):
                self.assertEqual(self.follow(start), ["decode", "correct", "render"])
                self.assertEqual(self.follow(replace(start, ready="words")), ["correct", "render"])
                self.assertEqual(self.follow(replace(start, ready="text")), ["render"])

    def test_a_new_spelling_is_corrected_once(self):
        start = replace(BASE, desired=replace(V1, correction="text-b"))
        self.assertEqual(self.follow(start), ["correct", "render"])
        # The old words are gone from the cache, but were heard again since.
        self.assertEqual(self.follow(replace(start, words_available=False, ready="words")), ["correct", "render"])

    def test_the_reason_stays_and_the_viewer_is_told_the_same(self):
        for name, start in STARTS.items():
            for ready in ("words", "text"):
                with self.subTest(name, ready=ready):
                    before, after = plan(start), plan(replace(start, ready=ready))
                    self.assertEqual(after.visible, before.visible)
                    self.assertEqual(after.reason, before.reason.replace("words_missing", "words_changed"))

    def test_a_fresh_request_ignores_finished_work_and_a_rebuild_keeps_only_words(self):
        for start in STARTS.values():
            for ready in ("words", "text"):
                self.assertEqual(plan(replace(start, ready=ready, intent="fresh")).work, "decode")
                self.assertEqual(plan(replace(start, ready=ready, intent="rebuild")).work, "correct")

    def test_finished_work_never_passes_a_hold_or_a_question(self):
        blocks = (
            {"pending": True},
            {"source_state": "incomplete_video"},
            {"desired": None},
            {"generation": 9},
            {"readable": False},
            {"owned": False},
            {"installed": "outside"},
        )
        for start, block, ready in itertools.product(STARTS.values(), blocks, ("words", "text")):
            blocked = replace(start, **block)
            self.assertEqual(plan(replace(blocked, ready=ready)), plan(blocked))
            self.assertNotIn(plan(blocked).work, ("decode", "correct", "render"))

    def test_finished_work_leaves_a_current_or_restorable_delivery_alone(self):
        for request in (BASE, replace(BASE, installed=None), replace(BASE, words_available=False)):
            for ready in ("words", "text"):
                self.assertEqual(plan(replace(request, ready=ready)), plan(request))

    def test_an_unknown_state_is_an_error(self):
        self.assertEqual(OLD.revision, V1)
        with self.assertRaises(ValueError):
            plan(replace(BASE, ready="almost"))


if __name__ == "__main__":
    unittest.main()
