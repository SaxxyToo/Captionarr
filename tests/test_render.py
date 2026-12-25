"""C23: words become a playable ASS file, and no layout changes a word or the time it was spoken. Made-up words only."""

import itertools
import pathlib
import random
import re
import subprocess
import tempfile
import unittest
from dataclasses import replace

from captionarr import breaks, recognition, render, repair
from captionarr.recognition import Chunk, Request, Word
from captionarr.render import Layout, RenderError, Shown, ass, cues, shown
from captionarr.repair import Reading
from captionarr.store import Store
from tests.test_recognition import video

TALK = (
    "I told you already, the bridge is closed until morning. Then how did you get across? Nobody would ever find the "
    "old lighthouse, because the path was washed away years ago. Run! Not now. Mr. Orrin said that it was over."
)


def spoken(text, start=0.0, each=0.25, pause=0.05):
    out = []
    for word in text.split():
        out.append(Word(word, round(start, 3), round(start + each, 3)))
        start += each + pause + (0.5 if breaks.ends_sentence(word) else 0.0)
    return out


def text_of(made):
    return " ".join(line.removeprefix("- ") for cue in made for line in cue.lines).split()


class Layouts(unittest.TestCase):
    def test_another_width_keeps_every_word_and_its_time(self):
        """The first acceptance check, from stored words."""
        with tempfile.TemporaryDirectory() as folder, Store(folder) as store:
            seen = store.record("/synthetic/ep-1.mkv", video(), store.add_item("ep-1"))
            run = recognition.begin(store, seen.source, 1, Request("made-up 1.0", "m", "r", "en", "", {}, {}))
            transcript = recognition.finish(store, run, spoken(TALK), [Chunk(0, 60)])
            before = recognition.words_of(store, transcript)
            made = {width: cues(shown(before), Layout(width=width)) for width in (42, 32, 20)}
            self.assertEqual(recognition.words_of(store, transcript), before)
        for width, result in made.items():
            with self.subTest(width=width):
                self.assertEqual([n for cue in result for n in cue.words], list(range(len(before))))
                self.assertEqual(text_of(result), TALK.split())
                self.assertLessEqual(max(len(line) for cue in result for line in cue.lines), width)
        self.assertGreater(len(made[20]), len(made[42]))

    def test_the_revision_names_the_layout(self):
        self.assertEqual(render.revision(), render.revision(Layout()))
        self.assertNotEqual(render.revision(), render.revision(Layout(width=32)))
        self.assertEqual(render.revision(), "ass-2-2bc76b373abc3ee0")  # another name makes every finished file again
        self.assertEqual(render.revision(Layout(skip_silence=False)), "ass-2-05f8b9358e42bbf7")

    def test_a_word_can_start_where_it_is_heard(self):
        words = [Word("a", 1.0, 2.0), Word("b", 1.5, 1.7), Word("c", 3.0, 3.1), Word("d", None, None), Word("e", 5.0, 6.0)]
        moved = render.voiced(words, [0.3, 0.5, 0.05, 0.2, None])
        self.assertEqual([w.start for w in moved], [1.3, 1.7 - render.LEFT, 3.1 - render.LEFT, None, 5.0])
        self.assertEqual([(w.text, w.end) for w in moved], [(w.text, w.end) for w in words])
        self.assertEqual(render.voiced(words, [0.9, 0, 0, 0, 0])[0].start, 1.5)  # not past the next word
        gap = [Word("a", 0.0, 1.0), Word("b", None, None), Word("c", None, None), Word("d", 0.4, 0.6)]
        self.assertEqual([w.start for w in render.voiced(gap, [0.8, 0, None, 0])], [0.4, None, None, 0.4])
        short = [Word("a", 1.0, 1.05)]
        self.assertEqual(render.voiced(short, [0.2]), short)  # never earlier than it was heard

    def test_sentences_and_pauses_end_a_subtitle(self):
        made = cues(shown(spoken("Hold the door open. Where did everyone go today?")))
        self.assertEqual([cue.lines for cue in made], [("Hold the door open.",), ("Where did everyone go today?",)])

    def test_a_line_does_not_end_in_a_word_that_belongs_to_the_next(self):
        for text, first in (
            ("She walked all the way back to the old harbor with her brother", "She walked all the way back"),
            ("I would stay here, but nobody ever asked me", "I would stay here,"),
        ):
            self.assertEqual(breaks.lines(text.split(), 42, 32)[0], first)

    def test_two_bad_lines_are_worse_than_one_long_line(self):
        self.assertEqual(
            breaks.lines(["Extraordinary", "misunderstandings!!"], 42, 32), ("Extraordinary misunderstandings!!",)
        )
        self.assertEqual(len(breaks.lines(["Extraordinary", "misunderstandings!!"], 20, 20)), 2)

    def test_slow_speech_does_not_leave_two_words_alone(self):
        words = [Word(word, n * 1.5, n * 1.5 + 0.3) for n, word in enumerate("gets dark and nobody can find".split())]
        self.assertEqual(cues(shown(words))[0].lines, ("gets dark and nobody",))

    def test_a_title_does_not_end_a_sentence(self):
        self.assertFalse(breaks.ends_sentence("Mr."))
        self.assertTrue(breaks.ends_sentence('over."'))

    def test_a_word_longer_than_a_line_is_kept(self):
        scream = "N" + "o" * 60 + "!"
        made = cues(shown([Word("Wait.", 0, 0.4), Word(scream, 1, 3), Word("Stop.", 3.2, 3.6)]))
        self.assertIn((scream,), [cue.lines for cue in made])
        self.assertEqual(text_of(made), ["Wait.", scream, "Stop."])


