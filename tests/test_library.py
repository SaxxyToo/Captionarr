"""C43: which videos of a library get a subtitle, and why the others do not. The videos are small and made up."""

import contextlib
import hashlib
import os
import pathlib
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from unittest import mock

from captionarr import library, selection
from captionarr import store as st
from captionarr.migrations import MIGRATIONS
from captionarr.recognition import Word
from captionarr.store import Store, StoreError
from tests.test_captions import ass

SHOW, FILM = "The Lanterns of Sable Harbor", "Clockwork Orchard (2016)"
WORDS = [f"word{n}" for n in range(120)]
SAID = [Word(f" {w}", n / 10, n / 10 + 0.1, 0.9, None) for n, w in enumerate(WORDS)]
CAPTIONS = [(n / 10, n / 10 + 1, " ".join(WORDS[n : n + 10])) for n in range(0, 120, 10)]
ANIME, CRIME = ("<tvshow><genre>Anime</genre></tvshow>", "<movie><genre>Crime</genre></movie>")


def setUpModule():
    global FOLDER, MADE
    FOLDER = tempfile.TemporaryDirectory()
    MADE = {}


def tearDownModule():
    FOLDER.cleanup()


def video(n=0, spoken="eng", texts=()):
    """The bytes of a video of 12 seconds. Another ``n`` is another picture and another sound."""
    key = (n, spoken, texts)
    if key not in MADE:
        out, maps = pathlib.Path(FOLDER.name) / f"{len(MADE)}.mkv", ["-map", "0", "-map", "1"]
        run = ["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i"]
        run += [f"color=s=16x16:r=5:d=12:c=0x{n * 9 + 9:06x}"]
        run += ["-f", "lavfi", "-i", f"sine=r=8000:d=12:f={300 + 50 * n}"]
        for k, title in enumerate(texts):
            text = out.with_suffix(f".{k}.ass")
            text.write_text(ass(CAPTIONS))
            run += ["-i", str(text)]
            maps += ["-map", str(k + 2), f"-metadata:s:s:{k}", f"title={title}", f"-metadata:s:s:{k}", "language=eng"]
        codecs = ["-c:v", "ffv1", "-c:a", "pcm_s16le", "-c:s", "ass", "-metadata:s:a:0", f"language={spoken}"]
        subprocess.run([*run, *maps, *codecs, str(out)], check=True)
        MADE[key] = out.read_bytes()
    return MADE[key]


class Case(unittest.TestCase):
    kind = "anime"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = pathlib.Path(folder.name).resolve()
        self.media = self.top / "media"
        self.media.mkdir()
        self.store = Store(self.top / "state")
        self.addCleanup(self.store.close)
        self.root = library.add(self.store, self.media, self.kind)
        self.now, self.heard = 1000.0, []

    def put(self, name, data=None):
        path = self.media / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(video() if data is None else data.encode() if isinstance(data, str) else data)
        return path

    def episode(self, number, n=0, season=1, show=SHOW, **more):
        return self.put(f"{show}/Season {season}/{show} - S{season:02}E{number:02}.mkv", video(n, **more))

    def hear(self, *given):
        self.heard.append(given)
        return SAID

    def sweep(self, wait=True):
        swept = library.sweep(self.store, self.now)
        if wait:
            self.now += library.SETTLED
        return swept

    def run_all(self, hear=None):
        """Sweeps, waits, and looks at all that can be looked at."""
        self.sweep()
        for one in library.files(self.store, self.now):
            if one.reason == "not_read":
                library.look(self.store, one.path, hear or self.hear, self.now)
        return self.why()

    def why(self):
        found = library.files(self.store, self.now)
        return {str(pathlib.Path(f.path).relative_to(self.media)): (f.state, f.reason) for f in found}

    def one(self, path):
        return next(f for f in library.files(self.store, self.now) if f.path == str(path))

    def count(self, table):
        return self.store.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


