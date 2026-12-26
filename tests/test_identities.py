"""C10: one item keeps its history through moves and new files, and two dubs are never taken for one."""

import contextlib
import copy
import dataclasses
import os
import pathlib
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from unittest import mock

from captionarr import captions, sound, speech
from captionarr import store as st
from captionarr.languages import language
from captionarr.migrations import MIGRATIONS
from captionarr.observe import Audio, Observation, Stream, Unusable, observe, patience, run, state
from captionarr.observe import _packets, _picture_rate, _probe
from captionarr.store import Conflict, Store, StoreError
from tests.fixtures.episodes import generate


def setUpModule():
    global FOLDER, FILES, SEEN
    FOLDER = tempfile.TemporaryDirectory()
    matrix = copy.deepcopy(generate.load())
    # A second English dub: the same picture, the same length and language, other words.
    second = copy.deepcopy(matrix["sources"]["stereo"])
    second["audio"][1]["script"] = "dub-1-recut"
    matrix["sources"]["second-dub"] = second
    untagged = copy.deepcopy(matrix["sources"]["surround"])
    untagged["audio"][1]["language"] = "und"
    matrix["sources"]["untagged"] = untagged
    keep = {"stereo", "surround", "changed-cut", "no-audio", "no-english-audio", "video-cut-off"}
    matrix["cases"] = [c for c in matrix["cases"] if c["id"] in keep]
    matrix["cases"] += [{"id": k, "file": "episode.mkv", "source": k} for k in ("second-dub", "untagged")]
    built = generate.build(pathlib.Path(FOLDER.name) / "made", matrix)
    FILES = {name: files["video"] for name, files in built.items()}
    SEEN = {name: observe(video) for name, video in FILES.items() if name != "video-cut-off"}


def tearDownModule():
    FOLDER.cleanup()


