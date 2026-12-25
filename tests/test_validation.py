"""C24. A well-formed subtitle can still belong to another performance."""

from unittest import mock

from captionarr import formats, planner, recognition, render, repair, signs, speech, validation
from captionarr.planner import Delivery, Request, Revision, Track
from captionarr.recognition import Word
from tests.test_recognition import Fresh, SECRET, video

OLD = Revision("cut", "dub", "model", "words", "text", "old")
NEW = Revision("cut", "dub", "model", "words", "text", "new")


def planned(**changes):
    fields = dict(locator="synthetic", desired=NEW, published=Delivery(OLD, "prior", 1), installed="prior",
                  generation=1, saved_render="prior", words_available=True, corrections_available=True)
    return planner.plan(Request(**(fields | changes)))


class Validation(Fresh):
    def setUp(self):
        super().setUp()
        self.track = Track(self.source, 1)
        self.transcript = self.heard()
        self.data = self.rendered(self.transcript)

    def rendered(self, transcript, decisions=()):
        words = recognition.words_of(self.store, transcript)
        shown = render.shown(words, readings=repair.readings(self.store, transcript, decisions))
        return render.ass(render.cues(shown, duration=20))

    def check(self, **changes):
        args = dict(track=self.track, transcript=self.transcript, plan=planned(), data=self.data,
                    duration=20, findings=(), attempts=0)
        return validation.check(self.store, **(args | changes))

    def test_a_file_that_skips_silence_is_checked_with_the_measured_silence(self):
        words = recognition.words_of(self.store, self.transcript)
        layout, silence = render.Layout(skip_silence=False), [0.1] * len(words)
        moved = render.ass(render.cues(render.shown(render.voiced(words, silence)), duration=20))
        self.assertNotEqual(moved, self.data)
        with mock.patch.object(speech, "silence_of", return_value=silence):
            self.assertEqual(self.check(data=moved).reason, "verified")
            self.assertEqual(self.check(data=self.data).reason, "invalid_output")
            self.assertEqual(self.check(data=self.data, layout=layout).reason, "verified")
            self.assertEqual(self.check(data=moved, layout=layout).reason, "invalid_output")
        self.assertEqual(self.check().reason, "verified")  # unknown silence moves nothing
        self.assertEqual(self.check(layout=render.Layout(skip_silence=1)).reason, "invalid_output")

    def test_valid_bytes_for_another_stream_cannot_publish(self):
        other = self.store.record(self.root / "b.mkv", video(picture="other", sound="new")).source
        result = self.check(track=Track(other, 1))
        self.assertEqual((result.work, result.reason), ("hold", "wrong_stream"))

    def test_unknown_performance_and_missing_inputs_fail_closed(self):
        other = self.store.record(self.root / "other.mkv", video(sound="unknown")).source
        self.assertEqual(self.check(track=Track(other, 1)).reason, "unverified_stream")
        for change in (dict(track=None), dict(transcript=999), dict(decisions=(999,)),
                       dict(duration=float("nan")), dict(duration=0)):
            with self.subTest(change=change):
                self.assertEqual(self.check(**change).reason, "missing_input")

    def test_a_doubt_is_optional_and_does_not_leak_text(self):
        doubt = repair.Doubt(1, 1, "name", (repair.Candidate("Fable", "glossary"),))
        ids = repair.settle(self.store, self.transcript, [doubt], None)
        result = self.check(decisions=tuple(ids))
        self.assertEqual((result.work, result.reason, result.review), ("publish", "minor_doubt", (1,)))
        self.assertNotIn(SECRET, repr(result))
        self.assertEqual(self.check().reason, "verified")

    def test_only_the_selected_reading_can_be_published(self):
        from tests.test_repair import Made

        doubt = repair.Doubt(1, 1, "name", (repair.Candidate("Fable", "glossary"),))
        ids = tuple(repair.settle(self.store, self.transcript, [doubt], Made(repair.Answer(0, "matches"))))
        self.assertEqual(self.check(decisions=ids).reason, "invalid_output")
        self.assertEqual(self.check(decisions=ids, data=self.rendered(self.transcript, ids)).work, "publish")

    def test_truncated_tampered_empty_and_control_bytes_block_even_with_a_recovery_request(self):
        for data in (b"", self.data[:-1], self.data * 2, self.data.replace(b"Hold", b"wait")):
            result = self.check(data=data, findings=("coverage",))
            self.assertEqual((result.work, result.reason), ("hold", "invalid_output"))
        bad = self.heard(words=[Word("bad\x00text", 1, 2)])
        self.assertEqual(self.check(transcript=bad, data=self.rendered(bad)).reason, "invalid_output")

    def test_signs_are_checked_like_the_dialogue(self):
        found = signs.Found((signs.Line("sign", 0, 1999, "Bakery"), signs.Line("lyric", 0, 3000, "The river")), {})
        words = recognition.words_of(self.store, self.transcript)
        cues = render.cues(render.shown(words), duration=20)
        data = signs.ass(cues, signs.place(found.lines, cues, 20)[0])
        top = signs.keep(self.store, self.source, 0, found)
        self.assertEqual(self.check(data=data, top=top).reason, "verified")
        self.assertEqual(self.check(data=data).reason, "invalid_output")  # signs that nobody announced
        self.assertEqual(self.check(top=top).reason, "invalid_output")  # announced, and not in the file
        self.assertEqual(self.check(data=data.replace(b"Bakery", b"Banker"), top=top).reason, "invalid_output")
        self.assertEqual(self.check(data=data, top=top, format="srt").reason, "invalid_format")
        silent = self.heard(words=[])
        alone = signs.ass([], signs.place(found.lines, [], 20)[0])
        self.assertEqual(self.check(transcript=silent, data=alone, top=top).reason, "coverage")  # signs are no speech
        other = self.store.record(self.root / "other.mkv", video(picture="again")).source
        for wrong in (99, True, "1", signs.keep(self.store, other, 0, found)):
            self.assertEqual(self.check(data=data, top=wrong).reason, "missing_input")

    def test_first_correction_is_bounded_across_findings_and_retains_verified_bytes(self):
        before = self.dump()
        for reason in ("coverage", "repetition", "hallucination", "sync"):
            result = self.check(findings=(reason,))
            self.assertEqual((result.work, result.reason, result.visible), ("recover", reason, "previous"))
            self.assertTrue(result.action)
            again = self.check(findings=(reason,), attempts=1)
            self.assertEqual((again.work, again.visible), ("hold", "previous"))
            self.assertIn("manually", again.action)
        self.assertEqual(self.check(attempts=1).work, "publish")
        self.assertEqual(self.dump(), before)

    def test_unassessed_or_unknown_findings_are_never_clean(self):
        for change in (dict(findings=None), dict(findings=("ignore",)), dict(attempts=-1), dict(attempts=True)):
            self.assertEqual(self.check(**change).reason, "incomplete_assessment")

    def test_missing_words_and_impossible_times(self):
        for words, reason in (([], "coverage"), ([Word("wait", None, None)], "sync"),
                              ([Word("wait", 21, 22)], "sync")):
            result = self.check(transcript=self.heard(words=words))
            self.assertEqual((result.work, result.reason), ("recover", reason))

    def heard_and_rendered(self, words, offset=0.0):
        """The check of these words in a video of 20 seconds of its own."""
        name = f"{offset} {words}"
        source = self.store.record(self.root / "own.mkv", video(picture=name, sound=name, offset=offset)).source
        heard = self.heard(source=source, words=words)
        data = render.ass(render.cues(render.shown(recognition.words_of(self.store, heard)), duration=20))
        return self.check(track=Track(source, 1), transcript=heard, data=data)

    def test_the_last_hundredth_must_fit_the_picture(self):
        words = [Word("Exit", 3.1, 4.35)]
        heard = self.heard(words=words)
        for duration, end in ((4.34999, 434), (4.35, 435), (4.351, 435)):
            with self.subTest(duration=duration):
                cues = render.cues(render.shown(words), duration=duration)
                self.assertEqual(cues[-1].end, end)
                for kind, data in (("ass", render.ass(cues)), ("srt", formats.srt(cues))):
                    check = self.check(transcript=heard, data=data, format=kind, duration=duration)
                    self.assertEqual(check.reason, "verified")
                    if duration == 4.35:
                        short = self.check(transcript=heard, data=data, format=kind, duration=4.34999)
                        self.assertEqual(short.reason, "invalid_output")

    def test_a_short_word_that_is_shown_a_little_late_is_no_drift(self):
        words = [Word("wait", 1.0, 1.25), Word("what?", 1.27, 1.42), Word("go.", 1.42, 1.58)]
        late = render.cues(render.shown(words), duration=20)[1]
        self.assertGreater(late.start, 158)  # the renderer lets the cue before it be read
        self.assertEqual(self.heard_and_rendered(words).reason, "verified")

    def test_sound_may_start_before_the_picture_and_end_after_it(self):
        self.assertEqual(self.heard_and_rendered([Word("Hey.", 0.0, 0.4)], offset=-0.043).reason, "verified")
        self.assertEqual(self.heard_and_rendered([Word("Bye.", 19.6, 20.02)]).reason, "verified")

    def test_only_many_words_outside_the_picture_stop_it(self):
        inside = [Word("yes", n * 0.3, n * 0.3 + 0.2) for n in range(49)]
        after = [Word("late", 20 + n * 0.3, 20.2 + n * 0.3) for n in range(2)]
        self.assertEqual(self.heard_and_rendered(inside + after[:1]).work, "publish")
        self.assertEqual(self.heard_and_rendered(inside[1:] + after[:1]).reason, "sync")
        self.assertEqual(self.heard_and_rendered(inside + after).reason, "sync")
        self.assertEqual(self.heard_and_rendered([Word("early", 0, 0.5), Word("yes", 3, 4)], offset=-1).reason, "sync")

    def test_impossible_audio_endpoints_cannot_hide_in_the_picture_share(self):
        inside = [Word("yes", n * 0.3, n * 0.3 + 0.2) for n in range(49)]
        for words in (inside + [Word("far", 600, 601)], [Word("long", 19.9, 601)],
                      [Word("early", -5, 0.1)], [Word("late", 19.9, 20.251)]):
            with self.subTest(start=words[-1].start):
                transcript = self.heard(words=words)
                data = self.rendered(transcript)
                for attempts, expected in enumerate(("recover", "hold")):
                    result = self.check(transcript=transcript, data=data, attempts=attempts)
                    self.assertEqual((result.work, result.reason), (expected, "sync"))

    def test_sound_can_extend_beyond_picture_up_to_its_own_end(self):
        source = self.store.record(self.root / "long.mkv", video(offset=-0.5, end=24, sound="long")).source
        inside = [Word("yes", 0.5 + n * 0.3, 0.7 + n * 0.3) for n in range(49)]
        for end, expected in ((24.25, "publish"), (24.26, "recover")):
            transcript = self.heard(source=source, words=inside + [Word("end", 23, end)], chunks=None)
            result = self.check(track=Track(source, 1), transcript=transcript, data=self.rendered(transcript))
            self.assertEqual(result.work, expected)

    def test_review_names_every_open_word_and_no_answered_one(self):
        from tests.test_repair import Made

        doubt = repair.Doubt(0, 1, "name", (repair.Candidate("Fable", "glossary"),))
        for chooser, marked in (
            (None, (0, 1)),
            (Made(repair.Unavailable()), (0, 1)),
            (Made(repair.Answer(9, "no such")), (0, 1)),
            (Made(repair.Answer(None, "heard right")), ()),
            (Made(repair.Answer(0, "known")), ()),
        ):
            with self.subTest(marked=marked):
                self.transcript = self.heard()
                ids = repair.settle(self.store, self.transcript, [doubt], chooser)
                got = self.check(decisions=tuple(ids), data=self.rendered(self.transcript, ids))
                self.assertEqual((got.work, got.review), ("publish", marked))

    def test_stammer_is_preserved_and_a_long_word_can_be_reviewed(self):
        heard = self.heard(words=[Word("no", 1, 1.5), Word("no", 1.5, 2), Word("no", 2, 10.6)])
        data = self.rendered(heard)
        self.assertEqual(data.count(b"no"), 3)
        result = self.check(transcript=heard, data=data)
        self.assertEqual((result.work, result.review), ("publish", (2,)))

    def test_never_replace_an_edit_finish_a_pending_write_or_skip_restoration(self):
        before = self.dump()
        for changes, reason, visible in (
            (dict(installed="edit"), "changed_outside", "unknown"),
            (dict(pending=True), "interrupted", "previous"),
            (dict(owned=False), "not_owned", "unknown"),
            (dict(generation=2), "superseded", "unknown"),
            (dict(source_state="incomplete_video"), "incomplete_video", "previous"),
            (dict(desired=OLD, installed=None), "missing", "nothing"),
        ):
            result = self.check(plan=planned(**changes), findings=("sync",))
            self.assertEqual((result.work, result.reason, result.visible), ("hold", reason, visible))
            self.assertTrue(result.action)
        self.assertEqual(self.dump(), before)

    def test_incompatible_prior_is_not_presented_as_a_fallback(self):
        other = Revision("other", "dub", "model", "words", "text", "new")
        result = self.check(plan=planned(desired=other, ready="text"), data=b"")
        self.assertEqual((result.work, result.visible), ("hold", "incompatible"))