class Rules(Case):
    def test_each_kind_of_file(self):
        self.episode(1)
        self.put(f"{SHOW}/Specials/{SHOW} - OVA 1.mkv", video(1))
        self.put(f"{SHOW}/{SHOW} - S00E02.mkv", video(2))
        self.put(f"{FILM}/{FILM} Bluray-1080p.mkv", video(3))
        self.put(f"{SHOW}/Extras/A Door.mkv")
        self.put(f"{SHOW}/A Door.mkv")
        self.put("loose S01E01.mkv")
        self.put(f"{SHOW}/@eaDir/x - S01E09.mkv")
        self.put(f"{SHOW}/.hidden/x - S01E09.mkv")
        self.put(f"{SHOW}/poster.jpg")
        found = self.run_all()
        self.assertEqual(found.pop(f"{SHOW}/Extras/A Door.mkv"), ("skipped", "extra"))
        self.assertEqual(found.pop(f"{SHOW}/A Door.mkv"), ("asks", "which_episode"))
        self.assertEqual(found.pop("loose S01E01.mkv"), ("asks", "which_episode"))
        self.assertEqual((len(found), set(found.values())), (4, {("ready", "no_captions")}))
        items = self.store.db.execute("SELECT work, season, episode FROM item ORDER BY 1, 2, 3").fetchall()
        self.assertEqual([tuple(i) for i in items],
                         [(FILM[:-7], None, "Film"), (SHOW, 0, "2"), (SHOW, 0, "OVA 1"), (SHOW, 1, "1")])  # fmt: skip
        self.assertEqual(self.heard, [])  # nothing to compare with, so nobody listened
        self.assertEqual(self.count("job"), 0)

    def test_nothing_changes_in_a_media_folder(self):
        self.episode(1, texts=("English",))
        self.put(f"{SHOW}/tvshow.nfo", ANIME)

        def state():
            return {p: (p.stat().st_mtime_ns, p.stat().st_mode, p.is_dir() or hashlib.sha256(p.read_bytes()).digest())
                    for p in [self.media, *self.media.rglob("*")]}  # fmt: skip

        before = state()
        self.run_all()
        self.assertEqual(state(), before)

    def test_sound_decides_too(self):
        self.episode(1, spoken="jpn")
        self.episode(2, 1, spoken="und")
        self.assertEqual(set(self.run_all().values()), {("skipped", "no_english_audio"), ("asks", "audio_unclear")})

    def test_a_folder_is_added_once(self):
        below = self.media / "below"
        below.mkdir()
        (self.top / "link").symlink_to(self.media)
        for folder in (self.media, below, self.top, self.top / "link", self.top / "nowhere"):
            with self.assertRaises(StoreError):
                library.add(self.store, folder, "anime")
        (self.top / "media2").mkdir()  # the name only begins alike
        library.add(self.store, self.top / "media2", "mixed")
        with self.assertRaises(StoreError):
            library.add(self.store, self.top / "state", "films")

    def test_nothing_private_is_printed(self):
        self.episode(1)
        self.run_all()
        self.assertNotIn("Lanterns", repr(library.files(self.store)))


class Mixed(Case):
    kind = "mixed"

    def test_only_a_nfo_file_says_that_it_is_anime(self):
        self.episode(1)
        self.put(f"{SHOW}/tvshow.nfo", ANIME)
        self.put(f"{FILM}/{FILM}.mkv", video(1))
        self.put(f"{FILM}/movie.nfo", CRIME)
        self.put("Paper Boats (2001)/Paper Boats (2001).mkv", video(2))
        self.put("Paper Boats (2001)/Paper Boats (2001).nfo", "<movie><genre>Animation</genre></movie>")
        self.put("Anime Anime (2003)/Anime Anime (2003).mkv", video(3))
        found = self.run_all()
        self.assertEqual(list(found.values()), [
            ("asks", "is_it_anime"), ("skipped", "not_anime"), ("asks", "is_it_anime"), ("ready", "no_captions"),
        ])  # fmt: skip
        self.assertEqual(self.count("cut"), 1)  # the others were not even opened

    def test_one_answer_is_enough_for_a_show(self):
        one = self.episode(1, texts=("English",))
        self.assertEqual(set(self.run_all().values()), {("asks", "is_it_anime")})
        library.choose(self.store, "belongs", "owner", show=self.one(one).show)
        self.episode(1, 1, season=2)
        self.assertEqual(list(self.run_all().values()), [("skipped", "official_captions"), ("ready", "no_captions")])

    def test_a_film_that_is_wanted_all_the_same(self):
        film = self.put(f"{FILM}/{FILM}.mkv")
        self.put(f"{FILM}/movie.nfo", CRIME)
        self.run_all()
        library.choose(self.store, "belongs", "owner", show=self.one(film).show)
        self.assertEqual(list(self.run_all().values()), [("ready", "no_captions")])
        library.choose(self.store, "open", "owner", show=self.one(film).show)
        self.assertEqual(list(self.why().values()), [("skipped", "not_anime")])


