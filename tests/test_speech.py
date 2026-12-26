"""C21: a speech pass goes on where it stopped, and its words are those of one that never did. Tones, not speech."""

import array
import contextlib
import dataclasses
import json
import math
import pathlib
import subprocess
import tempfile
import unittest
import wave
from unittest import mock

from captionarr import jobs, recognition, speech
from captionarr.observe import Unusable, observe
from captionarr.migrations import MIGRATIONS, SIGNALS, SILENCE
from captionarr.recognition import Request, Word
from captionarr.speech import Limits, Passage
from captionarr.store import Store, StoreError, migrate

SECRET = "Zyphquorl"
TONES = [(0.5, 1.0), (1.4, 2.0), (3.1, 3.6), (5.2, 5.9), (6.3, 7.0), (18.2, 18.8), (19.1, 19.6), (22.0, 23.0)]
LENGTH = 24.0


def sound(path, tones=TONES, pitch=440, rate=16000):
    out = array.array("h", bytes(2 * round(rate * LENGTH)))
    for a, b in tones:
        for i in range(round(a * rate), round(b * rate)):
            out[i] = round(9000 * math.sin(2 * math.pi * pitch * i / rate))
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, rate, 0, "NONE", ""))
        f.writeframes(out.tobytes())


class Stopped(Exception):
    pass


class Tones:
    """A recogniser that hears a word wherever it is not silent. ``stop`` is the piece at which it breaks down."""

    def __init__(self, stop=None, **changes):
        self.asked = Request("tones 1", "made-up", "1", "en", f"Names: {SECRET}", {}, {"beam": 5})
        self.asked = dataclasses.replace(self.asked, **changes)
        self.stop, self.heard = stop, []

    def request(self):
        return self.asked

    def hear(self, samples):
        if len(self.heard) == self.stop:
            raise Stopped
        self.heard.append(len(samples))
        values, step, words, start = array.array("h", samples), speech.RATE // 100, [], None
        loud = [max(map(abs, values[n : n + step])) > 1000 for n in range(0, len(values), step)]
        for n, on in enumerate([*loud, False]):
            if on and start is None:
                start = n
            elif not on and start is not None:
                words.append(Word(f"{SECRET}-{n - start}", start / 100, n / 100, 0.5))
                start = None
        return words


