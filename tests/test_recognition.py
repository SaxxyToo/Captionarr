"""C13: what was asked and what was heard are kept as they were, and nothing unknown ever counts as a match."""

import dataclasses
import json
import pathlib
import sqlite3
import tempfile
import unittest
from unittest import mock

from captionarr import recognition as rec
from captionarr import store as st
from captionarr.migrations import WORDS as RECORDS
from captionarr.observe import Audio, Observation, Stream
from captionarr.recognition import Chunk, Request, Word
from captionarr.store import Store, StoreError

SECRET = "Zyphquorl"
DEFAULTS = {
    "engine": "made-up 1.0",
    "model": "large",
    "revision": "abc",
    "language": "en",
    "preprocessing": {"channel": "centre"},
    "settings": {"beam": 5, "chunk_seconds": 30},
}
ASKED = Request(prompt=f"Names: {SECRET}.", **DEFAULTS)
WORDS = [Word("Hold", 1.0, 1.25, 0.9, 0), Word(f"on,{SECRET}", 1.5, 2.0, None, 0), Word("wait", None, None, 0.1, 1)]
CHUNKS = [Chunk(0.0, 10.0), Chunk(10.0, 20.0)]


def video(picture="p", offset=0.0, end=20.0, language="eng", sound="dub"):
    """A video as :func:`observe` describes it: Japanese first, then the English dub."""
    ms = (10_000, round(end * 1000))
    return Observation(
        Stream(picture, 0.0, 20.0, (20_000,)),
        (Audio("original", 0.0, 20.0, (20_000,), 0, "jpn", 2), Audio(sound, offset, offset + end, ms, 1, language, 2)),
    )