class Slow(unittest.TestCase):
    """A pipe that nobody writes to holds FFmpeg up for ever, as a damaged file can."""

    def test_each_step_stops(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch("captionarr.observe.PATIENCE", 0.3):
            pipe = os.path.join(folder, "private name.mkv")
            os.mkfifo(pipe)
            stream = Stream("made up", 0.0, 900.0, ())
            seen = Observation(stream, (Audio("made up", 0.0, 900.0, (), 0, "eng", 2),), state(pipe))
            steps = (lambda: observe(pipe), lambda: _packets(pipe, 0), lambda: captions.inside(pipe),
                     lambda: captions._texts(pipe, [0]), lambda: speech._decode(pipe, seen, 0, folder, "all"),
                     lambda: speech._loudened(b"", pipe, -23.0), lambda: sound.levels(pipe, seen, 0))  # fmt: skip
            for step in steps:
                with self.assertRaises(Unusable) as caught:
                    step()
                self.assertEqual(caught.exception.reason, "too_slow")
                self.assertNotIn("private", repr((caught.exception, caught.exception.__context__)))

    def test_a_step_can_be_given_more_time(self):
        with mock.patch("captionarr.observe.PATIENCE", 0.05):
            self.assertEqual(run(["sleep", "0.3"], "nothing", 30).returncode, 0)
            with self.assertRaises(Unusable):
                run(["sleep", "0.3"], "nothing")

    def test_a_large_file_gets_more_time(self):
        with tempfile.NamedTemporaryFile() as file:
            file.truncate(3600 << 20)
            self.assertEqual(patience(file.name), 3720)
        self.assertEqual((patience(file.name), captions._texts(file.name, [0])), (120, {}))  # it is gone now


def dump(db) -> list[str]:
    return list(db.iterdump())


class Fresh(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = pathlib.Path(folder.name)
        self.store = Store(self.root / "state")
        self.addCleanup(self.store.close)

    def english(self, seen) -> int:
        return self.store.recordings(seen.source)[1]


class Observing(unittest.TestCase):
    def test_picture_rate_preserves_fractions_and_handles_unknown_metadata(self):
        self.assertEqual(_picture_rate({"avg_frame_rate": "30000/1001"}), 30000 / 1001)
        self.assertIsNone(_picture_rate({}))
        for rate in ("0/0", "0/1", "-1/1", "N/A", None):
            with self.subTest(rate=rate):
                self.assertIsNone(_picture_rate({"avg_frame_rate": rate}))


    def test_a_name_a_date_and_another_container_change_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            moved = pathlib.Path(folder) / "another name.mkv"
            shutil.copyfile(FILES["surround"], moved)
            os.utime(moved, (1, 1))
            self.assertEqual(observe(moved), SEEN["surround"])
            # MP4 cannot hold the picture format of the made-up episodes everywhere, so this pair is made here.
            first, second = pathlib.Path(folder) / "first.mkv", pathlib.Path(folder) / "second.mp4"
            made = ["-f", "lavfi", "-i", "testsrc=d=4:s=64x36", "-f", "lavfi", "-i", "sine=d=4"]
            run = ["ffmpeg", "-v", "error", "-nostdin"]
            subprocess.run([*run, *made, "-c:v", "mpeg4", "-c:a", "aac", first], check=True)
            subprocess.run([*run, "-i", first, "-c", "copy", second], check=True)
            a, b = observe(first), observe(second)
            self.assertEqual(a.picture.fingerprint, b.picture.fingerprint)
            self.assertEqual([x.fingerprint for x in a.audio], [x.fingerprint for x in b.audio])
            with Store(pathlib.Path(folder) / "state") as store:
                self.assertEqual(store.record(first, a).source, store.record(second, b).source)

    def test_two_mixes_and_two_dubs_sound_different_over_one_picture(self):
        pictures = {SEEN[k].picture.fingerprint for k in ("stereo", "surround", "second-dub")}
        self.assertEqual(len(pictures), 1)
        self.assertEqual(len({SEEN[k].audio[1].fingerprint for k in ("stereo", "surround", "second-dub")}), 3)
        self.assertEqual(len({SEEN[k].audio[0].fingerprint for k in ("stereo", "surround", "second-dub")}), 1)

    def test_half_a_file_is_refused_and_no_audio_is_not(self):
        with self.assertRaises(Unusable) as caught:
            observe(FILES["video-cut-off"])
        self.assertEqual(caught.exception.reason, "incomplete_video")
        self.assertEqual(SEEN["no-audio"].audio, ())

    def test_a_complete_file_that_starts_late_is_accepted(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ("late.mkv", "late.ts"):
                late = pathlib.Path(folder) / name
                made = ["-f", "lavfi", "-i", "testsrc=d=20:s=64x36", "-f", "lavfi", "-i", "sine=d=20"]
                args = ["-c:v", "mpeg4", "-c:a", "aac", "-output_ts_offset", "30", late]
                subprocess.run(["ffmpeg", "-v", "error", "-nostdin", *made, *args], check=True)
                self.assertGreater(observe(late).picture.start, 29)

    def test_a_subtitle_that_outlasts_the_picture_does_not_make_a_file_incomplete(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = pathlib.Path(folder)
            late = folder / "late.srt"
            late.write_text("1\n00:00:01,000 --> 00:00:02,000\nOne\n\n2\n00:00:15,000 --> 00:01:20,000\nTwo\n", "utf-8")
            made = ["-f", "lavfi", "-i", "testsrc=d=20:s=64x36", "-f", "lavfi", "-i", "sine=d=20"]
            run = ["ffmpeg", "-v", "error", "-nostdin"]
            codecs = ["-c:v", "mpeg4", "-c:a", "aac"]
            plain, whole = folder / "plain.mkv", folder / "whole.mkv"
            subprocess.run([*run, *made, *codecs, plain], check=True)
            maps = ["-i", plain, "-i", late, "-map", "0", "-map", "1", "-c", "copy"]
            subprocess.run([*run, *maps, whole], check=True)
            self.assertGreater(float(_probe(whole)["format"]["duration"]), 70, "it must say so, or this proves nothing")
            prints = lambda seen: [x.fingerprint for x in (seen.picture, *seen.audio)]
            self.assertEqual(prints(observe(whole)), prints(observe(plain)))

            cut = folder / "cut.mkv"
            cut.write_bytes(whole.read_bytes()[: whole.stat().st_size * 6 // 10])
            stops = folder / "stops.mkv"  # the picture ends after 8 of the 20 seconds of sound
            maps = ["-t", "8", "-i", plain, "-i", plain, "-map", "0:v", "-map", "1:a", "-c", "copy"]
            subprocess.run([*run, *maps, stops], check=True)
            for video in (cut, stops):
                with self.subTest(video.name), self.assertRaises(Unusable) as caught:
                    observe(video)
                self.assertEqual(caught.exception.reason, "incomplete_video")

            def renamed(name):
                found = _probe(whole)
                for s in found["streams"]:
                    length = s["tags"].pop("DURATION")
                    if name:
                        s["tags"][name] = length
                return mock.patch("captionarr.observe._probe", return_value=found)

            with renamed("DURATION-eng"):  # as MKVToolNix can write it
                self.assertEqual(prints(observe(whole)), prints(observe(plain)))
            with renamed(None), self.assertRaises(Unusable):  # then only the length of the file is left
                observe(whole)

    def test_a_length_that_is_no_number_is_refused(self):
        found = {"streams": [{"codec_type": "video"}], "format": {"format_name": "x", "duration": "N/A"}}
        with mock.patch("captionarr.observe._probe", return_value=found), self.assertRaises(Unusable) as caught:
            observe(FILES["no-audio"])
        self.assertEqual(caught.exception.reason, "incomplete_video")

    def test_a_cover_is_not_a_picture(self):
        with tempfile.TemporaryDirectory() as folder:
            cover, song = pathlib.Path(folder) / "cover.png", pathlib.Path(folder) / "song.mkv"
            run = ["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i"]
            subprocess.run([*run, "color=s=16x16:d=1", "-frames:v", "1", cover], check=True)
            attach = ["-attach", cover, "-metadata:s:t", "mimetype=image/png", "-metadata:s:t", "filename=cover.png"]
            subprocess.run([*run, "sine=d=8", "-c:a", "aac", *attach, song], check=True)
            with self.assertRaises(Unusable) as caught:
                observe(song)
            self.assertEqual(caught.exception.reason, "no_picture")

    def test_a_name_with_a_colon_is_a_name(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.chdir(folder):
            shutil.copyfile(FILES["stereo"], "Re:made.mkv")
            self.assertEqual(observe("Re:made.mkv"), SEEN["stereo"])

    def test_language_tags_get_one_form(self):
        for tags, code in (
            (("en", "eng", "en-US", "EN_gb", " Eng "), "eng"),
            (("ger", "deu", "de"), "deu"),
            (("ja", "jpn"), "jpn"),
            ((None, "", "und", "mul", "English", "qaa", "xx"), None),
        ):
            for tag in tags:
                self.assertEqual(language(tag), code, tag)

    def test_a_file_that_changes_while_it_is_read_is_refused(self):
        with (
            mock.patch("captionarr.observe.state", side_effect=[(1, 1, 10, 1), (1, 1, 11, 2)]),
            self.assertRaises(Unusable) as caught,
        ):
            observe(FILES["stereo"])
        self.assertEqual(caught.exception.reason, "incomplete_video")

    def test_refusals_never_name_the_file(self):
        with tempfile.TemporaryDirectory() as folder:
            bad = pathlib.Path(folder) / "private-name.mkv"
            for content, reason in ((None, "unreadable"), (b"not a video", "unreadable")):
                if content:
                    bad.write_bytes(content)
                with self.assertRaises(Unusable) as caught:
                    observe(bad)
                self.assertEqual(caught.exception.reason, reason)
                self.assertNotIn("private-name", str(caught.exception))


class Files(Fresh):
    def test_a_renamed_video_keeps_its_item_and_history(self):
        first = self.store.record(self.root / "old.mkv", SEEN["stereo"])
        self.store.choose(first.item, self.english(first), "owner")
        self.store.gone(self.root / "old.mkv")
        again = self.store.record(self.root / "new.mkv", SEEN["stereo"])
        self.assertEqual((again.item, again.cut, again.source), (first.item, first.cut, first.source))
        self.assertEqual(self.store.chosen(again.source), [1])
        self.assertEqual(self.store.places(first.item), [str(self.root / "new.mkv")])
        self.assertEqual(len(self.store.places(first.item, past=True)), 2)

    def test_another_cut_at_the_same_path_is_a_new_revision_of_the_item(self):
        path = self.root / "episode.mkv"
        first = self.store.record(path, SEEN["stereo"])
        self.store.choose(first.item, self.english(first), "owner")
        second = self.store.record(path, SEEN["changed-cut"])
        self.assertEqual((second.item, second.change), (first.item, "replaced"))
        self.assertNotEqual(second.cut, first.cut)
        self.assertEqual(self.store.compare(self.english(first), self.english(second)), "unknown")
        self.assertEqual(self.store.chosen(second.source), [])
        # The first revision is still there, and comes back as itself.
        back = self.store.record(path, SEEN["stereo"])
        self.assertEqual((back.source, back.change), (first.source, "replaced"))

    def test_seeing_the_same_file_again_writes_nothing(self):
        path = self.root / "episode.mkv"
        self.store.record(path, SEEN["stereo"])
        before = dump(self.store.db)
        self.assertEqual(self.store.record(path, SEEN["stereo"]).change, "unchanged")
        self.assertEqual(dump(self.store.db), before)

    def test_two_files_that_swap_names_keep_their_own_items(self):
        a, b = self.root / "a.mkv", self.root / "b.mkv"
        one, two = self.store.record(a, SEEN["stereo"]), self.store.record(b, SEEN["changed-cut"])
        self.assertNotEqual(one.item, two.item)
        self.assertEqual(self.store.record(a, SEEN["changed-cut"]).item, two.item)
        self.assertEqual(self.store.record(b, SEEN["stereo"]).item, one.item)

    def test_a_video_of_another_item_is_not_moved_silently(self):
        one = self.store.record(self.root / "a.mkv", SEEN["stereo"])
        other = self.store.add_item("Made-up work", 1, "2")
        before = dump(self.store.db)
        with self.assertRaises(Conflict):
            self.store.record(self.root / "b.mkv", SEEN["stereo"], item=other)
        self.assertEqual(dump(self.store.db), before)
        self.assertEqual(self.store.places(one.item), [str(self.root / "a.mkv")])

    def test_a_known_picture_with_another_mix_beats_the_path_and_the_caller(self):
        a, b = self.root / "a.mkv", self.root / "b.mkv"
        one, two = self.store.record(a, SEEN["changed-cut"]), self.store.record(b, SEEN["stereo"])
        before = dump(self.store.db)
        with self.assertRaises(Conflict):
            self.store.record(a, SEEN["surround"], item=one.item)
        self.assertEqual(dump(self.store.db), before)
        seen = self.store.record(a, SEEN["surround"])
        self.assertEqual((seen.item, seen.cut, seen.change), (two.item, two.cut, "replaced"))
        self.assertEqual(self.store.places(one.item), [])

    def test_a_gap_in_the_sound_or_the_picture_is_another_source(self):
        whole = SEEN["stereo"]
        first = self.store.record(self.root / "a.mkv", whole)

        def gap(stream, closes=False):
            half, end = len(stream.marks) // 2, len(stream.marks) - closes
            marks = tuple(m + 3000 * (half <= n < end) for n, m in enumerate(stream.marks))
            return dataclasses.replace(stream, marks=marks)

        self.assertGreater(len(whole.audio[1].marks), 1)  # there is a mark before the end to compare
        for closes in (False, True):
            sound = dataclasses.replace(whole, audio=(whole.audio[0], gap(whole.audio[1], closes)))
            seen = self.store.record(self.root / "a.mkv", sound)
            self.assertEqual((seen.item, seen.cut), (first.item, first.cut))
            self.assertNotEqual(seen.source, first.source)
            self.assertEqual(self.store.recordings(seen.source), self.store.recordings(first.source))
        picture = self.store.record(self.root / "a.mkv", dataclasses.replace(whole, picture=gap(whole.picture)))
        self.assertEqual(picture.item, first.item)
        self.assertNotEqual(picture.cut, first.cut)

    def test_a_real_file_with_a_gap_in_the_dub_is_noticed(self):
        gap = self.root / "gap.mkv"
        later = "setts=ts=PTS+if(gte(N\\,120)\\,3/TB\\,0)"
        args = ["ffmpeg", "-v", "error", "-nostdin", "-i", FILES["stereo"], "-map", "0:V", "-map", "0:a"]
        subprocess.run([*args, "-c", "copy", "-bsf:a:1", later, gap], check=True)
        seen = observe(gap)
        self.assertEqual(seen.audio[1].fingerprint, SEEN["stereo"].audio[1].fingerprint)
        first = self.store.record(self.root / "a.mkv", SEEN["stereo"])
        self.assertNotEqual(self.store.record(self.root / "a.mkv", seen).source, first.source)

    def test_times_that_only_round_differently_are_the_same_source(self):
        whole = SEEN["stereo"]
        first = self.store.record(self.root / "a.mkv", whole)
        sound = tuple(dataclasses.replace(a, marks=tuple(m + 21 for m in a.marks)) for a in whole.audio)
        self.assertEqual(
            self.store.record(self.root / "a.mkv", dataclasses.replace(whole, audio=sound)).source, first.source
        )

    def test_a_name_that_is_not_text_survives(self):
        path = os.path.join(os.fsencode(self.root), b"ep\xff.mkv")
        seen = self.store.record(path, SEEN["stereo"])
        self.assertEqual([os.fsencode(p) for p in self.store.places(seen.item)], [path])

    def test_items_are_found_by_external_ids_and_never_merged(self):
        one = self.store.add_item("Made-up work", 1, "1", {"catalogue": "11"})
        two = self.store.add_item("Made-up work", 1, "2", {"other": "22"})
        self.assertEqual(self.store.add_item(external={"catalogue": "11", "third": "33"}), one)
        before = dump(self.store.db)
        for bad in ({"catalogue": "11", "other": "22"}, {"third": "33", "catalogue": "99"}):
            with self.assertRaises(Conflict):
                self.store.add_item(external=bad)
        self.assertEqual(dump(self.store.db), before)
        self.assertNotEqual(one, two)


class Performances(Fresh):
    def setUp(self):
        super().setUp()
        self.stereo = self.store.record(self.root / "stereo.mkv", SEEN["stereo"])
        self.surround = self.store.record(self.root / "surround.mkv", SEEN["surround"])
        self.second = self.store.record(self.root / "second.mkv", SEEN["second-dub"])

    def test_two_mixes_share_a_performance_only_after_a_verdict(self):
        a, b = self.english(self.stereo), self.english(self.surround)
        self.assertEqual({self.stereo.item, self.surround.item, self.second.item}, {self.stereo.item})
        self.assertEqual(self.store.compare(a, b), "unknown")
        self.store.choose(self.stereo.item, a, "owner")
        self.assertEqual(self.store.chosen(self.surround.source), [])
        self.store.answer(a, b, "same", "owner")
        self.assertEqual(self.store.compare(a, b), "same")
        self.assertEqual(self.store.performance(a), self.store.performance(b))
        self.assertEqual(self.store.chosen(self.surround.source), [1])

    def test_a_second_english_dub_stays_apart(self):
        a, b, c = (self.english(s) for s in (self.stereo, self.surround, self.second))
        self.store.answer(a, b, "same", "owner")
        self.assertEqual(self.store.compare(b, c), "unknown")
        self.store.answer(a, c, "other", "owner")
        self.assertEqual(self.store.compare(b, c), "other")  # it holds for the other mix of the first dub too
        self.assertNotEqual(self.store.performance(b), self.store.performance(c))
        with self.assertRaises(Conflict):
            self.store.answer(b, c, "same", "measurement")
        self.assertEqual(self.store.compare(b, c), "other")

    def test_a_verdict_can_be_taken_back(self):
        a, b, c = (self.english(s) for s in (self.stereo, self.surround, self.second))
        self.store.answer(a, b, "same", "measurement")
        self.store.answer(b, c, "same", "measurement")
        self.assertEqual(self.store.compare(a, c), "same")
        with self.assertRaises(Conflict):
            self.store.answer(a, c, "other", "owner")
        self.store.answer(b, c, "unknown", "owner")
        self.assertEqual(self.store.compare(a, c), "unknown")
        self.assertEqual(self.store.compare(a, b), "same")
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM verdict").fetchone()[0], 3)

    def test_the_original_language_is_another_performance_without_asking(self):
        original, dub = self.store.recordings(self.stereo.source)
        self.assertEqual(self.store.compare(original, dub), "other")
        self.assertEqual(self.store.recordings(self.surround.source)[0], original)

    def test_a_missing_language_tag_is_a_question(self):
        # The same sound as the surround mix, in a file that does not name its language.
        seen = self.store.record(self.root / "untagged.mkv", SEEN["untagged"])
        original, dub = self.store.recordings(seen.source)
        self.assertEqual(dub, self.english(self.surround))
        self.assertEqual(self.store.compare(original, dub), "unknown")

    def test_new_tags_keep_the_recording(self):
        seen = self.store.record(self.root / "surround.mkv", SEEN["untagged"])
        self.assertEqual((seen.change, seen.cut), ("replaced", self.surround.cut))
        self.assertEqual(self.store.recordings(seen.source), self.store.recordings(self.surround.source))

    def test_bad_verdicts_are_refused(self):
        a, b = self.store.recordings(self.stereo.source)
        elsewhere = self.english(self.store.record(self.root / "x.mkv", SEEN["changed-cut"]))
        before = dump(self.store.db)
        for bad in (
            (a, a, "same", "x"),
            (a, elsewhere, "same", "x"),
            (a, b, "maybe", "x"),
            (a, b, "same", ""),
            (a, 999, "same", "x"),
        ):
            with self.assertRaises(StoreError):
                self.store.answer(*bad)
        with self.assertRaises(StoreError):
            self.store.choose(self.stereo.item, elsewhere, "owner")
        self.assertEqual(dump(self.store.db), before)


class Database(Fresh):
    def fill(self):
        seen = self.store.record(self.root / "a.mkv", SEEN["stereo"])
        self.store.record(self.root / "a.mkv", SEEN["surround"])
        self.store.choose(seen.item, self.english(seen), "owner")

    def copies(self):
        return sorted((self.root / "state").glob("before-change-*"))

    def test_everything_survives_a_restart(self):
        self.fill()
        before = dump(self.store.db)
        self.store.close()
        with Store(self.root / "state") as again:
            self.assertEqual(dump(again.db), before)
            self.assertEqual(again.record(self.root / "a.mkv", SEEN["surround"]).change, "unchanged")
        self.assertEqual(self.copies(), [])

    def test_a_step_that_fails_leaves_the_old_version_and_a_copy(self):
        self.fill()
        before = dump(self.store.db)
        broken = (*MIGRATIONS, (("ALTER TABLE item ADD COLUMN note TEXT", "DROP TABLE missing"), ()))
        with self.assertRaises(sqlite3.OperationalError):
            st.migrate(self.store.db, self.store.folder, migrations=broken)
        self.assertEqual((st.version(self.store.db), dump(self.store.db)), (len(MIGRATIONS), before))
        (saved,) = self.copies()
        with contextlib.closing(sqlite3.connect(saved)) as old:
            self.assertEqual((dump(old), st.version(old)), (before, len(MIGRATIONS)))

    def test_up_and_down_again_keeps_every_record(self):
        self.fill()
        before = dump(self.store.db)
        more = (*MIGRATIONS, (("CREATE TABLE extra (id INTEGER PRIMARY KEY)",), ("DROP TABLE extra",)))
        st.migrate(self.store.db, self.store.folder, migrations=more)
        self.assertEqual(st.version(self.store.db), len(MIGRATIONS) + 1)
        st.migrate(self.store.db, self.store.folder, len(MIGRATIONS), more)
        self.assertEqual((st.version(self.store.db), dump(self.store.db)), (len(MIGRATIONS), before))
        st.migrate(self.store.db, self.store.folder, 0)
        self.assertEqual(
            self.store.db.execute("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall(), []
        )

    def test_a_step_that_orphans_a_record_is_refused(self):
        self.fill()
        before = dump(self.store.db)
        self.store.db.execute("PRAGMA foreign_keys = OFF")
        orphans = (*MIGRATIONS, (("DELETE FROM item",), ()))
        with self.assertRaises(StoreError):
            st.migrate(self.store.db, self.store.folder, migrations=orphans)
        self.assertEqual(dump(self.store.db), before)

    def test_a_database_of_a_newer_version_is_left_alone(self):
        self.fill()
        self.store.db.execute(f"PRAGMA user_version = {len(MIGRATIONS) + 1}")
        before = dump(self.store.db)
        with self.assertRaises(StoreError):
            Store(self.root / "state")
        self.assertEqual((dump(self.store.db), self.copies()), (before, []))

    def test_an_interrupted_note_leaves_nothing_behind(self):
        self.store.record(self.root / "a.mkv", SEEN["stereo"])
        before = dump(self.store.db)
        with (
            mock.patch.object(Store, "_recording", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.store.record(self.root / "a.mkv", SEEN["changed-cut"])
        self.assertEqual(dump(self.store.db), before)

    def test_two_processes_that_see_one_new_file_make_one_item(self):
        with Store(self.root / "state") as other:
            one = self.store.record(self.root / "a.mkv", SEEN["stereo"])
            two = other.record(self.root / "a.mkv", SEEN["stereo"])
        self.assertEqual((two.item, two.change), (one.item, "unchanged"))