class Captions(Case):
    def test_official_captions_and_turning_a_show_on(self):
        one = self.episode(1, texts=("English",))
        self.assertEqual(list(self.run_all().values()), [("skipped", "official_captions")])
        self.assertEqual(len(self.heard), 1)
        show, item = self.one(one).show, self.one(one).item
        library.choose(self.store, "on", "owner", show=show)
        self.episode(1, 1, season=2, texts=("English",))
        self.assertEqual(set(self.run_all().values()), {("ready", "chosen")})
        library.choose(self.store, "off", "owner", item=item)
        self.assertEqual(list(self.why().values()), [("skipped", "chosen"), ("ready", "chosen")])
        library.choose(self.store, "open", "owner", item=item)
        library.choose(self.store, "open", "owner", show=show)
        self.assertEqual(set(self.why().values()), {("skipped", "official_captions")})

    def test_turning_a_show_on_makes_no_english_dub(self):
        self.episode(1, spoken="jpn")
        self.run_all()
        library.choose(self.store, "on", "owner", show=1)
        self.assertEqual(list(self.why().values()), [("skipped", "no_english_audio")])

    def test_without_a_model_it_asks(self):
        self.episode(1, texts=("English",))
        self.sweep()
        path = library.files(self.store)[0].path
        self.assertEqual(library.look(self.store, path, None, self.now).reason, "captions_doubtful")
        self.assertEqual(library.look(self.store, path, self.hear, self.now).reason, "captions_doubtful")
        self.assertEqual(library.look(self.store, path, self.hear, self.now, again=True).reason, "official_captions")

    def test_a_new_file_beside_it_is_judged_and_our_own_is_not(self):
        one = self.episode(1)
        self.run_all()
        with mock.patch.object(library, "_ours", return_value={os.fsencode(one.with_suffix(".eng.ass"))}):
            one.with_suffix(".eng.ass").write_text(ass(CAPTIONS))
            self.sweep()
            self.assertEqual(self.one(one).state, "ready")
        one.with_suffix(".en.ass").write_text(ass(CAPTIONS))
        self.assertEqual(list(self.run_all().values()), [("asks", "captions_beside")])

    def test_answers_that_make_no_sense(self):
        one = self.episode(1)
        self.run_all()
        for answer, by, about in (
            ("yes", "owner", {"item": 1}), ("on", "", {"item": 1}), ("on", "owner", {}),
            ("on", "owner", {"item": 1, "show": 1}), ("on", "owner", {"item": 99}),
        ):  # fmt: skip
            with self.assertRaises(StoreError):
                library.choose(self.store, answer, by, **about)
        self.assertEqual((self.count("wanted"), self.one(one).state), (0, "ready"))


