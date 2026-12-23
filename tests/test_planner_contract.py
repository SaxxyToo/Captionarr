"""Executable C05 examples. Nothing here dispatches a job or publishes an export."""

import unittest
from dataclasses import replace
from unittest.mock import patch

from tests.fixtures.episodes import generate
from tests.fixtures.planner import Delivery, Request, Revision, plan

V1 = Revision("cut-a", "dub-a", "recognition-a", "words-a", "text-a", "layout-a")
OLD = Delivery(V1, "installed-a", generation=3)
BASE = Request(
    locator="episode.mkv",
    desired=V1,
    published=OLD,
    installed="installed-a",
    generation=3,
    saved_render="installed-a",
    words_available=True,
    corrections_available=True,
)


class PlannerContract(unittest.TestCase):
    def decision(self, case, work, reason, visible, cost):
        result = plan(case)
        self.assertEqual(result, plan(case))
        self.assertEqual(
            (result.work, result.reason, result.visible, result.cost), (work, reason, visible, cost)
        )
        self.assertFalse(result.score_eligible)
        return result

    def test_a_moved_video_restores_its_saved_output_and_a_new_performance_decodes(self):
        moved = replace(BASE, locator="moved/renamed.mkv", installed=None)
        self.decision(moved, "restore", "missing", "nothing", "local")
        self.assertEqual(plan(replace(BASE, locator="renamed.mkv")), plan(BASE))
        for change in ({"cut": "cut-b"}, {"performance": "dub-b"}):
            with self.subTest(change=change):
                replacement = replace(BASE, desired=replace(V1, **change))
                self.decision(replacement, "decode", "source_changed", "incompatible", "unknown")

    def test_destination_checks_are_distinct_and_precede_forced_work(self):
        self.decision(replace(BASE, installed=None), "restore", "missing", "nothing", "local")
        for intent in ("ensure", "rebuild", "fresh"):
            with self.subTest(intent=intent):
                req = replace(BASE, intent=intent)
                self.decision(
                    replace(req, installed="outside"), "hold", "changed_outside", "unknown", "none"
                )
                self.decision(
                    replace(req, readable=False), "verify", "unverifiable", "unknown", "none"
                )
                self.decision(replace(req, owned=False), "hold", "not_owned", "unknown", "none")

    def test_recovery_and_generation_precede_new_work(self):
        for intent in ("ensure", "rebuild", "fresh"):
            req = replace(BASE, intent=intent, pending=True)
            self.decision(req, "recover", "interrupted", "previous", "local")
            self.decision(
                replace(req, installed="other"), "recover", "interrupted", "unknown", "local"
            )
            self.decision(
                replace(req, desired=replace(V1, cut="b")),
                "recover",
                "interrupted",
                "incompatible",
                "local",
            )
            self.decision(
                replace(BASE, intent=intent, generation=4),
                "verify",
                "superseded",
                "unknown",
                "none",
            )

    def test_reset_rebuild_and_fresh_mean_different_work(self):
        self.decision(replace(BASE, intent="rebuild"), "correct", "rebuild", "current", "unknown")
        self.decision(
            replace(BASE, intent="fresh"), "decode", "fresh_requested", "current", "unknown"
        )
        self.decision(
            replace(BASE, desired=replace(V1, transcript="words-b")),
            "decode",
            "words_missing",
            "previous",
            "unknown",
        )

    def test_lost_word_cache_does_not_decode_a_current_delivery(self):
        lost = replace(BASE, words_available=False)
        result = self.decision(lost, "skip", "current", "current", "none")
        self.assertEqual(result.notes, ("words_cache_missing",))
        self.decision(
            replace(lost, installed=None), "restore", "missing", "nothing", "local"
        )
        self.decision(
            replace(lost, desired=replace(V1, correction="text-b")),
            "decode",
            "words_missing",
            "previous",
            "unknown",
        )
        self.decision(
            replace(lost, intent="rebuild"), "decode", "words_missing", "current", "unknown"
        )

    def test_recognition_change_keeps_stored_words_and_reports_the_newer_identity(self):
        dx = replace(V1, recognition="recognition-b")
        changed = replace(BASE, desired=dx)
        result = self.decision(changed, "skip", "current", "current", "none")
        self.assertEqual(result.notes, ("recognition_update_available",))
        self.decision(
            replace(changed, intent="rebuild"), "correct", "rebuild", "current", "unknown"
        )
        later = replace(BASE, desired=replace(dx, correction="text-b"))
        result = self.decision(later, "correct", "text_changed", "previous", "unknown")
        self.assertEqual(result.notes, ("recognition_update_available",))
        result = self.decision(
            replace(changed, intent="fresh"), "decode", "fresh_requested", "current", "unknown"
        )
        self.assertEqual(result.notes, ())
        both = replace(BASE, words_available=False, desired=dx)
        result = self.decision(both, "skip", "current", "current", "none")
        self.assertEqual(result.notes, ("recognition_update_available", "words_cache_missing"))

    def test_first_invalid_dependency_wins(self):
        for field, work, reason, cost in (
            ("transcript", "decode", "words_missing", "unknown"),
            ("correction", "correct", "text_changed", "unknown"),
            ("render", "render", "layout_changed", "local"),
        ):
            with self.subTest(field=field):
                desired = replace(V1, **{field: "new"})
                self.decision(replace(BASE, desired=desired), work, reason, "previous", cost)
                self.decision(
                    replace(BASE, desired=desired, installed=None), work, reason, "nothing", cost
                )
        both = replace(V1, correction="other", render="other")
        self.decision(replace(BASE, desired=both), "correct", "text_changed", "previous", "unknown")

    def test_restore_requires_matching_saved_bytes(self):
        for saved in (None, "wrong"):
            req = replace(BASE, installed=None, saved_render=saved)
            self.decision(req, "render", "render_unavailable", "nothing", "local")
            self.decision(
                replace(req, corrections_available=False),
                "correct",
                "corrections_missing",
                "nothing",
                "unknown",
            )
            self.decision(
                replace(req, words_available=False),
                "render",
                "render_unavailable",
                "nothing",
                "local",
            )
        self.decision(
            replace(BASE, installed=None, words_available=False),
            "restore",
            "missing",
            "nothing",
            "local",
        )

    def test_unknown_identity_is_never_equivalent_to_an_empty_match(self):
        self.decision(replace(BASE, desired=None), "verify", "source_unknown", "unknown", "none")
        self.decision(replace(BASE, published=None), "hold", "origin_unknown", "unknown", "none")
        self.decision(
            replace(BASE, published=None, installed=None, generation=0),
            "decode",
            "new",
            "nothing",
            "unknown",
        )
        self.decision(
            replace(BASE, installed=None, readable=False),
            "verify",
            "unverifiable",
            "unknown",
            "none",
        )

    def test_c01_cases_agree_with_the_contract(self):
        matrix = generate.load()
        cases = {case["id"]: case for case in matrix["cases"]}
        unseen = replace(
            BASE,
            desired=None,
            published=None,
            installed=None,
            generation=0,
            saved_render=None,
        )
        snapshots = {
            "delivered": BASE,
            "sidecar-absent": replace(BASE, installed=None),
            "sidecar-edited": replace(BASE, installed="outside"),
            "write-interrupted": replace(BASE, pending=True),
            "changed-cut": replace(BASE, desired=replace(V1, cut="recut")),
            "video-cut-off": replace(unseen, source_state="incomplete_video"),
            "no-english-audio": replace(unseen, source_state="no_english_audio"),
            "no-audio": replace(unseen, source_state="no_audio"),
        }
        for name, snapshot in snapshots.items():
            with self.subTest(case=name):
                self.assertEqual(plan(snapshot).visible, cases[name]["expect"]["viewer_has"])

    def test_c01_unusable_sources_are_distinguished(self):
        cases = {case["id"]: case for case in generate.load()["cases"]}
        unseen = replace(
            BASE,
            desired=None,
            published=None,
            installed=None,
            generation=0,
            saved_render=None,
        )
        for case, work in (
            ("video-cut-off", "wait"),
            ("no-english-audio", "hold"),
            ("no-audio", "hold"),
        ):
            with self.subTest(case=case):
                state = cases[case]["expect"]["reason"].replace("-", "_")
                req = replace(unseen, source_state=state)
                self.decision(req, work, state, "nothing", "none")

    def test_planning_uses_only_frozen_values(self):
        cases = [
            BASE,
            replace(BASE, intent="fresh"),
            replace(BASE, pending=True),
            replace(BASE, installed=None),
        ]
        before = [hash(req) for req in cases]
        with (
            patch("builtins.open", side_effect=AssertionError),
            patch("io.open", side_effect=AssertionError),
            patch("subprocess.Popen", side_effect=AssertionError),
            patch("socket.socket", side_effect=AssertionError),
        ):
            for req in cases:
                self.assertEqual(plan(req), plan(req))
        self.assertEqual(before, [hash(req) for req in cases])

    def test_a_newer_generation_without_its_receipt_is_not_a_new_episode(self):
        self.decision(
            replace(BASE, published=None, installed=None, generation=4),
            "verify",
            "history_missing",
            "nothing",
            "none",
        )

    def test_new_intent_cannot_adopt_an_older_saved_render(self):
        missing = replace(BASE, installed=None)
        self.decision(
            replace(missing, intent="fresh"), "decode", "fresh_requested", "nothing", "unknown"
        )
        self.decision(
            replace(missing, intent="rebuild"), "correct", "rebuild", "nothing", "unknown"
        )

    def test_unknown_request_and_incomplete_identity(self):
        with self.assertRaises(ValueError):
            plan(replace(BASE, intent="overwrite"))
        with self.assertRaises(ValueError):
            plan(replace(BASE, generation=-1))
        with self.assertRaises(ValueError):
            plan(replace(BASE, source_state="almost"))
        with self.assertRaises(ValueError):
            replace(V1, performance="")
        with self.assertRaises(ValueError):
            replace(OLD, digest="")
