"""C43: which episode a file is, from its names. All of them are made up."""

import pathlib
import tempfile
import unittest

from captionarr import naming
from captionarr.naming import Told

SHOW = "The Lanterns of Sable Harbor"
READ = {  # path below the library folder: year, season, episode
    f"{SHOW} (2012)/Season 01/{SHOW} (2012) - S01E02 - A Door - [WEBDL-1080p][EAC3 5.1][x265]-GRP.mkv": (2012, 1, "2"),
    f"{SHOW}/Season 1/{SHOW} - S01E002 - 014 - A Door [1080p].mkv": (None, 1, "2"),
    f"{SHOW}/{SHOW}.S02E10.1080p.BluRay.x264.mkv": (None, 2, "10"),
    f"{SHOW}/Season 2/s02e03.mkv": (None, 2, "3"),
    f"{SHOW}/Season 2/{SHOW} S02E03-E04.mkv": (None, 2, "3-4"),
    f"{SHOW}/Season 2/{SHOW} S02E03E04.mkv": (None, 2, "3-4"),
    f"{SHOW}/Season 2/{SHOW} S02E03-04.mkv": (None, 2, "3-4"),
    f"{SHOW}/Season 2/{SHOW} S02E03-1080p.mkv": (None, 2, "3"),
    f"{SHOW}/Season 2/{SHOW} S02E03-720p.mkv": (None, 2, "3"),
    f"{SHOW}/Season 1/{SHOW} - 1x05 - 1920x1080.mkv": (None, 1, "5"),
    f"{SHOW}/Season 1/{SHOW}.S01E05.GRP/{SHOW}.S01E05.GRP.mkv": (None, 1, "5"),
    f"Shows/{SHOW}/Season 1/{SHOW} - S01E01.mkv": (None, 1, "1"),
    f"{SHOW}/Specials/{SHOW} - S00E03 - A Trip.mkv": (None, 0, "3"),
    f"{SHOW}/Season 00/{SHOW} - S00E03.mkv": (None, 0, "3"),
    f"{SHOW}/Specials/{SHOW} - OVA 1.mkv": (None, 0, "OVA 1"),
    f"{SHOW}/[Group] {SHOW} - OVA - 02 [BD].mkv": (None, 0, "OVA 2"),
    f"{SHOW}/Season 2/OVA 2.mkv": (None, 2, "OVA 2"),
    f"{SHOW}/{SHOW} ONA 3.mkv": (None, 0, "ONA 3"),
    f"{SHOW}/{SHOW} SP1.mkv": (None, 0, "SP 1"),
    f"{SHOW}/[Group] {SHOW} - 05v2 [1080p][ABCD1234].mkv": (None, None, "5"),
    f"{SHOW}/[Group]_{SHOW}_-_05_[1080p].mkv".replace("The Lanterns of Sable Harbor_", "X_"): (None, None, "5"),
    f"{SHOW}/{SHOW} - 105 - A Door.mkv": (None, None, "105"),
    f"{SHOW}/Season 2/{SHOW} - 05.mkv": (None, 2, "5"),
    f"{SHOW}/Season 2/Episode 5.mkv": (None, 2, "5"),
    f"{SHOW} (2016)/{SHOW} (2016) Bluray-1080p.mkv": (2016, None, "Film"),
    f"{SHOW} (2016)/{SHOW} (2016) - 4K.mkv": (2016, None, "Film"),
    f"{SHOW} (2016)/{SHOW}.mkv": (2016, None, "Film"),
}
ASKS = (
    f"{SHOW} - S01E01.mkv",  # loose
    f"{SHOW} (2016).mkv",
    f"Season 1/{SHOW} - S01E01.mkv",
    f"{SHOW}/Season 1/{SHOW} - S02E01.mkv",  # contradicts its folder
    f"{SHOW}/Season 1/Season 2/{SHOW} - 01.mkv",
    f"{SHOW}/{SHOW} S01E01 S01E05.mkv",
    f"{SHOW}/{SHOW} - 05 - 06.mkv",
    f"{SHOW}/{SHOW}.mkv",  # neither an episode nor a film with its year
    f"{SHOW} (2012)/{SHOW} The Movie.mkv",
    f"{SHOW} (2012)/A Door.mkv",
    f"{SHOW}/Season 1/A Door.mkv",
    f"{SHOW}/{SHOW} 1080p x265.mkv",
    f"[Group]/{SHOW} - 01.mkv",
    f"{SHOW}/\udcff - S01E01.mkv",
)