@mock.patch.multiple(speech, PIECE=6, LOOK=3)
class Speech(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = pathlib.Path(folder.name)
        sound(cls.root / "a.wav")
        sound(cls.root / "b.wav", pitch=600)
        cls.video, cls.seen = cls.make("Re: a.mkv", "a.wav")

    @classmethod
    def make(cls, name, audio, *more, late=0):
        path = cls.root / name
        run = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i", f"color=s=16x16:r=10:d={LENGTH + late}"]
        run += ["-itsoffset", str(late), "-i", str(cls.root / audio), "-map", "0", "-map", "1", *more]
        subprocess.run([*run[:-len(more) or None], "-c:v", "ffv1", "-c:a", "flac", *more, f"file:{path}"], check=True)
        return path, observe(path)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = pathlib.Path(folder.name)
        self.state = self.folder / "state"
        self.store = Store(self.state)
        self.addCleanup(lambda: self.store.close())
        self.source = self.store.record(self.video, self.seen).source

    def hear(self, recognizer, video=None, seen=None, source=None, **more):
        at = (source or self.source, 0, video or self.video, seen or self.seen)
        return speech.transcribe(self.store, *at, recognizer, **more)

    def result(self, transcript, store=None):
        store = store or self.store
        return recognition.words_of(store, transcript), recognition.chunks_of(store, transcript)

    def count(self, table):
        return self.store.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]

    def control(self):
        """The result of a run that was never stopped, in a store of its own."""
        with contextlib.closing(Store(self.folder / "control")) as store:
            source = store.record(self.video, self.seen).source
            return self.result(speech.transcribe(store, source, 0, self.video, self.seen, Tones()), store)

    def test_every_tone_is_heard_once_at_its_time(self):
        words, chunks = self.result(self.hear(Tones()))
        self.assertEqual(len(words), len(TONES))
        for w, (start, end) in zip(words, TONES, strict=True):
            self.assertAlmostEqual(w.start, start, delta=0.02)
            self.assertAlmostEqual(w.end, end, delta=0.02)
        self.assertGreater(len(chunks), 3)
        self.assertEqual((chunks[0].start, round(chunks[-1].end, 1)), (0.0, LENGTH))
        self.assertTrue(all(a.end == b.start for a, b in zip(chunks, chunks[1:])))
        self.assertTrue(any(all(w.chunk != n for w in words) for n in range(len(chunks))))  # one without speech
        self.assertFalse(any(a < c.start < b for c in chunks for a, b in TONES))  # never cut inside a word

    def test_it_goes_on_at_the_first_missing_piece(self):
        for stop in (1, 2, 3):
            with self.subTest(stop):
                asked = {"language": f"en-{stop}"}
                first, second = Tones(stop, **asked), Tones(**asked)
                with self.assertRaises(Stopped):
                    self.hear(first)
                self.store.close()
                self.store = Store(self.state)
                runs = self.count("run")
                transcript = self.hear(second)
                self.assertEqual(self.count("run"), runs)
                self.assertEqual(self.result(transcript), self.control())
                self.assertEqual(len(first.heard), stop)
                self.assertEqual(len(first.heard) + len(second.heard), len(self.control()[1]))

    def test_a_crash_right_before_the_end_repeats_nothing(self):
        with mock.patch("captionarr.recognition.finish", side_effect=Stopped), self.assertRaises(Stopped):
            self.hear(Tones())
        again = Tones()
        self.assertEqual(self.result(self.hear(again)), self.control())
        self.assertEqual(again.heard, [])

    def test_a_finished_run_is_used_again_unless_a_fresh_one_is_wanted(self):
        first = self.hear(Tones())
        silent = Tones()
        self.assertEqual(self.hear(silent), first)
        self.assertEqual(silent.heard, [])
        fresh = Tones()
        self.assertNotEqual(self.hear(fresh, fresh=True), first)
        self.assertGreater(len(fresh.heard), 3)

    def test_a_fresh_run_does_not_take_over_old_pieces(self):
        with self.assertRaises(Stopped):
            self.hear(Tones(2))
        fresh = Tones()
        self.hear(fresh, fresh=True)
        self.assertEqual(len(fresh.heard), len(self.control()[1]))

    def test_another_sound_or_setting_starts_from_nothing(self):
        with self.assertRaises(Stopped):
            self.hear(Tones(2))
        whole = len(self.control()[1])
        for changes in ({"model": "other"}, {"revision": "2"}, {"prompt": ""}, {"settings": {"beam": 1}}):
            with self.subTest(changes):
                other = Tones(**changes)
                self.hear(other)
                self.assertEqual(len(other.heard), whole)
        video, seen = self.make("b.mkv", "b.wav")
        other = Tones()
        self.hear(other, video, seen, self.store.record(video, seen).source)
        self.assertEqual(len(other.heard), whole)
        with mock.patch.object(speech, "PIECE", 7):
            other = Tones()
            _, chunks = self.result(self.hear(other))
            self.assertEqual(len(other.heard), len(chunks))

    def test_pieces_of_other_sound_are_not_used(self):
        with self.assertRaises(Stopped):
            self.hear(Tones(2))
        decoded = speech._decode
        with mock.patch.object(speech, "_decode", lambda *a: b"\1\0" + decoded(*a)[2:]):  # one sample differs
            other = Tones()
            self.hear(other)
        self.assertEqual(len(other.heard), len(self.control()[1]))

    def test_an_input_that_is_not_known_is_never_resumed(self):
        with self.assertRaises(Stopped):
            self.hear(Tones(2, revision=None))
        again = Tones(revision=None)
        self.hear(again)
        self.assertEqual(len(again.heard), len(self.control()[1]))

    def test_another_file_with_the_same_sound_goes_on(self):
        with self.assertRaises(Stopped):
            self.hear(Tones(2))
        moved, seen = self.make("moved.mkv", "a.wav", "-metadata:s:a:0", "language=eng")
        again = Tones()
        self.hear(again, moved, seen, self.store.record(moved, seen).source)
        self.assertEqual(len(again.heard), len(self.control()[1]) - 2)

    def test_the_same_sound_at_another_time_starts_from_nothing(self):
        with self.assertRaises(Stopped):
            self.hear(Tones(2))
        video, seen = self.make("late.mkv", "a.wav", late=2)
        other = Tones()
        words, _ = self.result(self.hear(other, video, seen, self.store.record(video, seen).source))
        self.assertEqual(len(other.heard), len(self.control()[1]))
        self.assertAlmostEqual(words[0].start, TONES[0][0] + 2, delta=0.1)

    def test_the_newest_run_goes_on(self):
        for stop, fresh in ((1, False), (3, True)):
            with self.assertRaises(Stopped):
                self.hear(Tones(stop), fresh=fresh)
        again = Tones()
        self.hear(again)
        self.assertEqual(len(again.heard), len(self.control()[1]) - 3)

    def test_a_late_stream_and_a_gap_keep_the_times(self):
        video, seen = self.make("late.mkv", "a.wav", late=2)
        words, _ = self.result(self.hear(Tones(), video, seen, self.store.record(video, seen).source))
        self.assertAlmostEqual(words[0].start, TONES[0][0] + 2, delta=0.1)
        self.assertAlmostEqual(words[-1].end, TONES[-1][1] + 2, delta=0.1)
        source = self.store.record(video, seen).source
        words, _ = self.result(self.hear(Tones(), video, seen, source, spans=[(3.2, 4.5)]))  # of the picture
        self.assertEqual([round(w.start, 1) for w in words], [3.4])
        # Without the packets between 8 and 17 seconds, where nobody speaks.
        gap = self.root / "gap.mkv"
        run = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(self.video), "-map", "0", "-c", "copy"]
        subprocess.run([*run, "-bsf:a", "noise=drop=between(pts*tb\\,8\\,17)", str(gap)], check=True)
        seen = observe(gap)
        words, _ = self.result(self.hear(Tones(), gap, seen, self.store.record(gap, seen).source))
        self.assertEqual(len(words), len(TONES))
        for w, (start, _) in zip(words, TONES, strict=True):
            self.assertAlmostEqual(w.start, start, delta=0.12)

    def test_samples_that_an_encoder_put_in_front_do_not_move_the_words(self):
        for late, more in ((0, []), (2, []), (0, ["-output_ts_offset", "10"])):  # the last clock does not start at 0
            video, seen = self.make("aac.mkv", "a.wav", "-c:a", "aac", *more, late=late)
            source = self.store.record(video, seen).source
            words, _ = self.result(self.hear(Tones(), video, seen, source, fresh=True))
            self.assertEqual(len(words), len(TONES))
            for w, (start, _) in zip(words, TONES, strict=True):
                self.assertAlmostEqual(w.start, start + late, delta=0.021)

    def test_surround_is_heard_in_the_centre(self):
        pan = "pan=5.1|FL=c0|FC=c0|FR=0*c0|LFE=0*c0|BL=0*c0|BR=0*c0"
        video, seen = self.make("surround.mkv", "a.wav", "-af", pan)
        source = self.store.record(video, seen).source
        transcript = self.hear(Tones(), video, seen, source)
        self.assertEqual(len(self.result(transcript)[0]), len(TONES))
        self.assertEqual(recognition.request_of(self.store, transcript).preprocessing["channel"], "centre")
        video, seen = self.make("sides.mkv", "a.wav", "-af", pan.replace("FC=c0", "FC=0*c0"))
        transcript = self.hear(Tones(), video, seen, self.store.record(video, seen).source)
        self.assertEqual(self.result(transcript)[0], [])

    def test_today_s_request_identity_is_fixed(self):
        stereo = recognition.request_of(self.store, self.hear(Tones()))
        self.assertEqual(stereo.preprocessing, {"rate": 16000, "channel": "all", "gaps": "silence"})
        pan = "pan=5.1|FL=c0|FC=c0|FR=0*c0|LFE=0*c0|BL=0*c0|BR=0*c0"
        video, seen = self.make("surround-id.mkv", "a.wav", "-af", pan)
        source = self.store.record(video, seen).source
        surround = recognition.request_of(self.store, self.hear(Tones(), video, seen, source))
        self.assertEqual(surround.preprocessing, {"rate": 16000, "channel": "centre", "gaps": "silence"})

    def test_a_downmix_treatment_mixes_every_channel(self):
        pan = "pan=5.1|FL=c0|FC=0*c0|FR=c0|LFE=0*c0|BL=0*c0|BR=0*c0"
        video, seen = self.make("sides-only.mkv", "a.wav", "-af", pan)
        source = self.store.record(video, seen).source
        today = self.hear(Tones(), video, seen, source)
        self.assertEqual(self.result(today)[0], [])
        down = self.hear(Tones(), video, seen, source, treatment=speech.Treatment(channel="all"))
        self.assertEqual(len(self.result(down)[0]), len(TONES))
        self.assertEqual(recognition.request_of(self.store, today).preprocessing["channel"], "centre")
        self.assertEqual(recognition.request_of(self.store, down).preprocessing["channel"], "all")
        self.assertEqual(speech.known(self.store, source, 0, seen, Tones(), treatment=speech.Treatment(channel="all")), down)
        self.assertEqual(speech.known(self.store, source, 0, seen, Tones()), today)

    def test_loudness_treatment_gets_a_key_and_applies_one_gain(self):
        plain = recognition.request_of(self.store, self.hear(Tones()))
        self.assertNotIn("loudness", plain.preprocessing)
        heard = self.hear(Tones(), treatment=speech.Treatment(loudness=-23.0))
        req = recognition.request_of(self.store, heard)
        self.assertEqual(req.preprocessing["loudness"], {"target": -23.0, "peak": -1.0})
        with tempfile.TemporaryDirectory() as folder:
            before = speech._decode(self.video, self.seen, 0, folder, "all")
        with tempfile.TemporaryDirectory() as folder:
            after = speech._decode(self.video, self.seen, 0, folder, "all", -23.0)
        self.assertEqual(len(before), len(after))
        self.assertNotEqual(before, after)
        self.assertLessEqual(max(abs(x) for x in array.array("h", after)), 32767)
        with self.assertRaisesRegex(StoreError, "loudness target"):
            self.hear(Tones(), treatment=speech.Treatment(loudness=math.nan))

    def test_an_unknown_or_impossible_treatment_is_refused(self):
        before = self.count("run")
        for treatment in (speech.Treatment(channel="mono"), speech.Treatment(channel="centre")):
            with self.subTest(treatment), self.assertRaisesRegex(StoreError, "treatment|centre"):
                self.hear(Tones(), treatment=treatment)
        self.assertEqual(self.count("run"), before)

    def test_windows_only(self):
        ears = Tones()
        words, chunks = self.result(self.hear(ears, spans=[(1.2, 2.5), (18.0, 20.0), (23.5, 99.0)]))
        self.assertEqual([(c.start, round(c.end, 1)) for c in chunks], [(1.2, 2.5), (18.0, 20.0), (23.5, LENGTH)])
        self.assertEqual([round(w.start, 1) for w in words], [1.4, 18.2, 19.1])
        whole = Tones()
        self.assertGreater(len(self.result(self.hear(whole))[0]), 3)  # the windows are not the whole

    def test_two_workers_that_finish_at_the_same_moment_get_one_transcript(self):
        finish, first = recognition.finish, []

        def late(*args):  # right before this one is written, a second worker does everything and is done
            with mock.patch("captionarr.recognition.finish", finish), contextlib.closing(Store(self.state)) as other:
                first.append(speech.transcribe(other, self.source, 0, self.video, self.seen, Tones()))
            return finish(*args)

        with mock.patch("captionarr.recognition.finish", late):
            self.assertEqual([self.hear(Tones())], first)
        self.assertEqual((self.count("run"), self.count("transcript")), (1, 1))
        with mock.patch("captionarr.recognition.finish", side_effect=StoreError("other")):
            with self.assertRaisesRegex(StoreError, "other"):
                self.hear(Tones(), fresh=True)

    def test_a_recogniser_cannot_hide_a_setting(self):
        sound = [{"preprocessing": {name: 1}} for name in ("rate", "channel", "gaps", "loudness")]
        for changes in ({"settings": {"pieces": "A"}}, *sound):
            ears = Tones(**changes)
            with self.subTest(changes), self.assertRaisesRegex(StoreError, "may not name"):
                self.hear(ears)
            self.assertEqual((ears.heard, self.count("run")), ([], 0))

    def test_a_window_without_sound_is_refused(self):
        for spans in ([(30, 31)], [(1, 2), (30, 31)], [(-2, -1), (1, 2)], [(LENGTH, LENGTH + 1)]):
            ears = Tones()
            with self.subTest(spans), self.assertRaisesRegex(StoreError, "window"):
                self.hear(ears, spans=spans)
            self.assertEqual((ears.heard, self.count("run")), ([], 0))

    def test_a_stream_that_is_not_there_is_refused(self):
        for position in (-1, 1):
            with self.subTest(position), self.assertRaisesRegex(StoreError, "stream"):
                speech.transcribe(self.store, self.source, position, self.video, self.seen, Tones())

    def test_windows_that_overlap_are_refused(self):
        for spans in ([(1, 3), (2, 4)], [(3, 4), (1, 2)], [(2, 1)], [(1, 1)], [(1, math.nan)], [(0, math.inf)]):
            with self.subTest(spans), self.assertRaises(StoreError):
                self.hear(Tones(), spans=spans)
        self.assertEqual(self.count("run"), 0)

    def test_two_workers_that_finish_one_run_get_one_transcript(self):
        done, calls = [], []

        def go_on():  # before decoding, before each piece, and before the end
            calls.append(1)
            if len(calls) == len(whole) + 2:
                run = self.store.db.execute("SELECT max(id) FROM run").fetchone()[0]
                done.append(recognition.finish(self.store, run, []))

        whole = self.control()[1]
        self.assertEqual([self.hear(Tones(), go_on=go_on)], done)

    def test_a_file_that_changed_is_not_heard(self):
        old = dataclasses.replace(self.seen, state=(0, 0, 0, 0))
        with self.assertRaises(Unusable):
            self.hear(Tones(), seen=old)
        video, seen = self.make("b.mkv", "b.wav")
        with self.assertRaises(StoreError):
            self.hear(Tones(), video, seen)
        with mock.patch.object(speech, "state", side_effect=[self.seen.state, (1,)]), self.assertRaises(Unusable):
            self.hear(Tones())
        self.assertEqual(self.count("run"), 0)

    def test_a_sound_of_the_wrong_length_is_refused(self):
        track = dataclasses.replace(self.seen.audio[0], end=LENGTH + 1)
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(Unusable):
            speech._decode(self.video, dataclasses.replace(self.seen, audio=(track,)), 0, folder, "all")

    def test_answers_that_cannot_be_right_are_refused(self):
        for word in (
            Word(" ", 0.1, 0.2),
            Word("a", 0.2, 0.1),
            Word("a", -1.0, 0.1),
            Word("a", 0.1, None),
            Word("a", 0.1, math.nan),
            Word("a", 50.0, 51.0),
            Word("a", 0.1, 0.2, 2.0),
            Word("a", 0.1, 0.2, "high"),
            Word("a\ud800", 0.1, 0.2),
        ):
            ears = Tones()
            ears.hear = lambda samples, word=word: [word]
            with self.assertRaises(StoreError) as caught:
                self.hear(ears)
            self.assertEqual(self.count("piece"), 0)
            self.assertNotIn("'a'", str(caught.exception))
        ears = Tones()
        ears.hear = lambda samples: [Word("a", 0.1, 60.0), Word("b", None, None)]
        words, chunks = self.result(self.hear(ears))
        self.assertEqual(words[0].end, chunks[0].end)  # a little too long is cut
        self.assertIsNone(words[1].start)

    def test_signals_stay_beside_their_words_and_change_nothing(self):
        class Unsure(Tones):
            """Says of every word how sure it is, and that a piece ends without speech."""

            def hear(self, samples):
                for n, w in enumerate(super().hear(samples)):
                    yield w
                    yield Passage(w.start, w.end, 0.1, 1.1, -0.3, 0.6 if n else 0.0)
                yield Passage(0.0, 99.0, 0.95, 0.5, -1.5, None)

        plain = self.hear(Tones())
        self.assertEqual(speech.passages_of(self.store, plain), [])  # it said nothing, which is not "sure"
        self.assertEqual(self.hear(Unsure()), plain)  # the same question, so old speech is used again
        with self.assertRaises(Stopped):
            self.hear(Unsure(2), fresh=True)
        heard = self.hear(Unsure())
        self.assertEqual(heard, plain)
        heard = self.hear(Unsure(), fresh=True)
        self.assertEqual(self.result(heard), self.result(plain))
        words, chunks = self.result(heard)
        found = speech.passages_of(self.store, heard)
        spoken = [p for p in found if p.words[0] < p.words[1]]
        self.assertEqual([p.words for p in spoken], [(n, n + 1) for n in range(len(words))])
        for p, w in zip(spoken, words, strict=True):
            self.assertAlmostEqual(p.start, w.start)
            self.assertAlmostEqual(p.end, w.end)
        self.assertIn(0.6, [p.temperature for p in spoken])
        silent = [p for p in found if p.words[0] == p.words[1]]
        said = [(p.no_speech, p.compression, p.logprob, p.temperature) for p in silent]
        self.assertEqual(said, [(0.95, 0.5, -1.5, None)] * len(chunks))
        for p, c in zip(silent, chunks, strict=True):  # too long an answer ends with the piece
            self.assertAlmostEqual(p.start, c.start)
            self.assertAlmostEqual(p.end, c.end)

    def test_signals_of_a_late_track_count_from_the_picture(self):
        class Once(Tones):
            def hear(self, samples):
                yield from super().hear(samples)
                yield Passage(0.0, 1.0, 0.1, 1.1, -0.3, 0.0)

        video, seen = self.make("late.mkv", "a.wav", late=2)
        found = self.hear(Once(), video, seen, self.store.record(video, seen).source)
        self.assertAlmostEqual(speech.passages_of(self.store, found)[0].start, 2.0, places=2)
        self.assertAlmostEqual(recognition.words_of(self.store, found)[0].start, 2.5, places=1)

    def test_the_limits_stay_beside_the_words_and_change_nothing(self):
        limits = Limits({"log_prob_threshold": -1.0, "no_speech_threshold": None}, "defaults of tones 1")

        class Strict(Tones):
            def hear(self, samples):
                yield limits
                yield from super().hear(samples)

        plain = self.hear(Tones())
        ears = Strict()
        self.assertEqual(self.hear(ears), plain)  # the same question, so nothing is heard again
        self.assertEqual(ears.heard, [])
        self.assertEqual(set(speech.limits_of(self.store, plain)), {None})  # not known, and not "none"
        heard = self.hear(Strict(), fresh=True)
        self.assertEqual(self.result(heard), self.result(plain))
        self.assertEqual(speech.limits_of(self.store, heard), [limits] * len(self.result(heard)[1]))
        self.assertEqual(speech.passages_of(self.store, heard), [])  # no signal, which is not a good one
        with self.assertRaises(Stopped):
            self.hear(Tones(1, language="other"))
        both = self.hear(Strict(language="other"))  # it goes on where the older one stopped
        self.assertEqual(speech.limits_of(self.store, both), [None] + [limits] * (len(self.result(both)[1]) - 1))
        self.assertEqual(self.result(both), self.result(plain))

    def test_the_quiet_beginning_of_a_word_is_measured_and_its_time_stays(self):
        class Early(Tones):  # as a real one often does, it starts a word in the pause before it
            def hear(self, samples):
                return [dataclasses.replace(w, start=max(0.0, w.start - 0.3)) for w in super().hear(samples)]

        exact, early = self.hear(Tones()), self.hear(Early(), fresh=True)
        self.assertEqual(speech.silence_of(self.store, exact), [0.0] * len(TONES))
        said, starts = speech.silence_of(self.store, early), [w.start for w in recognition.words_of(self.store, early)]
        for start, quiet, (tone, _) in zip(starts, said, TONES, strict=True):
            self.assertAlmostEqual(start, max(0.0, tone - 0.3), delta=0.02)
            self.assertAlmostEqual(start + quiet, tone, delta=0.02)
        self.assertEqual(self.hear(Early()), early)  # the measuring is no part of the question

    def test_the_limits_of_a_quiet_beginning(self):
        def measured(*parts, start=0.0, end=None):
            samples = array.array("h", [v for level, steps in parts for v in [level, -level] * (steps * 80)])
            word = [SECRET, start, len(samples) / speech.RATE if end is None else end, None]
            return speech._silence(speech.Piece(0, len(samples), samples.tobytes()), [word])[0]

        self.assertEqual(measured((100, 10), (3000, 20)), 0.1)
        self.assertEqual(measured((100, 9), (3000, 20)), 0.0)  # under 100 ms
        self.assertEqual(measured((900, 20), (3000, 20)), 0.2)  # 10.5 dB weaker
        self.assertEqual(measured((1000, 20), (3000, 20)), 0.0)  # 9.5 dB weaker, so it may be speech or music
        self.assertEqual(measured((0, 40)), 0.0)  # nothing is louder than the rest
        self.assertEqual(measured((100, 20), (3000, 4), (100, 20), end=0.04), 0.0)  # too short to tell
        self.assertEqual(measured((100, 30), (3000, 20), start=0.1), 0.2)  # it counts from the word, not the piece
        piece = speech.Piece(0, 1600, bytes(3200))
        self.assertEqual(speech._silence(piece, [[SECRET, None, None, None]]), [0.0])

    def test_silence_that_nobody_measured_is_unknown(self):
        migrate(self.store.db, self.state, MIGRATIONS.index(SILENCE))
        run = recognition.begin(self.store, self.source, 0, Tones().asked)
        self.store._add(
            "INSERT INTO piece (run, n, first, last, sound, words, created) VALUES (?, 0, 0, 1600, 'x', ?, 1.0)",
            *(run, json.dumps([["a", 0.0, 0.1, None]])),
        )
        migrate(self.store.db, self.state)
        old = recognition.finish(self.store, run, [Word("a", 0.0, 0.1)])
        self.assertEqual(speech.silence_of(self.store, old), [None])
        other = recognition.begin(self.store, self.source, 0, Tones().asked)
        bare = recognition.finish(self.store, other, [Word("a", 0.0, 0.1), Word("b", 0.2, 0.3)])
        self.assertEqual(speech.silence_of(self.store, bare), [None, None])  # words without any piece

    def test_impossible_limits_are_refused(self):
        good = Limits({"a": 1.0}, "tones 1")
        for wrong in ([good, good], [Limits({"a": math.nan}, "tones 1")], [Limits({"a": "low"}, "tones 1")]):
            with self.subTest(wrong):
                ears = Tones()
                ears.hear = lambda samples, wrong=wrong: wrong
                with self.assertRaises(StoreError):
                    self.hear(ears)
                self.assertEqual(self.count("piece"), 0)

    def test_impossible_signals_are_refused(self):
        good = {"start": 0.1, "end": 0.2, "no_speech": 0.1, "compression": 1.0, "logprob": -0.1, "temperature": 0.0}
        for wrong in (
            {"start": -1.0},
            {"end": 0.0},
            {"start": 50.0, "end": 51.0},
            {"no_speech": 1.5},
            {"compression": math.nan},
            {"logprob": -math.inf},
            {"logprob": None},
            {"temperature": "high"},
        ):
            with self.subTest(wrong):
                ears = Tones()
                ears.hear = lambda samples, wrong=wrong: [Passage(**{**good, **wrong})]
                with self.assertRaises(StoreError):
                    self.hear(ears)
                self.assertEqual(self.count("piece"), 0)

    def test_speech_from_before_the_signals_goes_on_after_the_update(self):
        migrate(self.store.db, self.state, MIGRATIONS.index(SIGNALS))  # as the version before left it
        run = recognition.begin(self.store, self.source, 0, speech._asked(Tones(), self.seen, 0, None, None))
        with tempfile.TemporaryDirectory() as folder:
            first, *_ = speech._pieces(speech._decode(self.video, self.seen, 0, folder, "all"), None, 0.0)
        words, *_ = speech._words(first, Tones().hear(first.samples))
        self.store._add(
            "INSERT INTO piece (run, n, first, last, sound, words, created) VALUES (?, 0, ?, ?, ?, ?, 1.0)",
            *(run, first.first, first.last, first.sound, json.dumps(words)),
        )
        self.store.close()
        self.store, ears = Store(self.state), Tones()
        self.assertEqual(self.result(self.hear(ears)), self.control())
        self.assertEqual(len(ears.heard), len(self.control()[1]) - 1)

    def test_pieces_never_change_and_names_stay_private(self):
        self.hear(Tones())
        for change in ("UPDATE piece SET words = '[]'", "DELETE FROM piece"):
            with self.assertRaises(Exception):
                self.store.db.execute(change)
        self.assertNotIn(SECRET, repr(speech.Piece(0, 1, SECRET.encode())))

    def job(self):
        recording = self.store.recordings(self.source)[0]
        item = self.store._item_of(recording)
        jobs.enqueue(self.store, item=item, recording=recording, action="speech", desired_revision="r1")
        return jobs.claim(self.store, worker="one", lease=60)

    def renewed(self, job, at=None, then=None):
        calls = []

        def go_on():
            calls.append(1)
            if len(calls) == at:
                then(self.store, job_id=job["id"])
            jobs.renew(self.store, job_id=job["id"], worker=job["worker"], attempt=job["attempt"], lease=60)

        return go_on

    def test_pause_and_cancel_stop_before_the_next_piece(self):
        for then in (jobs.pause, jobs.cancel):
            with self.subTest(then.__name__):
                job, ears, asked = self.job(), Tones(language=then.__name__), {"language": then.__name__}
                before = self.count("transcript")
                with self.assertRaises(jobs.StaleClaim):
                    self.hear(ears, go_on=self.renewed(job, 4, then))  # before decoding, then before each piece
                self.assertEqual((len(ears.heard), self.count("transcript")), (2, before))
                if then is jobs.pause:
                    jobs.resume(self.store, job_id=job["id"])
                    job = jobs.claim(self.store, worker="two", lease=60)
                    rest = Tones(**asked)
                    self.assertEqual(self.result(self.hear(rest, go_on=self.renewed(job))), self.control())
                    self.assertEqual(len(rest.heard), len(self.control()[1]) - 2)
                    jobs.complete(self.store, job_id=job["id"], worker="two", attempt=job["attempt"])

    def test_a_piece_that_another_worker_kept_first_stays(self):
        ears, hear = Tones(), Tones.hear

        def slow(samples):
            words = hear(ears, samples)
            if len(ears.heard) == 1:  # meanwhile somebody else finished this piece
                run = self.store.db.execute("SELECT max(id) FROM run").fetchone()[0]
                piece = speech.Piece(0, len(samples) // 2, samples)
                speech._keep(self.store, run, 0, piece, [["first", 0.1, 0.2, None]])
            return words

        ears.hear = slow
        self.assertEqual(self.result(self.hear(ears))[0][0].text, "first")
        self.assertEqual(json.loads(self.store.db.execute("SELECT words FROM piece").fetchone()[0])[0][0], "first")

    def test_the_sound_does_not_stay_on_the_disk(self):
        with mock.patch.dict("os.environ", {"TMPDIR": str(self.folder)}), mock.patch("tempfile.tempdir", None):
            with self.assertRaises(Stopped):
                self.hear(Tones(1))
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.startswith("captionarr-")], [])


if __name__ == "__main__":
    unittest.main()