class Voices(unittest.TestCase):
    def test_two_voices_get_a_dash_each(self):
        quick = [Shown("Coming?", 0, 0.25, (0,), "a"), Shown("no", 0.25, 0.5, (1,), "b")]
        self.assertEqual([cue.lines for cue in cues(quick)], [("- Coming?", "- no")])
        same = [Shown(one.text, one.start, one.end, one.words, "a") for one in quick]
        self.assertEqual([cue.lines for cue in cues(same)], [("Coming? no",)])

    def test_a_shared_subtitle_never_joins_two_voices_on_one_line(self):
        rng = random.Random(4)
        shared = 0
        for _ in range(200):
            words = spoken(TALK, pause=0.0)
            who, voice = {}, 0
            for n in range(len(words)):
                voice += rng.random() < 0.2
                who[n] = voice
            for cue in cues(shown(words, who)):
                people = [who[n] for n in cue.words]
                self.assertLessEqual(len(set(people)), 2)
                if len(set(people)) == 2:
                    shared += 1
                    self.assertTrue(all(line.startswith("- ") for line in cue.lines) and len(cue.lines) == 2)
                    self.assertEqual(len(cue.lines[0].split()) - 1, people.count(people[0]))
                else:
                    self.assertFalse(cue.lines[0].startswith("- "))
        self.assertGreater(shared, 20)