class Names(unittest.TestCase):
    def read(self, path):
        return naming.read(pathlib.PurePath(path).parts)

    def test_usual_names(self):
        for path, wanted in READ.items():
            with self.subTest(path=path):
                found = self.read(path)
                self.assertIsNotNone(found)
                self.assertEqual((found.show, (found.year, found.season, found.episode)), (SHOW, wanted))

    def test_what_is_not_clear_is_not_guessed(self):
        for path in ASKS:
            with self.subTest(path=path):
                self.assertIsNone(self.read(path))

    def test_numbers_of_the_services(self):
        for folder, ids in (
            (f"{SHOW} (2012) {{tvdb-123}}", (("tvdb", "123"),)),
            (f"{SHOW} (2012) [tvdbid-123] [imdbid-tt0012]", (("imdb", "tt0012"), ("tvdb", "123"))),
            (f"{SHOW} (2012) [tmdbid=77]", (("tmdb", "77"),)),
            (f"{SHOW} (2012) [1080p]", ()),
        ):
            found = self.read(f"{folder}/Season 1/x - S01E01.mkv")
            self.assertEqual((found.show, found.year, found.ids), (SHOW, 2012, ids))

    def test_extras(self):
        for path, extra in {
            f"{SHOW}/Extras/A Door.mkv": True,
            f"{SHOW}/Season 1/Behind The Scenes/a.mkv": True,
            f"{SHOW} (2016)/{SHOW} (2016)-trailer.mkv": True,
            f"{SHOW}/Season 1/sample.mkv": True,
            f"{SHOW}/Season 1/{SHOW} NCOP1.mkv": True,
            f"{SHOW}/Season 1/{SHOW} - S01E01 - The Interview.mkv": False,
            f"{SHOW}/Season 1/x.S01E01.The.Interview.mkv": False,
            f"{SHOW}/Season 1/x.s01e01.sample.mkv": True,
            f"{SHOW}/Season 1/x.S01E02.Trailer.mkv": True,
            f"{SHOW}/Season 1/x - S01E02 - sample.mkv": True,
            f"{SHOW}/Season 1/x - S01E02 - Trailer.mkv": True,
            f"{SHOW}/Season 1/sample-x.s01e02.mkv": True,
            f"{SHOW}/Season 1/x - S01E02 - A Free Sample.mkv": False,
            "Other/Season 1/Other - S01E01.mkv": False,  # a show may be called like this
        }.items():
            self.assertEqual(naming.is_extra(pathlib.PurePath(path).parts), extra, path)

    def test_a_title_is_not_printed(self):
        self.assertNotIn("Lanterns", repr(self.read(f"{SHOW}/{SHOW} - S01E01.mkv")))


class Files(unittest.TestCase):
    def told(self, text):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder, "tvshow.nfo")
            path.write_bytes(text if isinstance(text, bytes) else text.encode())
            return naming.told(path)

    def test_what_kind_of_show(self):
        for inside, kind in (
            ("<genre>Animation</genre><genre>Anime</genre>", "anime"),
            ("<genre>Drama</genre><tag>anime</tag>", "anime"),
            ("<genre>Animation</genre>", "animation"),
            ("<genre>Crime</genre>", "other"),
            ("<tag>watched</tag>", None),
            ("<genre> </genre>", None),
            ("<plot>An anime about anime.</plot>", None),
        ):
            self.assertEqual(self.told(f"<tvshow>{inside}</tvshow>").kind, kind, inside)

    def test_numbers(self):
        ids = '<uniqueid type="tvdb" default="true">12</uniqueid><uniqueid type="imdb">tt3</uniqueid>'
        self.assertEqual(self.told(f"<tvshow>{ids}</tvshow>").ids, (("imdb", "tt3"), ("tvdb", "12")))
        twice = '<uniqueid type="tvdb">12</uniqueid><uniqueid type="tvdb">13</uniqueid><uniqueid type="x">1</uniqueid>'
        self.assertEqual(self.told(f'<tvshow>{twice}<uniqueid type="mal">../a</uniqueid></tvshow>').ids, ())

    def test_a_file_that_cannot_be_believed_says_nothing(self):
        bomb = '<!DOCTYPE a [<!ENTITY b "Anime">]><tvshow><genre>&b;</genre></tvshow>'
        large = "<tvshow><genre>Anime</genre></tvshow>" + " " * naming.LARGEST
        coded = '<?xml version="1.0" encoding="x"?><a/>'
        for text in ("https://made-up.example/1", "", b"\xff\xfe\x00", bomb, large, coded):
            self.assertEqual(self.told(text), Told())
        self.assertEqual(naming.told("/nowhere/tvshow.nfo"), Told())