class Arrivals(Case):
    def test_a_missed_event_and_one_told_twice(self):
        one, two = self.episode(1), self.episode(2, 1)
        for _ in range(2):
            self.assertTrue(library.arrived(self.store, one, self.now))
        self.assertEqual(self.count("file"), 1)
        self.now += library.SETTLED
        library.look(self.store, one, self.hear, self.now)
        before = list(self.store.db.iterdump())
        self.assertTrue(library.arrived(self.store, one, self.now))
        self.assertEqual(list(self.store.db.iterdump()), before)
        self.sweep()
        self.assertEqual((self.one(one).state, self.one(two).reason), ("ready", "not_read"))

    def test_what_is_told_about_other_places(self):
        self.put(f"{SHOW}/@eaDir/x - S01E09.mkv")
        (self.top / "media2").mkdir()
        (self.top / "media2" / "x.mkv").write_bytes(b"x")
        for path in (self.top / "media2" / "x.mkv", self.media / "nothing.mkv", self.media / "no" / "x.mkv",
                     self.put("notes.txt", "x"), self.media / SHOW / "@eaDir" / "x - S01E09.mkv"):  # fmt: skip
            self.assertFalse(library.arrived(self.store, path), path)

    def test_a_copy_that_goes_on_waits(self):
        whole = video()
        one = self.episode(1)
        one.write_bytes(whole[: len(whole) // 2])
        self.sweep(wait=False)
        self.assertEqual(self.one(one).reason, "still_copying")
        self.now += 50
        one.write_bytes(whole[: len(whole) // 2 + 1000])
        self.sweep(wait=False)
        self.now += 50  # more than a minute after the first time, but it has changed since
        self.assertEqual(self.one(one).reason, "still_copying")
        self.assertEqual(library.look(self.store, one, self.hear, self.now).reason, "still_copying")
        self.now += 50  # it stopped in the middle, and only reading it shows that
        found = library.look(self.store, one, self.hear, self.now)
        self.assertEqual((found.state, found.reason), ("waiting", "incomplete_video"))
        self.assertEqual((self.count("item"), self.count("sighting")), (0, 0))
        one.write_bytes(whole)
        self.assertEqual(list(self.run_all().values()), [("ready", "no_captions")])

    def test_a_date_in_the_future_or_long_ago_changes_nothing(self):
        for n, date in enumerate((1, 4e9)):
            one = self.episode(n + 1, n)
            os.utime(one, (date, date))
        self.sweep(wait=False)
        self.assertEqual({w[1] for w in self.why().values()}, {"still_copying"})
        self.now += library.SETTLED
        self.assertEqual({w[1] for w in self.why().values()}, {"not_read"})

    def test_a_file_that_changes_while_it_is_read(self):
        one = self.episode(1)
        self.sweep()
        one.write_bytes(video(1))
        self.assertEqual(library.look(self.store, one, self.hear, self.now).reason, "incomplete_video")
        self.assertEqual(list(self.run_all().values()), [("ready", "no_captions")])

    def test_an_answer_about_an_old_file_is_not_kept(self):
        one = self.episode(1, texts=("English",))
        self.sweep()

        def slow(*given):
            one.write_bytes(video(1))
            self.sweep(wait=False)
            return SAID

        self.assertEqual(library.look(self.store, one, slow, self.now).reason, "still_copying")
        self.now += library.SETTLED
        self.assertEqual(self.one(one).reason, "not_read")

    def test_a_damaged_file_is_held_until_it_changes(self):
        one = self.episode(1)
        one.write_bytes(b"no video")
        self.assertEqual(list(self.run_all().values()), [("held", "unreadable")])
        one.write_bytes(video())
        self.assertEqual(list(self.run_all().values()), [("ready", "no_captions")])

    def test_a_file_that_never_ends_is_held(self):
        one = self.episode(1)
        self.sweep()
        with mock.patch("captionarr.observe.PATIENCE", 0), mock.patch("captionarr.observe.SLOWEST", 1 << 60):
            found = library.look(self.store, one, self.hear, self.now)
        self.assertEqual((found.state, found.reason), ("held", "too_slow"))
        self.assertEqual(library.look(self.store, one, self.hear, self.now, again=True).state, "ready")

    def test_what_was_read_is_not_read_again(self):
        self.episode(1)
        self.run_all()
        with mock.patch.object(library, "observe", side_effect=AssertionError("read again")):
            self.assertEqual(list(self.run_all().values()), [("ready", "no_captions")])
            library.look(self.store, library.files(self.store)[0].path, self.hear, self.now)


class Gone(Case):
    def test_a_file_that_is_gone(self):
        one, two = self.episode(1), self.episode(2, 1)
        self.run_all()
        item = self.one(one).item
        one.unlink()
        self.sweep()
        self.assertEqual(list(self.why()), [str(two.relative_to(self.media))])
        self.assertEqual((self.store.places(item), self.store.places(item, past=True)), ([], [str(one)]))

    def test_a_drive_that_is_not_there(self):
        self.episode(1)
        before = self.run_all()
        away = self.top / "away"
        self.media.rename(away)
        self.assertEqual(self.sweep().away, (self.root,))
        self.media.mkdir()  # the empty place where it is mounted
        (self.media / ".not-mounted").touch()
        self.assertEqual(self.sweep().away, (self.root,))
        self.assertEqual((self.why(), len(self.store.places(1))), (before, 1))
        shutil.rmtree(self.media)
        away.rename(self.media)
        self.assertEqual((self.sweep().away, self.why()), ((), before))

    def test_a_drive_that_goes_away_while_a_video_is_read(self):
        one = self.episode(1)
        self.sweep()
        self.media.rename(self.top / "away")
        self.assertEqual(library.look(self.store, one, self.hear, self.now).reason, "not_read")
        (self.top / "away").rename(self.media)
        self.assertEqual(library.look(self.store, one, self.hear, self.now).state, "ready")

    def test_a_folder_that_cannot_be_read(self):
        one, two = self.episode(1), self.episode(1, 1, show="Paper Boats")
        before = self.run_all()
        real = os.scandir

        def closed(path):
            if os.fspath(path) == str(one.parent):
                raise PermissionError
            return real(path)

        exists = os.path.lexists
        unseen = lambda path: os.fsencode(path) != os.fsencode(one) and exists(path)  # as without permission
        with mock.patch.object(library.os, "scandir", closed), mock.patch.object(library.os.path, "lexists", unseen):
            shutil.move(two, self.top / "elsewhere.mkv")
            self.assertEqual(self.sweep().away, ())
        self.assertEqual(self.why(), {k: v for k, v in before.items() if SHOW in k})

    def test_an_empty_library_is_no_missing_drive(self):
        self.assertEqual(self.sweep(), library.Swept(0, ()))


class Renamed(Case):
    def test_an_episode(self):
        one = self.episode(1)
        self.run_all()
        item = self.one(one).item
        library.choose(self.store, "off", "owner", item=item)
        two = one.with_name(f"{SHOW} - S01E02.mkv")
        one.rename(two)
        self.sweep()
        library.look(self.store, two, self.hear, self.now)
        self.assertEqual((self.one(two).item, self.one(two).state, self.one(two).reason), (item, "skipped", "chosen"))
        self.assertEqual(self.store.db.execute("SELECT episode FROM item").fetchall()[0][0], "2")

    def test_a_show_keeps_its_answer(self):
        self.episode(1, texts=("English",))
        self.run_all()
        library.choose(self.store, "on", "owner", show=1)
        (self.media / SHOW).rename(self.media / "Sable Harbor")
        self.assertEqual(list(self.run_all().values()), [("ready", "chosen")])
        self.assertEqual(self.store.db.execute("SELECT work FROM item").fetchall()[0][0], "Sable Harbor")

    def test_an_episode_that_moves_to_a_known_show_brings_no_answer(self):
        one = self.episode(1)
        self.episode(1, 1, show="Paper Boats")
        self.run_all()
        library.choose(self.store, "off", "owner", show=self.one(one).show)
        one.rename(self.media / "Paper Boats/Season 1/Paper Boats - S01E02.mkv")
        self.assertEqual({w[0] for w in self.run_all().values()}, {"ready"})

    def test_two_places_that_disagree(self):
        one = self.episode(1)
        self.run_all()
        two = self.episode(2)
        self.run_all()
        self.assertEqual((self.one(one).state, self.one(two).reason), ("ready", "other_episode"))
        self.assertEqual(self.count("item"), 1)

    def test_a_question_that_is_no_longer_one(self):
        one = self.episode(1)
        self.run_all()
        two = self.episode(2)
        self.run_all()
        self.assertEqual(self.one(two).reason, "other_episode")
        one.unlink()
        self.assertEqual(list(self.run_all().values()), [("ready", "no_captions")])

    def test_names_that_were_swapped(self):
        one, two = self.episode(1), self.episode(2, 1)
        self.run_all()
        one.rename(one.with_suffix(".tmp"))
        two.rename(one)
        one.with_suffix(".tmp").rename(two)
        for path in (one, two):
            os.utime(path, (5, 5))
        self.assertEqual({w[1] for w in self.run_all().values()}, {"other_episode"})

    def test_a_name_that_another_episode_had(self):
        one, two = self.episode(1), self.episode(2, 1)
        self.run_all()
        one.replace(two)
        self.assertEqual(list(self.run_all().values()), [("asks", "other_episode")])
        self.assertEqual(self.count("item"), 2)

    def test_a_name_that_changes_while_the_other_drive_is_away(self):
        (self.top / "second").mkdir()
        library.add(self.store, self.top / "second", "anime")
        one = self.episode(1)
        self.run_all()
        self.media.rename(self.top / "away")
        self.media.mkdir()
        two = self.top / "second" / SHOW / f"{SHOW} - S01E02.mkv"
        two.parent.mkdir()
        two.write_bytes(video())
        self.sweep()
        self.assertEqual(library.look(self.store, two, self.hear, self.now).reason, "other_episode")
        self.assertEqual(self.store.places(1), [str(one)])

    def test_a_better_release_is_the_same_episode(self):
        one = self.episode(1)
        self.run_all()
        item = self.one(one).item
        one.unlink()
        new = self.put(f"{SHOW}/Season 1/{SHOW} - S01E01 [1080p].mkv", video(1))
        self.run_all()
        self.assertEqual((self.one(new).item, self.count("item"), self.count("cut")), (item, 1, 2))


class Shows(Case):
    def shows(self):
        return self.store.db.execute("SELECT title, year FROM show ORDER BY id").fetchall()

    def test_a_number_joins_two_names_and_a_year_separates_them(self):
        self.put("Sable {tvdb-1}/a - S01E01.mkv", video(0))
        self.put("Sable Harbor [tvdbid-1]/a - S01E02.mkv", video(1))
        self.put("Paper Boats (2001)/a - S01E01.mkv", video(2))
        self.put("Paper Boats (2019)/a - S01E01.mkv", video(3))
        self.put("paper boats (2019)/a - S01E02.mkv", video(4))
        self.assertEqual({w[0] for w in self.run_all().values()}, {"ready"})
        self.assertEqual(len(self.shows()), 3)

    def test_numbers_that_contradict_each_other(self):
        self.put("Sable {tvdb-1}/a - S01E01.mkv", video(0))
        self.put("Boats {tmdb-2}/a - S01E01.mkv", video(1))
        self.sweep()
        self.put("Sable {tvdb-1} {tmdb-2}/a - S01E02.mkv", video(2))
        self.put("Lost {tvdb-5}/a - S01E01.mkv", video(3))
        self.put("Lost {tvdb-5}/tvshow.nfo", '<tvshow><uniqueid type="tvdb">6</uniqueid></tvshow>')
        found = self.run_all()
        self.assertEqual(found["Sable {tvdb-1} {tmdb-2}/a - S01E02.mkv"], ("asks", "which_show"))
        self.assertEqual(found["Lost {tvdb-5}/a - S01E01.mkv"], ("asks", "which_show"))

    def test_two_numbers_of_one_service(self):
        self.put("Sable {tvdb-1} {tvdb-2}/a - S01E01.mkv", video(0))
        self.assertEqual(list(self.run_all().values()), [("asks", "which_show")])
        self.assertEqual(self.count("show"), 0)

    def test_a_contradiction_gives_a_show_no_new_number(self):
        self.put("Sable {imdb-tt1} {tvdb-1}/a - S01E01.mkv", video(0))
        self.sweep()
        self.put("Sable {imdb-tt1} {tmdb-7} {tvdb-2}/a - S01E02.mkv", video(1))
        self.assertIn(("asks", "which_show"), self.run_all().values())
        self.assertEqual(self.count("show_id"), 2)

    def test_a_name_that_two_shows_have(self):
        self.put("Lost {tvdb-1}/a - S01E01.mkv", video(0))
        self.put("Lost {tvdb-2}/a - S01E01.mkv", video(1))
        self.sweep()
        self.put("Lost/a - S01E02.mkv", video(2))
        self.assertEqual(self.run_all()["Lost/a - S01E02.mkv"], ("asks", "which_show"))
        self.assertEqual(len(self.shows()), 2)

    def test_the_number_of_an_episode_is_not_that_of_the_show(self):
        for n in (1, 2):
            self.episode(n, n)
            self.put(f"{SHOW}/Season 1/{SHOW} - S01E0{n}.nfo", f'<a><uniqueid type="tvdb">{n}</uniqueid></a>')
        self.assertEqual({w[0] for w in self.run_all().values()}, {"ready"})
        self.assertEqual((len(self.shows()), self.count("show_id")), (1, 0))


class Database(unittest.TestCase):
    def test_the_step_goes_both_ways(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.closing(sqlite3.connect(":memory:")) as db:
            db.isolation_level, db.row_factory = None, sqlite3.Row
            before = MIGRATIONS.index(next(m for m in MIGRATIONS if any("CREATE TABLE root" in s for s in m[0])))
            st.migrate(db, pathlib.Path(folder), before)
            old = [r[0] for r in db.execute("SELECT sql FROM sqlite_master ORDER BY name")]
            db.execute("INSERT INTO item (work, season, episode, created) VALUES ('A', 1, '1', 0)")
            st.migrate(db, pathlib.Path(folder))
            st.migrate(db, pathlib.Path(folder), before)
            self.assertEqual([r[0] for r in db.execute("SELECT sql FROM sqlite_master ORDER BY name")], old)
            self.assertEqual(db.execute("SELECT work FROM item").fetchone()[0], "A")
