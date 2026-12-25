"""C21: the faster-whisper adapter, with a stand-in for the library. Nothing is loaded, heard or downloaded."""

import contextlib
import pathlib
import struct
import sys
import tempfile
import types
import unittest
from unittest import mock

from captionarr import recognition, speech, whisper
from captionarr.store import Store
from captionarr.whisper import Changed, Missing, Whisper
from tests import test_speech

SAMPLES = bytes(range(256)) * 250  # two seconds


class Numbers(list):
    """As much of numpy as the adapter needs."""

    def astype(self, kind):
        return Numbers(map({"float32": float}[kind], self))

    def __truediv__(self, by):
        return Numbers(x / by for x in self)


def frombuffer(data, kind):
    return Numbers(x for (x,) in struct.iter_unpack(kind.replace("i2", "h"), data))


def word(text, start, end, probability=0.5):
    return types.SimpleNamespace(word=text, start=start, end=end, probability=probability)


def segment(words, start=0.0, end=0.5, **signals):
    sure = {"no_speech_prob": 0.01, "compression_ratio": 1.2, "avg_logprob": -0.2, "temperature": 0.0}
    return types.SimpleNamespace(words=words, start=start, end=end, **{**sure, **signals})


def info(**options):
    limits = {"log_prob_threshold": -1.0, "compression_ratio_threshold": 2.4, "no_speech_threshold": 0.6}
    return types.SimpleNamespace(transcription_options=types.SimpleNamespace(**{**limits, **options}))