class Times(unittest.TestCase):
    def one(self, *words, **options):
        return [(cue.start, cue.end) for cue in cues(shown(words), **options)]

    def test_picture_end_keeps_whole_hundredths_after_subtraction(self):
        for start, end, expected in ((0, 4.35, 435), (0.021, 263.931, 26391)):
            word = Word("Exit", end - start - 1, end - start)
            for change, limit in ((-0.001, expected - 1), (0, expected), (0.001, expected)):
                with self.subTest(start=start, change=change):
                    self.assertEqual(self.one(word, duration=end + change - start)[0][1], limit)

    def test_alone_it_leads_lingers_and_lasts_a_second(self):
        self.assertEqual(self.one(Word("Go.", 5.0, 5.2)), [(478, 578)])
        self.assertEqual(self.one(Word("Go.", 5.0, 6.5)), [(478, 680)])
        self.assertEqual(self.one(Word("Go.", 0.1, 0.3)), [(0, 100)])

    def test_fast_speech_stays_up_until_it_can_be_read(self):
        text = "Everyone out of the building right now!"  # 39 characters, so 1.95 seconds
        self.assertEqual(self.one(*spoken(text, start=5, each=0.17, pause=0.0)), [(478, 478 + 195)])
        # But not longer than HOLD after the last word.
        self.assertEqual(self.one(*spoken(text, start=5, each=0.1, pause=0.0)), [(478, 570 + render.HOLD)])

    def test_never_longer_than_seven_seconds(self):
        self.assertEqual(self.one(Word("Aaah!", 5, 25)), [(478, 1178)])
        slow = [Word(f"word{n}", n * 3, n * 3 + 1) for n in range(9)]
        self.assertTrue(all(end - start <= 700 for start, end in self.one(*slow)))

    def test_a_very_slow_sentence_is_split_so_its_last_word_is_seen(self):
        slow = [Word(word, n * 2.4, n * 2.4 + 0.4) for n, word in enumerate("You will never leave".split())]
        last = cues(shown(slow))[-1]
        self.assertTrue(last.start <= 720 and last.end >= 760)

    def test_it_stays_until_the_last_voice_stops(self):
        both = [Word("Nooo", 1.0, 4.0), Word("way!", 1.5, 1.9)]
        self.assertEqual(self.one(*both), [(78, 400 + render.LINGER)])

    def test_a_short_gap_is_closed_and_a_long_one_stays(self):
        for wait, gap in ((0.7, 9), (2.0, 200 - render.LINGER - render.LEAD)):
            with self.subTest(wait=wait):
                made = self.one(Word("Stop right there.", 5, 6), Word("Why?", 6 + wait, 6.3 + wait))
                self.assertEqual(made[1][0] - made[0][1], gap)

    def test_a_short_one_before_quick_speech_is_still_seen(self):
        first, then = self.one(Word("No!", 5.0, 5.1), Word("Get away from her this instant.", 5.5, 7.0))
        self.assertEqual(first, (478, 478 + 84))  # 20 frames
        self.assertEqual(then[0], 478 + 84 + 9)  # a little late, not before the first is gone

    def test_nothing_is_shown_after_the_video(self):
        self.assertEqual(self.one(Word("Bye.", 9.5, 9.9), duration=10.0)[0][1], 1000)
        self.assertEqual(self.one(Word("One.", 1, 1.4), Word("Late.", 11, 12), duration=10.0)[1], (995, 1000))
        with self.assertRaises(RenderError):
            self.one(Word("Late.", 11, 12), Word("Later.", 14, 15), Word("Last.", 17, 18), duration=0.1)

    def test_a_word_without_a_time_shares_out_the_time_around_it(self):
        words = [Word("I", 1.0, 1.2), Word("never", None, None), Word("saw", None, None), Word("it.", 2.0, 2.2)]
        text = shown(words)
        self.assertTrue(1.2 <= text[1].start < text[1].end == text[2].start < text[2].end <= 2.0)
        self.assertEqual(len(cues(text)), 1)
        crossed = shown([Word("Run!", 0, 2), Word("Now", None, None), Word("Go!", 1.5, 1.8)])
        self.assertEqual((crossed[1].start, crossed[1].end), (2, 2))
        for edge in (
            [Word("Um", None, None), *spoken("yes.", start=3)],
            [*spoken("yes.", start=3), Word("Um", None, None)],
        ):
            self.assertEqual(sum(len(cue.words) for cue in cues(shown(edge))), 2)
        with self.assertRaises(RenderError):
            shown([Word("lost", None, None)])
        self.assertEqual(cues(shown([])), [])

    def test_a_reading_keeps_the_numbers_and_times_of_its_words(self):
        words = [Word(" " + w.text, w.start, w.end) for w in spoken("Tell Zif Corl, then hide the zy fur now.")]
        plain = shown(words, {1: "a", 2: "b"})
        got = shown(words, {1: "a", 2: "b"}, [Reading(7, 7, "Zy Fur"), Reading(1, 2, "Zyphquorl,"), Reading(6, 6, "a")])
        self.assertEqual(" ".join(one.text for one in got), "Tell Zyphquorl, then hide the a Zy Fur now.")
        self.assertEqual([one.words for one in got], [(0,), (1, 2), (3,), (4,), (5,), (6,), (7,), (8,)])
        self.assertEqual((got[1].start, got[1].end, got[1].voice), (words[1].start, words[2].end, "a"))
        self.assertEqual((got[6].start, got[6].end), (words[7].start, words[7].end))
        same = shown(words, {1: "a", 2: "b"}, [Reading(1, 2, "Ziff Coral,")])
        self.assertEqual([replace(x, text="") for x in same], [replace(x, text="") for x in plain])
        self.assertEqual([x.text for x in same[1:3]], ["Ziff", "Coral,"])
        crossed = shown([Word("Zif", 0, 2), Word("Corl", 1, 1.5)], None, [Reading(0, 1, "Zyphquorl")])
        self.assertEqual((crossed[0].start, crossed[0].end), (0, 2))

    def test_a_word_the_recogniser_split_is_shown_whole(self):
        said = " We met at 11| a|.m.| in a five|-star| hotel| with a 32|-year|-old| guard,| 3|.5| miles| off.".split("|")
        words = [Word(text, n * 0.3, n * 0.3 + 0.25) for n, text in enumerate(said)]
        whole = "We met at 11 a.m. in a five-star hotel with a 32-year-old guard, 3.5 miles off."
        for width in (42, 32, 20):
            made = cues(shown(words), Layout(width=width))
            self.assertEqual(text_of(made), whole.split())
            self.assertEqual([n for cue in made for n in cue.words], list(range(len(words))))
        self.assertEqual([one.text for one in shown(words)], [text.strip() for text in said])  # each keeps its time

    def test_a_new_word_is_never_joined(self):
        for first, second in ((" Wait.", "-No."), (" so", "Then"), (" so", " -no"), (" so", "-"), (" so", '"Go')):
            with self.subTest(second=second):
                words = [Word(" Oh", 0, 0.2), Word(first, 0.2, 0.4), Word(second, 0.4, 0.6)]
                self.assertEqual(" ".join(text_of(cues(shown(words)))), f"Oh {first.strip()} {second.strip()}")
        unmarked = [Word("so", 0, 0.2), Word("-no", 0.2, 0.4)]  # nothing here says where a word starts
        self.assertEqual(text_of(cues(shown(unmarked))), ["so", "-no"])
        two = [Word(" five", 0, 0.2), Word("-star", 0.2, 0.4)]
        self.assertEqual(text_of(cues(shown(two))), ["five-star"])
        self.assertEqual(text_of(cues(shown(two, {0: "a", 1: "b"}))), ["five", "-star"])  # two people speak

    def test_a_long_chain_still_fits_a_line_and_a_subtitle(self):
        for each in (0.1, 0.9):
            words = [Word("-da" if n else " Da", n * each, n * each + each) for n in range(40)]
            made = cues(shown(words))
            self.assertEqual([n for cue in made for n in cue.words], list(range(40)))
            self.assertLessEqual(max(len(line) for cue in made for line in cue.lines), 42)
            self.assertLessEqual(max(cue.end - cue.start for cue in made), 700)
            self.assertNotIn(" ", "".join(line for cue in made for line in cue.lines))

    def test_a_reading_of_a_split_word(self):
        words = [Word(t, n, n + 0.5) for n, t in enumerate((" a", " five", "-star", " inn"))]
        for reading, expected in (
            (Reading(2, 2, "-stair"), "a five-stair inn"),
            (Reading(2, 2, "stars"), "a five stars inn"),
            (Reading(1, 1, "nine"), "a nine-star inn"),
            (Reading(1, 2, "Fy Vestar"), "a Fy Vestar inn"),
            (Reading(1, 2, "Fyvestar"), "a Fyvestar inn"),
        ):
            with self.subTest(expected=expected):
                self.assertEqual(" ".join(text_of(cues(shown(words, readings=[reading])))), expected)

    def test_from_heard_words_to_a_file_with_the_chosen_name(self):
        class Chooser:
            name = "made-up 1"

            def choose(self, question):
                return repair.Answer(0, "a known name")

        with tempfile.TemporaryDirectory() as folder, Store(folder) as store:
            seen = store.record("/synthetic/ep-1.mkv", video(), store.add_item("ep-1"))
            run = recognition.begin(store, seen.source, 1, Request("made-up 1.0", "m", "r", "en", "", {}, {}))
            heard = recognition.finish(store, run, spoken("Tell Zif Corl, okay? Gonna be f-fine."))
            doubt = repair.Doubt(1, 2, "a name", (repair.Candidate("Zyphquorl", "glossary"),))
            words, files = recognition.words_of(store, heard), {}
            for chooser in (Chooser(), None):
                chosen = repair.readings(store, heard, repair.settle(store, heard, [doubt], chooser))
                made = cues(shown(words, readings=chosen))
                self.assertEqual([n for cue in made for n in cue.words], list(range(len(words))))
                files[chooser is None] = " ".join(text_of(made))
                self.assertIn(files[chooser is None].split()[1].encode(), ass(made))
        self.assertEqual(files[False], "Tell Zyphquorl, okay? Gonna be f-fine.")
        self.assertEqual(files[True], "Tell Zif Corl, okay? Gonna be f-fine.")

    def test_random_speech_always_gives_a_valid_file(self):
        """In order, never two at once, nothing lost, inside the video, however crowded or odd the times."""
        rng = random.Random(23)
        for case in range(400):
            words, t = [], 0.0
            for _ in range(rng.randrange(1, 60)):
                t = max(0.0, t + rng.choice((0, 0, 0.05, 0.4, 3, -0.5)))
                length = rng.choice((0, 0.1, 0.3, 2, 9))
                text = rng.choice(("a", "No!", "well,", "Orrin", "never", "Aa" * 30, "it.", "{x}", "Mr."))
                words.append(Word(text, t, t + length) if rng.random() > 0.1 or not words else Word(text, None, None))
                t += length
            layout = Layout(width=rng.choice((20, 42)), fps=rng.choice((23.976, 25, 60)))
            duration = rng.choice((None, t + 20))
            made = cues(shown(words), layout, duration)
            with self.subTest(case=case):
                self.assertEqual([n for cue in made for n in cue.words], list(range(len(words))))
                self.assertEqual(text_of(made), [w.text for w in words])
                self.assertTrue(all(0 <= cue.start < cue.end <= cue.start + 700 for cue in made))
                self.assertTrue(all(b.start - a.end >= layout.frames(2) for a, b in itertools.pairwise(made)))
                self.assertTrue(all(len(cue.lines) <= 2 for cue in made))
                self.assertTrue(all(len(x) <= layout.width or len(cue.words) == 1 for cue in made for x in cue.lines))
                if duration:
                    self.assertLessEqual(made[-1].end, duration * 100)


