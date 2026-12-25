"""C11: the decision table on real records. Planning twice gives one answer and leaves no trace."""

import contextlib
import dataclasses
import hashlib
import unittest
from unittest import mock

from captionarr import planner, render
from captionarr.planner import Published, Stages, Track, explain, plan
from captionarr.store import StoreError
from tests import test_identities, test_planner_contract

V1 = Stages("recognition-a", "words-a", "text-a", "layout-a")
STATE = {
    "locator": "episode.mkv",
    "installed": "installed-a",
    "generation": 3,
    "saved_render": "installed-a",
    "words_available": True,
    "corrections_available": True,
}


def setUpModule():
    test_identities.setUpModule()


def tearDownModule():
    test_identities.tearDownModule()


def files() -> dict:
    return {
        p: (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns) for p in test_identities.FILES.values()
    }


@contextlib.contextmanager
def no_outside_calls():
    with (
        mock.patch("subprocess.Popen", side_effect=AssertionError),
        mock.patch("socket.socket", side_effect=AssertionError),
        mock.patch("builtins.open", side_effect=AssertionError),
        mock.patch("io.open", side_effect=AssertionError),
    ):
        yield


class Planning(unittest.TestCase):
    def setUp(self):
        test_identities.Fresh.setUp(self)
        names = ("stereo", "surround", "second-dub", "changed-cut")
        seen = {n: self.store.record(self.root / "episode.mkv", test_identities.SEEN[n]) for n in names}
        self.track = {n: Track(s.source, 1) for n, s in seen.items()}
        self.old = Published(self.track["stereo"], V1, "installed-a", 3)

    def heard(self, name) -> int:
        return self.store.recordings(self.track[name].source)[1]

    def decide(self, track="stereo", stages=V1, **state):
        """Twice, with one answer, no writes and no outside calls."""
        state = {"published": self.old, **STATE, **state}
        where = self.track[track] if isinstance(track, str) else track
        before, changes = test_identities.dump(self.store.db), self.store.db.total_changes
        with no_outside_calls():
            first = explain(self.store, where, stages, **state)
            self.assertEqual(explain(self.store, where, stages, **state), first)
        self.assertEqual(self.store.db.total_changes, changes)
        self.assertEqual(test_identities.dump(self.store.db), before)
        self.assertFalse(first.score_eligible)
        return first.work, first.reason, first.visible

    def test_a_layout_change_reuses_the_words(self):
        wanted = dataclasses.replace(V1, render="layout-b")
        self.assertEqual(self.decide(stages=wanted), ("render", "layout_changed", "previous"))

    def test_picture_limit_only_rebuilds_affected_renders(self):
        previous = dataclasses.replace(V1, render=render.revision())
        self.old = dataclasses.replace(self.old, stages=previous)
        for duration, action in ((4.349, "restore"), (4.35, "render"), (263.931 - 0.021, "render"), (4.351, "restore")):
            with self.subTest(duration=duration):
                wanted = dataclasses.replace(V1, render=render.revision(duration=duration))
                self.assertEqual(self.decide(stages=wanted, installed=None)[0], action)

    def test_a_missing_subtitle_is_restored_from_its_saved_bytes(self):
        self.assertEqual(self.decide(installed=None), ("restore", "missing", "nothing"))
        self.assertEqual(self.decide(installed=None, saved_render="wrong"), ("render", "render_unavailable", "nothing"))

    def test_another_dub_or_cut_needs_fresh_speech(self):
        self.store.answer(self.heard("stereo"), self.heard("second-dub"), "other", "owner")
        for name in ("second-dub", "changed-cut"):
            self.assertEqual(self.decide(name), ("decode", "source_changed", "incompatible"))

    def test_a_picture_that_was_encoded_again_keeps_the_subtitle(self):
        whole = test_identities.SEEN["stereo"]
        picture = dataclasses.replace(whole.picture, fingerprint="encoded again")
        seen = self.store.record(self.root / "episode.mkv", dataclasses.replace(whole, picture=picture))
        track = Track(seen.source, 1)
        self.assertNotEqual(self.store.cut_of(track.source), self.store.cut_of(self.track["stereo"].source))
        self.assertEqual(self.decide(track), ("skip", "current", "current"))
        self.assertEqual(self.decide(track, installed=None), ("restore", "missing", "nothing"))
        # Another mix under another picture has nothing to compare it by, even with a verdict.
        self.store.answer(self.heard("stereo"), self.heard("surround"), "same", "owner")
        other = dataclasses.replace(test_identities.SEEN["surround"], picture=picture)
        seen = self.store.record(self.root / "episode.mkv", other)
        self.assertEqual(self.decide(Track(seen.source, 1)), ("decode", "source_changed", "incompatible"))

    def test_another_mix_asks_first_and_then_reuses_everything(self):
        self.assertEqual(self.decide("surround"), ("verify", "performance_unknown", "unknown"))
        self.store.answer(self.heard("stereo"), self.heard("surround"), "same", "owner")
        self.assertEqual(self.decide("surround"), ("skip", "current", "current"))
        self.store.answer(self.heard("stereo"), self.heard("surround"), "other", "owner")
        self.assertEqual(self.decide("surround"), ("decode", "source_changed", "incompatible"))

    def test_an_unanswered_question_never_hides_a_stronger_reason(self):
        self.assertEqual(self.decide("surround", pending=True)[:2], ("recover", "interrupted"))
        self.assertEqual(self.decide("surround", source_state="incomplete_video")[:2], ("wait", "incomplete_video"))

    def test_the_same_dub_with_other_times_needs_fresh_speech(self):
        whole = test_identities.SEEN["stereo"]
        dub = whole.audio[1]
        for change in (
            {"marks": tuple(m + 3000 * (n > 0) for n, m in enumerate(dub.marks))},
            {"start": dub.start + 3, "end": dub.end + 3},
        ):
            sound = (whole.audio[0], dataclasses.replace(dub, **change))
            seen = self.store.record(self.root / "episode.mkv", dataclasses.replace(whole, audio=sound))
            self.assertEqual(self.decide(Track(seen.source, 1)), ("decode", "source_changed", "incompatible"))

    def test_an_answer_always_ends_the_question(self):
        whole = test_identities.SEEN["surround"]
        dub = whole.audio[1]
        for change in (
            {"marks": (*dub.marks[:-1], dub.marks[-1] + 3000)},
            {"start": dub.start + 0.5, "end": dub.end + 0.5},
        ):
            sound = (whole.audio[0], dataclasses.replace(dub, **change))
            seen = self.store.record(self.root / "episode.mkv", dataclasses.replace(whole, audio=sound))
            track = Track(seen.source, 1)
            self.store.answer(self.heard("stereo"), self.heard("surround"), "unknown", "owner")
            self.assertEqual(self.decide(track), ("verify", "performance_unknown", "unknown"))
            self.store.answer(self.heard("stereo"), self.heard("surround"), "same", "owner")
            self.assertEqual(self.decide(track), ("decode", "source_changed", "incompatible"))

    def test_a_fresh_request_needs_no_answer_but_still_every_other_check(self):
        for state, expected in (
            ({}, ("decode", "fresh_requested", "unknown")),
            ({"installed": None}, ("decode", "fresh_requested", "nothing")),
            ({"installed": "outside"}, ("hold", "changed_outside", "unknown")),
            ({"owned": False}, ("hold", "not_owned", "unknown")),
            ({"readable": False}, ("verify", "unverifiable", "unknown")),
            ({"generation": 4}, ("verify", "superseded", "unknown")),
        ):
            self.assertEqual(self.decide("surround", intent="fresh", **state), expected, state)

    def test_a_video_that_is_not_identified(self):
        self.assertEqual(self.decide(None), ("verify", "source_unknown", "unknown"))

    def test_a_track_that_does_not_exist_is_an_error(self):
        for bad in (Track(self.track["stereo"].source, 7), Track(999, 0)):
            with self.assertRaises(StoreError):
                explain(self.store, bad, V1, self.old, **STATE)
        self.assertFalse(self.store.db.in_transaction)

    def test_reading_cannot_write(self):
        with self.store.reading(), self.assertRaises(Exception) as caught:
            self.store.db.execute("INSERT INTO item (created) VALUES (1)")
        self.assertIn("readonly", str(caught.exception))
        self.store.add_item("Made-up work")  # and afterwards it can again

    def test_every_example_of_the_contract_gives_its_answer_on_the_store_too(self):
        examples = []

        def keep(request):
            examples.append(request)
            return plan(request)

        suite = unittest.defaultTestLoader.loadTestsFromTestCase(test_planner_contract.PlannerContract)
        with mock.patch.object(test_planner_contract, "plan", keep):
            result = suite.run(unittest.TestResult())
        self.assertTrue(result.wasSuccessful())
        self.assertGreater(len(examples), 100)

        self.store.answer(self.heard("stereo"), self.heard("second-dub"), "other", "owner")
        names = {("cut-a", "dub-a"): "stereo", ("cut-a", "dub-b"): "second-dub"}

        def split(revision):
            track = self.track[names.get(revision.source, "changed-cut")]
            return track, Stages(revision.recognition, revision.transcript, revision.correction, revision.render)

        media, before = files(), test_identities.dump(self.store.db)
        with no_outside_calls():
            for request in examples:
                state = {f.name: getattr(request, f.name) for f in dataclasses.fields(request)}
                track, stages = split(state.pop("desired")) if request.desired else (None, V1)
                state.pop("desired", None)
                if old := request.published:
                    state["published"] = Published(*split(old.revision), old.digest, old.generation)
                for _ in range(2):
                    try:
                        expected = plan(request)
                    except ValueError:
                        with self.assertRaises(ValueError):
                            explain(self.store, track, stages, **state)
                    else:
                        self.assertEqual(explain(self.store, track, stages, **state), expected)
        self.assertEqual(files(), media)
        self.assertEqual(test_identities.dump(self.store.db), before)

    def test_planner_has_no_way_to_act(self):
        for name in ("subprocess", "socket", "os", "sqlite3"):
            self.assertFalse(hasattr(planner, name))
