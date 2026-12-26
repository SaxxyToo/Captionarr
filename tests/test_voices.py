import unittest

from captionarr import render, voices
from captionarr.recognition import Word


def line(start, end, text, name="", style="Default"):
    clock = lambda t: f"0:{int(t) // 60:02}:{t % 60:05.2f}"  # noqa: E731
    return f"Dialogue: 0,{clock(start)},{clock(end)},{style},{name},0,0,0,,{text}\n"


def heard(*sentences):
    """(start, text): half a second for each word."""
    return [Word(w, t + n / 2, t + n / 2 + 0.4, 0.9) for t, text in sentences for n, w in enumerate(text.split())]


NAMES = [(1, "Mira"), (3, "Tobin"), (5, "Tobin"), (7, "Oda"), (9, "Mira")]
NAMED = "".join(line(t, t + 2, "Something else.", name) for t, name in NAMES)
WORDS = heard((1.1, "Where were you?"), (3.1, "At the harbor."), (5.1, "All day long."), (7.1, "He lies."), (9.1, "Quiet."))


class Voices(unittest.TestCase):
    def test_names_tell_a_change_and_the_same_name_tells_none(self):
        self.assertEqual(voices.turns(WORDS, voices.read(NAMED)), (3, 9, 11))

    def test_a_pause_or_an_unnamed_track_tells_nothing(self):
        self.assertEqual(voices.turns(WORDS, voices.read(NAMED.replace("Tobin", "").replace("Oda", ""))), ())
        self.assertEqual(voices.turns(WORDS, voices.read("".join(line(t, t + 2, "Else.") for t, _ in NAMES))), ())
        self.assertEqual(voices.turns(WORDS, ()), ())

    def test_a_change_needs_both_speakers(self):
        said = voices.read(NAMED.replace("Oda", "") + line(20, 21, "x", "Oda") + line(22, 23, "x", "Oda"))
        self.assertEqual(voices.turns(WORDS, said), (3,))  # nobody knows who says the fourth sentence

    def test_dashes_and_labels(self):
        words = heard((1.0, "Where were you?"), (2.6, "At the harbor."))
        for text in (r"- Where to?\N- The harbour.", r"MIRA: Where to?\NTOBIN: The harbour.", r"[Mira] Where to?\N[Tobin] The port."):
            with self.subTest(text):
                self.assertEqual(voices.turns(words, voices.read(line(1, 4.2, text))), (3,))
        for text in (r"Where to?\NThe harbour.", r"- Where to?\Nthe harbour.", r"[door slams] Where to?\N[sighs] The harbour."):
            with self.subTest(text):
                self.assertEqual(voices.turns(words, voices.read(line(1, 4.2, text))), ())

    def test_signs_songs_and_drawings_do_not_speak(self):
        extra = line(3, 5, "HARBOR", "Sign") + line(3, 5, "la la", "Oda", "Songs") + line(3, 5, r"{\p1}m 0 0 l 1 1", "Oda")
        self.assertEqual(voices.turns(WORDS, voices.read(NAMED + extra)), (3, 9, 11))

    def test_the_picture_can_start_later(self):
        self.assertEqual(voices.turns(heard((1.1, "Where were you?"), (3.1, "At sea.")), voices.read(NAMED, 0.0)), (3,))
        self.assertEqual(voices.read(NAMED, 1.0)[0].start, 0.0)

    def test_words_without_a_time_and_far_sentences(self):
        words = [Word("So", None, None, None), *WORDS]
        self.assertEqual(voices.turns(words, voices.read(NAMED)), (4, 10, 12))
        far = heard((1.1, "Where were you?"), (7.1, "He lies."))
        self.assertEqual(voices.turns(far, voices.read(NAMED)), ())

    def test_the_track_that_tells_the_most(self):
        one, two = voices.read(line(1, 4, r"- A.\N- B.")), voices.read(NAMED)
        self.assertIs(voices.choose([one, two]), two)
        self.assertEqual(voices.choose([]), ())

    def test_names_are_not_printed(self):
        self.assertNotIn("mira", repr(voices.read(NAMED)).lower())

    def test_two_speakers_get_a_line_each(self):
        words = heard((1.0, "Where to?"), (2.1, "The harbor."))
        changes = voices.turns(words, voices.read(line(1, 3.2, r"- Where?\N- There.")))
        rows = [c.lines for c in render.cues(render.shown(words, voices.numbered(words, changes)))]
        self.assertIn(rows, ([("- Where to?", "- The harbor.")], [("Where to?",), ("The harbor.",)]))
        plain = render.cues(render.shown(words))
        self.assertEqual(plain, render.cues(render.shown(words, voices.numbered(words, ()))))


if __name__ == "__main__":
    unittest.main()