class Files(unittest.TestCase):
    def test_words_are_never_commands(self):
        made = ass(cues(shown([Word(r"{\pos(0,0)}C:\Now", 1, 2), Word("a\nb", 2, 2.5)]))).decode()
        line = next(row for row in made.splitlines() if row.startswith("Dialogue:"))
        self.assertNotRegex(line, r"(?<!\\)[{}]")
        self.assertNotIn(r"\N", line)
        self.assertIn("a b", line)

    def picture(self, folder, at):
        """One frame of black video with the file drawn on it: the box of everything that is not black."""
        width, height = 640, 360
        raw = subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=black:s={width}x{height}:r=25:d=20",
             "-vf", f"ass={folder}/made.ass", "-ss", str(at), "-frames:v", "1", "-pix_fmt", "gray", "-f", "rawvideo", "-"],
            capture_output=True, check=True,
        ).stdout  # fmt: skip
        rows = [y for y in range(height) if max(raw[y * width : (y + 1) * width]) > 60]
        columns = [x for x in range(width) if max(raw[x::width]) > 60]
        return (columns[0], rows[0], columns[-1], rows[-1]) if rows else None

    def test_a_player_shows_it_when_and_where_it_should(self):
        """Fast speech, silence, two speakers and the longest line, drawn by the library that players use."""
        fast = spoken("Everybody get away from the window right now!", start=1, each=0.08, pause=0.0)
        wide = spoken("WWWWWWWW MMMMMMMM WWWWWWWW MMMMMMMM WWWWWW", start=6, each=0.3)
        both = [Word("Ready?", 14, 14.3), Word("Ready.", 14.4, 14.8)]
        words = [*fast, *wide, *both]
        made = cues(shown(words, {len(words) - 2: "a", len(words) - 1: "b"}))
        with tempfile.TemporaryDirectory() as folder:
            pathlib.Path(folder, "made.ass").write_bytes(ass(made))
            found = subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries", "packet=pts_time", "-of", "csv=p=0", f"{folder}/made.ass"],
                capture_output=True, text=True, check=True,
            ).stdout  # fmt: skip
            self.assertEqual([round(float(x) * 100) for x in re.findall(r"[\d.]+", found)], [cue.start for cue in made])
            for silent in (0.2, 4.5, 19):
                self.assertIsNone(self.picture(folder, silent), silent)
            for cue in made:
                left, top, right, bottom = self.picture(folder, (cue.start + cue.end) / 200)
                self.assertTrue(8 < left < right < 632 and 180 < top < bottom < 352, (left, top, right, bottom))


if __name__ == "__main__":
    unittest.main()