class Fresh(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = pathlib.Path(folder.name)
        self.store = Store(self.root / "state")
        self.addCleanup(self.store.close)
        self.source = self.store.record(self.root / "a.mkv", video()).source

    def heard(self, request=ASKED, source=None, words=WORDS, chunks=CHUNKS):
        run = rec.begin(self.store, source or self.source, 1, request)
        return rec.finish(self.store, run, words, chunks)

    def identities(self):
        return [r["identity"] for r in self.store._all("SELECT identity FROM run ORDER BY id")]

    def dump(self):
        return list(self.store.db.iterdump())


class Asked(Fresh):
    def test_two_prompts_with_the_same_defaults_are_different_evidence(self):
        second = self.store.record(self.root / "b.mkv", video(picture="q", sound="dub 2")).source
        one = Request(prompt="Names: Orrin.", **DEFAULTS)
        two = Request(prompt="Names: Vale.", **DEFAULTS)
        a, b = self.heard(one), self.heard(two, second)
        self.assertEqual((rec.request_of(self.store, a), rec.request_of(self.store, b)), (one, two))
        c = self.heard(two)  # and on one and the same sound
        self.assertEqual(len(set(self.identities())), 3)
        self.assertEqual(rec.reusable(self.store, self.source, 1, one), [a])
        self.assertEqual(rec.reusable(self.store, self.source, 1, two), [c])

    def test_every_input_changes_the_identity(self):
        self.heard()
        other = {"preprocessing": {"channel": "all"}, "settings": {"beam": 1}, "language": "", "prompt": ""}
        for f in dataclasses.fields(Request):
            changed = dataclasses.replace(ASKED, **{f.name: other.get(f.name, "changed")})
            with self.subTest(field=f.name):
                self.assertEqual(rec.reusable(self.store, self.source, 1, changed), [])
        self.assertEqual(rec.reusable(self.store, self.source, 0, ASKED), [])  # the other audio stream

    def test_the_order_of_settings_does_not_matter(self):
        a = self.heard()
        turned = dataclasses.replace(ASKED, settings={"chunk_seconds": 30, "beam": 5})
        self.assertEqual(rec.reusable(self.store, self.source, 1, turned), [a])

    def test_running_again_is_another_transcript_with_one_identity(self):
        a, b = self.heard(), self.heard()
        self.assertNotEqual(a, b)
        self.assertEqual(rec.words_of(self.store, a), rec.words_of(self.store, b))
        self.assertEqual(len(set(self.identities())), 1)
        self.assertEqual(rec.reusable(self.store, self.source, 1, ASKED), [b, a])

    def test_what_is_missing_stays_unknown_and_matches_nothing(self):
        for f in dataclasses.fields(Request):
            with self.subTest(field=f.name):
                old = dataclasses.replace(ASKED, **{f.name: None})
                kept = self.heard(old, chunks=None, words=[Word("Hold", None, None)])
                self.assertIsNone(getattr(rec.request_of(self.store, kept), f.name))
                self.assertIsNone(rec.chunks_of(self.store, kept))
                self.assertEqual(rec.reusable(self.store, self.source, 1, old), [])
        self.assertEqual(set(self.identities()), {None})
        self.assertEqual(rec.reusable(self.store, self.source, 1, ASKED), [])

    def test_no_prompt_is_known_and_no_chunks_is_not_unknown(self):
        a = self.heard(dataclasses.replace(ASKED, prompt=""), words=[], chunks=[])
        self.assertEqual((rec.words_of(self.store, a), rec.chunks_of(self.store, a)), ([], []))
        self.assertIsNotNone(self.identities()[0])


class Elsewhere(Fresh):
    def test_a_new_name_or_tag_keeps_the_words(self):
        a = self.heard()
        tagged = self.store.record(self.root / "a.mkv", video(language=None)).source
        self.assertNotEqual(tagged, self.source)
        self.assertEqual(rec.reusable(self.store, tagged, 1, ASKED), [a])

    def test_a_picture_that_was_encoded_again_keeps_them(self):
        a = self.heard()
        again = self.store.record(self.root / "a.mkv", video(picture="smaller")).source
        self.assertNotEqual(self.store.cut_of(again), self.store.cut_of(self.source))
        self.assertEqual(rec.reusable(self.store, again, 1, ASKED), [a])
        shifted = self.store.record(self.root / "a.mkv", video(picture="smallest", offset=1.0)).source
        self.assertEqual(rec.reusable(self.store, shifted, 1, ASKED), [])

    def test_a_gap_or_another_offset_does_not(self):
        self.heard()
        for seen in (video(end=23.0), video(offset=1.0), video(sound="another dub")):
            source = self.store.record(self.root / "a.mkv", seen).source
            self.assertEqual(rec.reusable(self.store, source, 1, ASKED), [])

    def test_the_words_of_another_episode_are_not_offered(self):
        self.heard()
        other = self.store.record(self.root / "b.mkv", video(picture="q")).source
        self.assertEqual(rec.reusable(self.store, other, 1, ASKED), [])

    def test_times_count_from_the_picture(self):
        late = self.store.record(self.root / "late.mkv", video(offset=1.5)).source
        a = self.heard(source=late)
        self.assertEqual(
            [(w.start, w.end) for w in rec.words_of(self.store, a)], [(2.5, 2.75), (3.0, 3.5), (None, None)]
        )
        self.assertEqual(rec.chunks_of(self.store, a)[1], Chunk(11.5, 21.5))
        # What the recogniser said is still there.
        self.assertEqual(self.store._one("SELECT start FROM word WHERE n = 0")["start"], 1.0)


class Unchangeable(Fresh):
    def test_the_database_refuses_every_change(self):
        self.heard()
        before = self.dump()
        for table in ("run", "transcript", "chunk", "word"):
            columns = ", ".join(f'"{r["name"]}"' for r in self.store._all(f"PRAGMA table_info({table})"))
            for sql in (
                *(f"UPDATE {table} SET {c} = {c}" for c in columns.split(", ")),
                f"DELETE FROM {table}",
                f"INSERT OR REPLACE INTO {table} ({columns}) SELECT {columns} FROM {table}",
            ):
                with self.subTest(sql=sql), self.assertRaisesRegex(sqlite3.DatabaseError, "never changes"):
                    self.store.db.execute(sql)
        self.assertEqual(self.dump(), before)

    def test_nothing_can_be_added_to_a_finished_transcript(self):
        a = self.heard()
        for sql in (
            f"INSERT INTO word (transcript, n, text) VALUES ({a}, 3, 'more')",
            f"INSERT INTO word (transcript, n, text) VALUES ({a}, -1, 'more')",
            f'INSERT INTO chunk (transcript, n, start, "end") VALUES ({a}, 2, 0, 1)',
        ):
            with self.subTest(sql=sql), self.assertRaisesRegex(sqlite3.DatabaseError, "never changes"):
                self.store.db.execute(sql)
        b = self.heard(chunks=None, words=[Word("Hold", 1, 2)])
        with self.assertRaisesRegex(sqlite3.DatabaseError, "never changes"):
            self.store.db.execute(f'INSERT INTO chunk (transcript, n, start, "end") VALUES ({b}, 0, 0, 1)')

    def test_two_layouts_leave_words_and_speech_times_alone(self):
        a = self.heard()
        before, words = self.dump(), rec.words_of(self.store, a)
        timed = [w for w in words if w.start is not None]
        together = [(timed[0].start - 0.1, timed[-1].end + 0.5, " ".join(w.text for w in timed))]
        apart = [(w.start, max(w.end, w.start + 1), w.text) for w in timed]
        self.assertNotEqual(together, apart)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            words[0].start = 0.0
        self.assertEqual((self.dump(), rec.words_of(self.store, a)), (before, words))

    def test_words_can_come_one_by_one(self):
        run = rec.begin(self.store, self.source, 1, ASKED)
        kept = rec.finish(self.store, run, (w for w in WORDS), (c for c in CHUNKS))
        self.assertEqual((rec.words_of(self.store, kept), rec.chunks_of(self.store, kept)), (WORDS, CHUNKS))

    def test_a_run_has_one_transcript(self):
        run = rec.begin(self.store, self.source, 1, ASKED)
        rec.finish(self.store, run, WORDS, CHUNKS)
        before = self.dump()
        with self.assertRaises(StoreError):
            rec.finish(self.store, run, WORDS, CHUNKS)
        self.assertEqual(self.dump(), before)


class Interrupted(Fresh):
    def test_a_run_without_words_is_never_offered(self):
        rec.begin(self.store, self.source, 1, ASKED)
        self.store.close()
        self.store = Store(self.root / "state")
        self.addCleanup(self.store.close)
        self.assertEqual(rec.reusable(self.store, self.source, 1, ASKED), [])
        self.assertEqual(self.store._one("SELECT count(*) FROM run")[0], 1)

    def test_an_interruption_between_words_keeps_none(self):
        run = rec.begin(self.store, self.source, 1, ASKED)
        before = self.dump()

        db = self.store.db

        class Breaks:
            """The database, until the second word."""

            def __getattr__(self, name):
                return getattr(db, name)

            def executemany(self, sql, rows):
                if "INTO word" in sql:
                    db.execute(sql, rows[0])
                    raise KeyboardInterrupt
                return db.executemany(sql, rows)

        with mock.patch.object(self.store, "db", Breaks()), self.assertRaises(KeyboardInterrupt):
            rec.finish(self.store, run, WORDS, CHUNKS)
        self.assertEqual(self.dump(), before)
        self.assertTrue(rec.finish(self.store, run, WORDS, CHUNKS))  # and the run can still be finished


class Private(Fresh):
    def test_nothing_printed_holds_the_prompt_or_a_word(self):
        self.assertNotIn(SECRET, repr(ASKED) + repr(WORDS))

    def test_refusals_change_nothing_and_quote_nothing(self):
        run = rec.begin(self.store, self.source, 1, ASKED)
        before = self.dump()
        good = Word(SECRET, 1.0, 2.0)
        for bad in (
            {"text": " "},
            {"text": None},
            {"text": SECRET + "\ud800"},
            {"start": 3.0},
            {"start": None},
            {"end": float("nan")},
            {"start": "1"},
            {"start": False},
            {"end": float("inf")},
            {"confidence": 1.1},
            {"confidence": float("nan")},
            {"chunk": 2},
            {"chunk": -1},
            {"chunk": True},
        ):
            with self.subTest(bad=bad), self.assertRaises(StoreError) as caught:
                rec.finish(self.store, run, [good, dataclasses.replace(good, **bad)], CHUNKS)
            self.assertNotIn(SECRET, str(caught.exception))
        for call in (
            lambda: rec.finish(self.store, run, [good], [Chunk(2.0, 1.0)]),
            lambda: rec.finish(self.store, 99, [good]),
            lambda: rec.begin(self.store, self.source, 7, ASKED),
            lambda: rec.words_of(self.store, 99),
            *(
                lambda b=b: rec.begin(self.store, self.source, 1, dataclasses.replace(ASKED, **b))
                for b in (
                    {"model": ""},
                    {"engine": "  "},
                    {"prompt": [SECRET]},
                    {"prompt": SECRET + "\ud800"},
                    {"settings": {"beam": float("nan")}},
                    {"settings": {SECRET: object()}},
                )
            ),
        ):
            with self.assertRaises(StoreError) as caught:
                call()
            self.assertNotIn(SECRET, str(caught.exception))
        self.assertEqual(self.dump(), before)


class Migrating(Fresh):
    def test_down_and_up_again_on_a_copy_keeps_the_episode(self):
        self.heard()
        step = st.MIGRATIONS.index(RECORDS)
        st.migrate(self.store.db, self.store.folder, step)
        self.assertEqual(self.store.recordings(self.source), [1, 2])
        tables = {r["name"] for r in self.store._all("SELECT name FROM sqlite_master")}
        self.assertFalse(tables & {"run", "transcript", "chunk", "word"})
        (copy,) = self.store.folder.glob("before-change-*")
        old = st._connect(copy)
        self.addCleanup(old.close)
        self.assertEqual(old.execute("SELECT count(*) FROM word").fetchone()[0], len(WORDS))
        st.migrate(self.store.db, self.store.folder)
        self.assertTrue(self.heard())

    def test_a_database_from_before_this_step_gains_it(self):
        with mock.patch.object(st.migrate, "__defaults__", (None, st.MIGRATIONS[:1])), Store(self.root / "old") as old:
            source = old.record(self.root / "a.mkv", video()).source
        with Store(self.root / "old") as new:
            run = rec.begin(new, source, 1, ASKED)
            self.assertEqual(
                json.loads(new._one("SELECT request FROM run WHERE id = ?", run)["request"])["model"], "large"
            )


if __name__ == "__main__":
    unittest.main()