class Adapter(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = pathlib.Path(folder.name) / "private place"
        self.fill(self.folder)
        self.runtime = types.SimpleNamespace(
            __version__="4", get_cuda_device_count=lambda: 1, set_random_seed=lambda n: self.calls.append(("seed", n))
        )
        self.calls, self.words, self.real = [], [word(" Hello", 0.1, 0.5)], None
        library = types.SimpleNamespace(__version__="1", WhisperModel=self.load)
        numpy = types.SimpleNamespace(frombuffer=frombuffer)
        count = types.SimpleNamespace(Tokenizer=types.SimpleNamespace(from_file=self.tokenizer))
        fakes = {"ctranslate2": self.runtime, "faster_whisper": library, "numpy": numpy, "tokenizers": count}
        patch = mock.patch.dict("sys.modules", fakes)
        patch.start()
        self.addCleanup(patch.stop)

    def tokenizer(self, file):  # one token for each letter
        self.assertEqual(file, str(self.folder / "tokenizer.json"))
        return types.SimpleNamespace(encode=lambda text, add_special_tokens: types.SimpleNamespace(ids=list(text)))

    def fill(self, folder):
        folder.mkdir()
        for name in whisper.NEEDED:
            (folder / name).write_text(name)

    def load(self, folder, **how):
        self.calls.append(("load", folder, how))
        real = types.SimpleNamespace(compute_type=self.real or how["compute_type"])
        return types.SimpleNamespace(model=real, transcribe=self.transcribe)

    def transcribe(self, sound, **how):
        self.calls.append(("hear", sound, how))
        silent = segment(None, no_speech_prob=0.9)
        return iter([silent, segment(self.words)]), info()

    def test_the_samples_and_every_setting_reach_the_model(self):
        ears = Whisper(self.folder, prompt="Names: Zyph")
        heard = [[w for w in ears.hear(SAMPLES) if isinstance(w, recognition.Word)] for _ in range(2)]
        self.assertEqual((heard[0][0].text, heard[0][0].start, heard[0][0].confidence), (" Hello", 0.1, 0.5))
        # a model that was used before would decode a hard passage in another way
        self.assertEqual([c[0] for c in self.calls], ["seed", "load", "hear"] * 2)
        self.assertEqual(self.calls[0], ("seed", whisper.SEED))
        _, sent, how = self.calls[-1]
        self.assertEqual(len(sent), len(SAMPLES) // 2)
        self.assertEqual(sent[:2], [0x0100 / 32768, 0x0302 / 32768])
        self.assertEqual(min(sent), int.from_bytes(b"\x80\x81", "little", signed=True) / 32768)
        asked = ears.request()
        self.assertEqual((how.pop("language"), how.pop("initial_prompt")), (asked.language, asked.prompt))
        self.assertTrue(how.pop("word_timestamps"))
        loaded = {"device": "cuda", "compute": "float16", "seed": whisper.SEED}
        self.assertEqual({**how, **loaded}, asked.settings)  # what is sent is what is kept, and nothing else
        _, folder, how = next(c for c in self.calls if c[0] == "load")
        self.assertTrue(how["local_files_only"])
        self.assertEqual(folder, str(self.folder))
        self.assertEqual((how["device"], how["compute_type"]), (asked.settings["device"], asked.settings["compute"]))

    def test_what_the_model_says_about_a_passage_follows_its_words(self):
        self.transcribe = lambda sound, **how: (
            iter([segment(None, no_speech_prob=1.0000001), segment(self.words, 0.1, 30.0, temperature=0.4)]),
            info(),
        )
        _, silent, hello, spoken = Whisper(self.folder).hear(SAMPLES)
        self.assertEqual(silent, speech.Passage(0.0, 0.5, 1.0, 1.2, -0.2, 0.0))
        self.assertEqual(hello.text, " Hello")
        self.assertEqual(spoken, speech.Passage(0.1, 30.0, 0.01, 1.2, -0.2, 0.4))

    def test_the_limits_are_those_that_the_library_used(self):
        self.transcribe = lambda sound, **how: (iter([]), info(log_prob_threshold=-0.7, no_speech_threshold=None))
        (said,) = Whisper(self.folder).hear(SAMPLES)  # a passage without text never arrives, so there is no signal
        used = {"log_prob_threshold": -0.7, "compression_ratio_threshold": 2.4, "no_speech_threshold": None}
        self.assertEqual(said, speech.Limits(used, "defaults of faster-whisper 1"))

    def test_the_limits_stay_with_the_library(self):
        named = {*whisper.SETTINGS, *Whisper(self.folder).request().settings} & {*whisper.LIMITS}
        self.assertEqual(
            named, set(), "a limit that we set is part of the request, and all stored speech would be heard again"
        )

    def test_empty_means_none(self):
        list(Whisper(self.folder, language="").hear(SAMPLES))
        self.assertEqual((self.calls[-1][2]["language"], self.calls[-1][2]["initial_prompt"]), (None, None))

    def test_names_go_to_every_window_and_are_kept_as_sent(self):
        ears = Whisper(self.folder, names=["Orrin  Vale", "", "Kessa", "Orrin Vale"])
        list(ears.hear(SAMPLES))
        how, asked = self.calls[-1][2], ears.request()
        self.assertEqual((how["hotwords"], asked.prompt), ("Orrin Vale, Kessa",) * 2)
        self.assertNotIn("initial_prompt", how)  # it would reach the first window only
        self.assertEqual(asked.settings["prompt_as"], "hotwords")
        self.assertNotIn("Kessa", repr(asked))
        self.assertNotEqual(asked, Whisper(self.folder, prompt=asked.prompt).request())  # another way, another run
        for none in ((), [" "]):
            self.assertEqual(Whisper(self.folder, names=none).request(), Whisper(self.folder).request())
        with self.assertRaises(ValueError):
            Whisper(self.folder, names=["Kessa"], prompt="Names: Kessa")
        for wrong in ("Kessa", ["Kessa", None], [b"Kessa"]):
            with self.assertRaisesRegex(ValueError, "text"):
                Whisper(self.folder, names=wrong)
        self.assertEqual(Whisper(self.folder, names=iter(["Kessa"])).names, ("Kessa",))

    def test_names_without_room_are_left_out_whole(self):
        first = "a" * 100
        for size, sent in ((120, 2), (121, 1)):  # with the space and the comma, 223 and 224
            names = (first, "b" * size, "c")
            ears = Whisper(self.folder, names=names)
            self.assertEqual(ears.request().prompt, ", ".join(names[:sent]))  # nor one after it that is shorter
            self.assertEqual(ears.left_out, names[sent:])
        none = Whisper(self.folder, names=["d" * 223])
        self.assertEqual((none.request(), none.left_out), (Whisper(self.folder).request(), ("d" * 223,)))

    def test_the_names_left_out_belong_to_the_model_that_was_asked(self):
        """Whoever looks at them first must not keep a count for files that were replaced afterwards."""
        ears = Whisper(self.folder, names=["a" * 120, "b" * 80])
        self.assertEqual(ears.left_out, ())
        asked = Whisper(self.folder, names=ears.names).request()
        (self.folder / "tokenizer.json").write_text("another one")
        self.assertEqual((ears.request(), ears.left_out), (asked, ()))  # still those of the first files
        with self.assertRaises(Changed):
            list(ears.hear(SAMPLES))
        self.assertNotEqual(Whisper(self.folder, names=ears.names).request().revision, asked.revision)

    def test_without_names_nothing_is_counted(self):
        with mock.patch.object(whisper, "_digest", side_effect=AssertionError):  # nor is the model read
            self.assertEqual(Whisper(self.folder).left_out, ())
        with mock.patch.dict("sys.modules", {"tokenizers": None}):
            self.assertEqual((Whisper(self.folder).left_out, Whisper(self.folder).request().prompt), ((), ""))
            with self.assertRaisesRegex(Missing, "tokenizers is not installed"):
                Whisper(self.folder, names=["Kessa"]).request()

    def test_the_same_files_anywhere_are_the_same_model(self):
        first = Whisper(self.folder).request()
        self.assertEqual(self.calls, [])  # asking does not load it
        other = self.folder.parent / "elsewhere"
        self.fill(other)
        (other / ".cache").write_text("x")
        self.assertEqual(Whisper(other).request(), first)
        self.assertNotIn("private place", repr(first))
        files = whisper._files
        with mock.patch("captionarr.whisper._files", lambda f: dict(reversed(files(f).items()))):
            self.assertEqual(Whisper(other).request(), first)  # in whatever order the disk lists them
        for change in (
            lambda: (other / "model.bin").write_text("new"),
            lambda: (other / "extra.json").write_text(""),
            lambda: (other / "extra.json").rename(other / "extra.txt"),
        ):
            before = Whisper(other).request().revision
            change()
            self.assertNotEqual(Whisper(other).request().revision, before)

    def test_the_device_is_part_of_the_question(self):
        self.assertEqual(Whisper(self.folder).request().settings["compute"], "float16")
        self.runtime.get_cuda_device_count = lambda: 0
        settings = Whisper(self.folder).request().settings
        self.assertEqual((settings["device"], settings["compute"]), ("cpu", "int8_float32"))
        self.assertEqual(Whisper(self.folder, device="cuda", compute="int8").request().settings["compute"], "int8")
        with self.assertRaises(ValueError):
            Whisper(self.folder, device="toaster")

    def test_a_missing_file_is_named_before_anything_is_loaded(self):
        for name in ("config.json", "model.bin", "tokenizer.json"):
            with self.subTest(name):
                (self.folder / name).rename(self.folder / "away")
                with self.assertRaisesRegex(Missing, name) as caught:
                    list(Whisper(self.folder).hear(SAMPLES))
                self.assertNotIn("private place", str(caught.exception))
                (self.folder / "away").rename(self.folder / name)
        with self.assertRaises(Missing) as caught:
            Whisper(self.folder / "nowhere").request()
        self.assertNotIn("private place", str(caught.exception))
        self.assertNotIn("load", [c[0] for c in self.calls])

    def test_a_model_that_changes_between_two_pieces_stops_the_run(self):
        ears = Whisper(self.folder)
        list(ears.hear(SAMPLES))
        for change in (lambda p: p.write_text("another model"), pathlib.Path.unlink):
            for name in whisper.NEEDED:
                with self.subTest(name):
                    change(self.folder / name)
                    self.calls.clear()
                    with self.assertRaises((Changed, Missing)) as caught:
                        list(ears.hear(SAMPLES))
                    self.assertNotIn("private place", str(caught.exception))
                    self.assertEqual(self.calls, [])  # not even loaded
                    (self.folder / name).write_text(name)
        self.assertEqual(len(list(ears.hear(SAMPLES))), 4)  # the same bytes are the same model
        with mock.patch("captionarr.whisper._digest", side_effect=AssertionError("read again")):
            list(ears.hear(SAMPLES))

    def test_a_model_that_changes_while_it_is_read_or_loaded_is_refused(self):
        def replace(*_, **__):
            # Each mutation must change the size even within one filesystem timestamp tick.
            with (self.folder / "model.bin").open("ab") as model:
                model.write(b"!")
            return mock.DEFAULT

        ears = Whisper(self.folder)
        ears.request()
        with mock.patch.object(self, "transcribe", side_effect=AssertionError("heard")):
            library = sys.modules["faster_whisper"]
            with mock.patch.object(library, "WhisperModel", side_effect=replace), self.assertRaises(Changed):
                list(ears.hear(SAMPLES))
        real = whisper.hashlib.file_digest
        with mock.patch("hashlib.file_digest", side_effect=lambda *a: (replace(), real(*a))[1]):
            with self.assertRaises(Changed):
                Whisper(self.folder).request()

    def test_words_of_two_models_never_share_a_run(self):
        root = self.folder.parent
        test_speech.sound(root / "a.wav")
        video, seen = test_speech.Speech.make.__func__(types.SimpleNamespace(root=root), "a.mkv", "a.wav")
        spans, model = [(1, 2), (4, 5)], self.folder / "model.bin"

        def transcribe(sound, **how):  # hears the name of the model, and is replaced after the first piece
            heard.append(model.read_text())
            if len(heard) == 1:
                model.write_text("another model")
            return iter([segment([word(heard[-1], 0.1, 0.5)])]), info()

        heard, self.transcribe = [], transcribe
        with contextlib.closing(Store(root / "state")) as store:
            source, ears = store.record(video, seen).source, Whisper(self.folder)

            def kept():
                return [r[0] for r in store.db.execute("SELECT count(*) FROM piece UNION ALL SELECT count(*) FROM run")]

            def go(ears):
                return speech.transcribe(store, source, 0, video, seen, ears, spans=spans)

            with self.assertRaises(Changed):
                go(ears)
            self.assertEqual((heard, kept()), (["model.bin"], [1, 1]))
            model.write_text("model.bin")
            words = recognition.words_of(store, go(ears))
            self.assertEqual([w.text for w in words], ["model.bin"] * 2)
            self.assertEqual((len(heard), kept()), (2, [2, 1]))  # the first piece was not heard again

    def test_a_library_that_is_not_installed_is_named(self):
        for name in ("ctranslate2", "faster_whisper"):
            with mock.patch.dict("sys.modules", {name: None}), self.assertRaisesRegex(Missing, name):
                Whisper(self.folder).request()

    def test_another_way_to_calculate_is_not_accepted_in_silence(self):
        self.real = "float32"
        with self.assertRaisesRegex(Missing, "float32 here, not with float16"):
            list(Whisper(self.folder).hear(SAMPLES))

    def test_times_stay_inside_the_sound(self):
        self.words = [word(" a", -0.1, 0.2), word(" b", 1.9, 1.8), word(" ", 1, 1), word(" c", 2.5, 2.9, 1.0000001)]
        said = [w for w in Whisper(self.folder).hear(SAMPLES) if isinstance(w, recognition.Word)]
        heard = [(w.start, w.end, w.confidence) for w in said]
        self.assertEqual(heard, [(0.0, 0.2, 0.5), (1.9, 1.9, 0.5), (2.0, 2.9, 1.0)])


if __name__ == "__main__":
    unittest.main()
