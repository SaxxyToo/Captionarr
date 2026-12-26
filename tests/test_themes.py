"""C40: a theme brings colours and nothing else, and every page can be read in it."""

import pathlib
import re
import tempfile
import tomllib
import unittest

from captionarr import themes
from captionarr.themes import NotATheme, contrast, page, read

NORD = (themes.FOLDER / "nord.toml").read_text(encoding="utf-8")


class Files(unittest.TestCase):
    def test_only_colours_are_taken(self):
        for line in ('font = "x"', 'accent2 = "red"', 'x = "#12345"', 'x = "#1234567"', 'x = "url(http://a.example)"',
                     'x = "#123456;}body{"', "x = 5", 'x = "#123456\\n"', '[x]\ny = "#123456"', "x = []"):  # fmt: skip
            with self.subTest(line), self.assertRaisesRegex(NotATheme, "nothing else"):
                read(f"{NORD}\n{line}".encode())

    def test_colours_that_the_page_does_not_use_are_left_out(self):
        self.assertEqual(read(f'{NORD}\ncursor = "#ABCDEF"\nmode = "light"'.encode()), read(NORD.encode()))

    def test_a_file_that_is_no_theme_gets_a_clear_message(self):
        for data, said in ((b"\xff", "not TOML"), (b"a = ", "not TOML"), (b"", "missing: background"),
                           (b"#" * (themes.LARGEST + 1), "too large"),
                           (NORD.replace("color15", "other").encode(), "missing: color15$")):  # fmt: skip
            with self.subTest(said), self.assertRaisesRegex(NotATheme, said):
                read(data)

    def test_no_more_of_a_file_is_read_than_a_theme_may_have(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "colors.toml"
            path.write_text(NORD, encoding="utf-8")
            self.assertEqual(themes.load(path), read(NORD.encode()))
            with path.open("wb") as file:
                file.truncate(10**12)  # a file with a hole. Reading all of it would take a terabyte
            with self.assertRaisesRegex(NotATheme, "too large"):
                themes.load(path)

    def test_a_message_quotes_nothing_from_the_file(self):
        with self.assertRaises(NotATheme) as caught:
            read(f'{NORD}\nprivate = "/home/x"'.encode())
        self.assertNotIn("private", str(caught.exception))
        self.assertNotIn("home", str(caught.exception))


class Colours(unittest.TestCase):
    def readable(self, colors):
        for name in ("text", "soft", "accent", "good", "warn", "bad"):
            for surface in ("back", "panel", "raised"):
                self.assertGreaterEqual(contrast(colors[name], colors[surface]), 4.5, (name, surface))
        for surface in ("back", "panel", "raised"):
            self.assertGreaterEqual(contrast(colors["edge"], colors[surface]), 3)
        self.assertGreaterEqual(contrast(colors["on-fill"], colors["fill"]), 4.5)

    def test_contrast_is_the_one_of_wcag(self):
        self.assertAlmostEqual(contrast("#000000", "#ffffff"), 21)
        self.assertAlmostEqual(contrast("#777777", "#ffffff"), 4.48, 2)
        self.assertEqual(contrast("#123456", "#123456"), 1)

    def test_every_theme_that_comes_along_can_be_read(self):
        for theme in themes.built_in():
            with self.subTest(theme.id):
                self.readable(theme.colors)
                self.assertEqual(len({theme.colors[n] for n in ("good", "warn", "bad")}), 3)

    def test_a_theme_that_nobody_could_read_becomes_readable(self):
        for grey in ("#000000", "#767676", "#777777", "#808080", "#ffffff"):
            with self.subTest(grey):
                self.readable(page(dict.fromkeys(themes.NEEDED, grey)))

    def test_a_colour_that_is_good_enough_stays_as_its_creator_made_it(self):
        given = read((themes.FOLDER / "tokyo-night.toml").read_bytes())
        made = page(given)
        self.assertEqual((made["back"], made["text"], made["accent"], made["bad"]),
                         tuple(given[n] for n in ("background", "foreground", "accent", "color1")))  # fmt: skip

    def test_a_warning_is_never_green(self):
        """Osaka Jade has green where a terminal has yellow, and its yellow among the bright ones."""
        self.assertEqual(page(read((themes.FOLDER / "osaka-jade.toml").read_bytes()))["warn"], "#e5c736")


    def test_a_theme_without_a_red_still_shows_a_problem_in_its_own_colour(self):
        made = page(read((themes.FOLDER / "miasma.toml").read_bytes()))
        self.assertEqual(len({made["good"], made["warn"], made["bad"]}), 3)
        r, g, b = (int(made["bad"][n : n + 2], 16) for n in (1, 3, 5))
        self.assertGreater(r - max(g, b), 30)


class BuiltIn(unittest.TestCase):
    def test_every_file_is_listed_and_names_its_creator_and_licence(self):
        index = tomllib.loads((themes.FOLDER / "index.toml").read_text(encoding="utf-8"))["theme"]
        self.assertEqual({t["id"] for t in index} | {"index"}, {p.stem for p in themes.FOLDER.glob("*.toml")})
        self.assertEqual({t["text"] for t in index}, {p.name for p in themes.FOLDER.glob("*.license")})
        for one in index:
            self.assertTrue(one["creator"] and one["licence"], one["id"])
            self.assertRegex(one["project"], r"^https://github\.com/[\w-]+/[\w.-]+$")
            self.assertTrue((themes.FOLDER / one["text"]).read_text(encoding="utf-8").strip())

    def test_the_usual_ones_are_one_dark_and_one_light(self):
        modes = {t.id: t.mode for t in themes.built_in()}
        self.assertEqual((modes[themes.DARK], modes[themes.LIGHT]), ("dark", "light"))
        self.assertEqual({k for k, v in modes.items() if v == "light"},
                         {"catppuccin-latte", "rose-pine-dawn", "flexoki-light"})  # fmt: skip

    def test_the_style_holds_every_theme_and_only_variables(self):
        style = themes.css()
        self.assertEqual(style.count("[data-theme="), len(themes.built_in()))
        rest = re.sub(r"--[a-z-]+:#[0-9a-f]{6};|color-scheme:(dark|light);", "", style)
        rest = re.sub(r'\[data-theme="[a-z-]+"\]|:root|@media \(prefers-color-scheme:light\)|[{}\n]', "", rest)
        self.assertEqual(rest, "")


if __name__ == "__main__":
    unittest.main()
