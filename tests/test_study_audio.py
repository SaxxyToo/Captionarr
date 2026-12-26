"""C33 study driver: manifest, draw, scoring helpers; no model and no network."""

import contextlib
import io
import json
import pathlib
import tempfile
import unittest

from captionarr.recognition import Word
from tools import study_audio


def manifest_episode(i, show, channels=2, offset=False):
    return {
        "id": f"ep{i:03d}", "show": show, "video": f"v{i}.mkv", "stream": 1, "channels": channels,
        "reference": f"r{i}.ass", "styles": None, "fps": 23.976, "offset": offset,
    }


class ManifestTest(unittest.TestCase):
    def test_loads_and_sorts_by_id_and_refuses_bad_input(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "m.json"
            good = [manifest_episode(2, 1), manifest_episode(1, 1)]
            path.write_text(json.dumps(good), encoding="utf-8")
            self.assertEqual([e["id"] for e in study_audio.load_manifest(path)], ["ep001", "ep002"])
            for bad in (
                {"id": "a"},
                [{**manifest_episode(1, 1), "id": ""}],
                [manifest_episode(1, 1), manifest_episode(1, 1)],
                [{**manifest_episode(1, 1), "channels": True}],
            ):
                path.write_text(json.dumps(bad), encoding="utf-8")
                with self.subTest(bad=bad), self.assertRaises(study_audio.InvalidInput):
                    study_audio.load_manifest(path)
            with self.assertRaises(study_audio.InvalidInput):
                study_audio.load_manifest(pathlib.Path(folder) / "missing.json")


class DrawTest(unittest.TestCase):
    def test_draw_is_four_per_show_six_channel_only_for_d_and_n_adds_stereo_only_shows(self):
        episodes = []
        n = 0
        for show in range(1, 14):
            six = show <= 7
            count = 3 if show == 13 else 6
            for _ in range(count):
                n += 1
                episodes.append(manifest_episode(n, show, channels=6 if six else 2))
        # One show has both kinds: show 5 has 3 stereo episodes too.
        for _ in range(3):
            n += 1
            episodes.append(manifest_episode(n, 5, channels=2))
        n_ids, d_ids = study_audio.draw(episodes)
        self.assertEqual(len(d_ids), 28)
        self.assertEqual(len(n_ids), 28 + 4 * 5 + 3)  # six stereo-only shows, one with 3
        self.assertTrue(set(d_ids) <= set(n_ids))
        by_id = {e["id"]: e for e in episodes}
        self.assertTrue(all(by_id[i]["channels"] >= 6 and by_id[i]["show"] <= 7 for i in d_ids))
        self.assertEqual(d_ids, [i for i in n_ids if by_id[i]["show"] <= 7])
        self.assertEqual(study_audio.draw(episodes), (n_ids, d_ids))


class ScoreHelpersTest(unittest.TestCase):
    def test_reference_ass_and_arm_scores(self):
        words = [Word("Hello", 1.0, 1.5), Word("world", 1.6, 2.0)]
        silence = [0.0, 0.0]
        ref = study_audio.candidate_ass(words, silence, 23.976, 5.0)
        track = study_audio.reference_track(ref)
        self.assertIsNotNone(track.words)
        self.assertEqual(len(track.words), 2)
        counts, correct = study_audio.score_words(words, silence, ref, None, 23.976, 5.0)
        self.assertEqual(counts["words"]["reference"], 2)
        self.assertEqual(correct, {0, 1})
        wrong = [Word("Hello", 1.0, 1.5), Word("word", 1.6, 2.0)]
        _, correct_wrong = study_audio.score_words(wrong, silence, ref, None, 23.976, 5.0)
        self.assertEqual(len(correct - correct_wrong), 1)

    def test_quiet_beginnings_are_voiced_before_layout(self):
        """A quiet first word must move with render.voiced, or every cue start is 0.4 s early (the reviewer's case)."""
        words, silence = [], []
        for i in range(60):
            base = i * 2.0
            words += [Word("word", base, base + 0.6), Word("two", base + 0.8, base + 1.2)]
            silence += [0.4, 0.0]
        ref = study_audio.candidate_ass(words, silence, 23.976, 130.0)
        voiced, _ = study_audio.score_words(words, silence, ref, None, 23.976, 130.0)
        unvoiced, _ = study_audio.score_words(words, [0.0] * len(words), ref, None, 23.976, 130.0)
        self.assertEqual(voiced["agreement"]["starts_near"], voiced["agreement"]["starts"])
        self.assertLess(unvoiced["agreement"]["starts_near"], unvoiced["agreement"]["starts"] // 4)

    def test_nobody_stretches_and_words_inside_them(self):
        from types import SimpleNamespace
        cards = [SimpleNamespace(start=1.0, end=2.0), SimpleNamespace(start=5.0, end=6.0)]
        spans = study_audio.nobody_spans(cards, 10.0)
        self.assertEqual(spans, [(2.5, 4.5), (6.5, 9.5)])
        words = [Word("a", 3.5, 3.8), Word("b", 7.0, 7.2), Word("c", 4.7, 4.9)]
        self.assertEqual(study_audio.words_in(words, spans), 2)

    def test_judge_applies_stop_rules_guard_and_benefit(self):
        comp = {"episodes": 20, "wer_delta_points": -0.5, "wer_ci95": [-0.9, -0.1], "fixed": 5, "broken": 0}
        out = study_audio.judge(comp, 90.7, 91.0, 5, study_audio.STOPS["d_vs_t"])
        self.assertEqual(out["outcome"], "measured benefit")
        self.assertTrue(out["benefit"] and out["guard"] and not out["starts_regression"])
        self.assertEqual(study_audio.judge({**comp, "fixed": 0, "broken": 4}, 90.0, 91.0, 5,
                                           study_audio.STOPS["d_vs_t"])["outcome"], "rejected")
        self.assertFalse(study_audio.judge({**comp}, 90.0, 91.0, 3, study_audio.STOPS["d_vs_t"])["can_judge"])
        self.assertEqual(study_audio.judge({**comp, "wer_delta_points": 0.1, "wer_ci95": [-0.1, 0.3]},
                                           90.0, 91.0, 5, study_audio.STOPS["d_vs_t"])["outcome"],
                         "no measured benefit")

    def test_bootstrap_interval_and_summary(self):
        pairs = [(1, 10, 100, 12, 100), (1, 8, 100, 9, 100), (2, 5, 100, 5, 100), (2, 6, 100, 7, 100)]
        ci = study_audio.bootstrap_wer(pairs, draws=200)
        self.assertEqual(len(ci), 2)
        self.assertLessEqual(ci[0], ci[1])
        self.assertEqual(study_audio.bootstrap_wer([(1, 5, 100, 5, 100)] * 3, draws=50), [0.0, 0.0])
        rec = {
            "offset": False,
            "t": {
                "words": {"reference": 10, "wrong": 1, "missing": 0, "extra": 0},
                "agreement": {"starts": 2, "starts_near": 1, "ends": 2, "ends_near": 1, "offset_ms": 0.0},
                "layout": {"cards": 2, "over_20_per_second": 1},
            },
        }
        out = study_audio.summarize([rec], "t")
        self.assertEqual(out["wer"], 10.0)
        self.assertEqual(out["starts_near"], 50.0)
        self.assertEqual(out["over_20_per_second"], 50.0)

    def test_draw_command_prints_ids_only(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "m.json"
            path.write_text(json.dumps([manifest_episode(1, 1, 6), manifest_episode(2, 2, 2)]), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(study_audio.main([str(path), "--draw"]), 0)
            got = json.loads(out.getvalue())
            self.assertEqual(set(got), {"n", "d"})
            self.assertEqual(sorted(got["n"]), ["ep001", "ep002"])
            self.assertEqual(got["d"], ["ep001"])


if __name__ == "__main__":
    unittest.main()
