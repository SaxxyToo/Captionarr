"""Nothing of a hidden reference reaches the copy an episode is tested with (C02).

    python3 -m unittest -v tests.test_package_inputs

Needs FFmpeg. Uses the made-up episodes of C01, whose reference has terms, a voice and times found nowhere else."""

import contextlib
import io
import json
import pathlib
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tests.fixtures.episodes import generate
from tools import package_inputs as tool

ROOT = pathlib.Path(__file__).resolve().parents[1]
PICTURE, JAPANESE, ENGLISH, TRANSLATION, REFERENCE = range(5)


def remux(source, target, *before, after=()):
    base = ["ffmpeg", "-v", "error", "-nostdin", "-i", str(source), *map(str, before)]
    subprocess.run([*base, "-c", "copy", *map(str, after), str(target)], check=True)


def odd_parity(byte):
    return byte | (0 if byte.bit_count() % 2 else 0x80)


def with_picture_captions(source, folder, text, second, codec="mpeg2video", instead=None):
    """The episode with real CEA-608 captions inside its picture, from ``second`` on, or with other user data."""
    plain, marked, target = (folder / n for n in ("plain.m2v", "marked.m2v", "captioned.mkv"))
    encode = [
        "-map",
        "0:v",
        "-vf",
        "scale=320:240",
        "-c:v",
        "mpeg2video",
        "-r",
        "24000/1001",
        "-bf",
        "0",
        "-g",
        "12",
        "-f",
        "mpeg2video",
    ]
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(source), *encode, str(plain)], check=True)
    codes = [(0x14, 0x20), (0x14, 0x2E), (0x14, 0x70)]  # load, clear, bottom row
    codes += [(ord(a), ord(b)) for a, b in zip(text[::2], (text + " ")[1::2], strict=False)] + [(0x14, 0x2F)]
    data, out, frame, at, fresh = plain.read_bytes(), bytearray(), -1, 0, False
    for found in re.finditer(rb"\x00\x00\x01(.)", data, re.DOTALL):
        kind = found[1][0]
        if kind == 0:
            frame, fresh = frame + 1, True
        elif fresh and 1 <= kind <= 0xAF:
            fresh = False
            n = frame - int(second * 24)
            if n >= 0:
                pair = codes[n] if n < len(codes) else (0, 0)
                user = b"\0\0\1\xb2GA94\x03" + bytes([0x41, 0xFF, 0xFC, *map(odd_parity, pair), 0xFF])
                out += data[at : found.start()] + (instead or user)
                at = found.start()
    marked.write_bytes(bytes(out) + data[at:])
    streams = ["-map", "0:v", "-map", "1:a", "-map", "1:s", "-c", "copy"] + (
        ["-c:v", codec, "-a53cc", "1"] if codec != "mpeg2video" else []  # some builds leave captions out by default
    )
    inputs = ["-fflags", "+genpts", "-r", "24000/1001", "-i", str(marked), "-i", str(source)]
    subprocess.run(["ffmpeg", "-v", "error", *inputs, *streams, str(target)], check=True)
    return target


def encoders():
    return subprocess.run(["ffmpeg", "-v", "error", "-encoders"], capture_output=True, text=True, check=False).stdout


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is not installed")
class HiddenReference(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.shared = pathlib.Path(cls.temporary.name)
        cls.matrix = generate.load()
        cls.built = generate.build(cls.shared / "episodes")
        cls.planted = cls.matrix["planted_in_reference_only"]
        reference, translation = (cls.matrix["subtitles"][k]["events"] for k in ("reference-1", "translation-1"))
        times = lambda events: {generate._clock(t) for e in events for t in e[:2]}
        cls.reference_times = times(reference) - times(translation)

    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp(dir=self.shared))
        self.given, self.hidden = self.root / "run" / "input", self.root / "answers" / "withheld"

    def package(self, video, translation=TRANSLATION, reference=REFERENCE, audio=(ENGLISH,), speakers=False):
        return tool.package(video, list(audio), translation, reference, self.given, self.hidden, speakers)

    def with_subtitles(self, *tracks):
        """The stereo episode with these subtitle files added as streams 5, 6 and so on."""
        video, inputs, maps = self.root / "episode.mkv", [], ["-map", 0]
        for n, (ending, text) in enumerate(tracks, 1):
            path = self.root / f"added-{n}.{ending}"
            path.write_text(text, encoding="utf-8")
            inputs, maps = [*inputs, "-i", path], [*maps, "-map", f"{n}:0"]
        remux(self.built["stereo"]["video"], video, *inputs, *maps)
        return video

    def translated(self):
        return [list(e) for e in self.matrix["subtitles"]["translation-1"]["events"]]

    def refused(self, reason, *args, **kwargs):
        with self.assertRaisesRegex(tool.Refused, reason):
            self.package(*args, **kwargs)
        self.assertFalse(self.given.exists() or self.hidden.exists())
        self.assertEqual([p for p in self.root.rglob("*") if ".making-" in p.name], [], "half a copy was left behind")

    def everything_given(self):
        """All the system under test could read: names, raw bytes, and each stream and tag after decoding."""
        parts = []
        for path in self.given.rglob("*"):
            parts.append(path.name)
            parts.append(path.read_bytes().decode("latin-1"))
        video = self.given / "episode.mkv"
        info = tool.probe(video)
        parts.append(json.dumps(info))
        for s in info["streams"]:
            if s["codec_type"] == "subtitle":
                parts.append(
                    generate._run(
                        "ffmpeg", "-v", "error", "-i", video, "-map", f"0:{s['index']}", "-f", "ass", "-"
                    ).decode()
                )
        return "\n".join(parts)

    def assert_clean(self):
        given = self.everything_given()
        for term in [*self.planted, "English Dub"]:
            self.assertNotIn(term.casefold(), given.casefold())
        for time in self.reference_times:
            self.assertNotIn(time, given)

    # --- what must not get through

    def test_planted_term_voice_and_times_are_nowhere_in_the_copy(self):
        for case in ("stereo", "surround"):
            with self.subTest(case):
                self.setUp()
                source = self.built[case]["video"]
                decoded = str(tool.lines(source, REFERENCE))
                for sign in [*self.planted, *self.reference_times]:
                    self.assertIn(sign, decoded, "the episode itself must have it, or this proves nothing")
                self.package(source)
                self.assert_clean()

    def test_a_second_copy_of_the_captions_under_another_title_is_left_out(self):
        video = self.root / "episode.mkv"
        remux(self.built["stereo"]["video"], video, "-map", 0, "-map", "0:4", "-metadata:s:5", "title=Full Subtitles")
        self.package(video)
        self.assert_clean()

    def test_naming_that_copy_as_the_translation_is_refused(self):
        video = self.root / "episode.mkv"
        remux(self.built["stereo"]["video"], video, "-map", 0, "-map", "0:4", "-metadata:s:5", "title=Full Subtitles")
        self.refused("repeats the reference", video, translation=5)

    def test_captions_mixed_into_the_translation_are_refused(self):
        both = self.matrix["subtitles"]["translation-1"]["events"] + self.matrix["subtitles"]["reference-1"]["events"]
        (self.root / "both.ass").write_text(generate.ass(sorted(both)), encoding="utf-8")
        video = self.root / "episode.mkv"
        remux(self.built["stereo"]["video"], video, "-i", self.root / "both.ass", "-map", 0, "-map", "1:0")
        self.refused("repeats the reference", video, translation=5)

    def test_captions_with_other_line_breaks_are_refused(self):
        """No whole line is the same any more, but the wording is."""
        said = " ".join(e[3].replace("\\N", " ") for e in self.matrix["subtitles"]["reference-1"]["events"]).split()
        cut = [[float(n), n + 0.9, "", " ".join(said[n * 5 + 2 : n * 5 + 7])] for n in range(5)]
        (self.root / "cut.ass").write_text(generate.ass(cut), encoding="utf-8")
        video = self.root / "episode.mkv"
        remux(self.built["stereo"]["video"], video, "-i", self.root / "cut.ass", "-map", 0, "-map", "1:0")
        self.refused("repeats the reference", video, translation=5)

    def test_titles_chapters_attachments_and_files_beside_it_stay_behind(self):
        term = self.planted[0]
        (self.root / "chapters.txt").write_text(
            f";FFMETADATA1\ntitle={term}\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=5000\ntitle={term}\n",
            encoding="utf-8",
        )
        (self.root / "font.ttf").write_text(term, encoding="utf-8")
        video = self.root / "episode.mkv"
        attach = (
            "-attach",
            self.root / "font.ttf",
            "-metadata:s:t",
            "mimetype=font/ttf",
            "-metadata:s:3",
            f"title={term}",
        )
        remux(
            self.built["stereo"]["video"],
            video,
            "-i",
            self.root / "chapters.txt",
            "-map",
            0,
            "-map_metadata",
            1,
            after=attach,
        )
        (self.root / "episode.eng.ass").write_text(term, encoding="utf-8")
        self.assertIn(term, json.dumps(tool.probe(video)))
        self.package(video)
        self.assert_clean()

    def test_real_captions_inside_the_picture_are_refused_wherever_they_start(self):
        source = self.built["stereo"]["video"]
        self.assertFalse(tool.has_picture_captions(source, PICTURE))
        for codec in ("mpeg2video", "libx264"):
            if codec not in encoders():
                continue
            for second in (0, 12):
                with self.subTest(codec=codec, second=second):
                    folder = self.root / f"{codec}-{second}"
                    folder.mkdir()
                    video = with_picture_captions(source, folder, "HIDDENWORDS", second, codec)
                    read = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"movie={video}[out+subcc]", "-map", "0:s"]
                    shown = subprocess.run(
                        [*read, "-f", "srt", "-"], capture_output=True, text=True, check=False
                    ).stdout
                    self.assertIn("HIDDENWORDS", shown, "a viewer must be able to read them, or this proves nothing")
                    self.refused("inside the picture", video)

    def test_what_a_translation_carries_besides_its_lines_stays_behind(self):
        mark = f"{self.planted[0]} {self.planted[1]}"
        plain, events = generate.ass(self.translated()), self.translated()
        events[0][3] += "{" + mark + "}"
        srt = f'1\n00:00:01,000 --> 00:00:03,500\nKeep that <font face="{mark}">lamp</font> up, Orrin.\n'
        tracks = {
            "note in braces": ("ass", generate.ass(events)),
            "comment line": ("ass", plain + f"Comment: 0,0:00:01.00,0:00:02.00,Default,{mark},0,0,0,,{mark}\n"),
            "effect column": ("ass", plain.replace(",0,0,0,,Keep", f",0,0,0,{mark},Keep")),
            "style name": ("ass", plain.replace("Style: Default,", f"Style: {mark},Arial,20\nStyle: Default,")),
            "file header": ("ass", plain.replace("[Script Info]\n", f"[Script Info]\n; {mark}\nTitle: {mark}\n")),
            "speaker name": ("ass", generate.ass([[a, b, self.planted[1], t] for a, b, _, t in self.translated()])),
            "tag in SRT": ("srt", srt),
        }
        for name, track in tracks.items():
            with self.subTest(name):
                self.setUp()
                self.assertIn(self.planted[1], track[1])
                self.package(self.with_subtitles(track), translation=5)
                self.assert_clean()

    def test_speaker_names_pass_only_when_asked_for_and_not_from_the_reference(self):
        source = self.built["stereo"]["video"]
        self.assertFalse(self.package(source)["speakers"])
        self.assertEqual({x.speaker for x in tool.lines(self.given / "episode.mkv", 2)}, {""})
        self.setUp()
        self.assertTrue(self.package(source, speakers=True)["speakers"])
        self.assertEqual([x.speaker for x in tool.lines(self.given / "episode.mkv", 2)], ["s1", "s2", "s1", "s2"])
        self.setUp()
        named = generate.ass([[a, b, self.planted[1], t] for a, b, _, t in self.translated()])
        self.refused("only the reference has", self.with_subtitles(("ass", named)), translation=5, speakers=True)

    def test_a_duplicate_is_refused_however_short(self):
        track = lambda said: ("ass", generate.ass([[n + 1.0, n + 1.9, "", t] for n, t in enumerate(said)]))
        long = [f"line number {n} of the captions" for n in range(9)]
        for name, given, captions in (
            ("one word", [self.planted[0]], [self.planted[0]]),
            ("two lines", ["Yes.", "No."], ["Yes.", "No."]),
            ("other line breaks", ["Yes. No."], ["Yes.", "No."]),
            ("a few short lines of many", ["Yes.", "No."], [*long[:4], "Yes.", *long[4:], "No."]),
        ):
            with self.subTest(name):
                self.setUp()
                self.refused("repeats", self.with_subtitles(track(given), track(captions)), translation=5, reference=6)

    def test_partly_or_slightly_changed_captions_are_refused(self):
        rnd = random.Random(1)
        parts = [a + b for a in ("ba", "ke", "lo", "mi", "nu", "ra", "se", "ti") for b in ("dor", "fen", "gal", "hin")]
        invent = lambda: [[rnd.choice(parts) for _ in range(6)] for _ in range(100)]
        track = lambda said: (
            "ass",
            generate.ass([[n * 0.19, n * 0.19 + 0.15, "", " ".join(w)] for n, w in enumerate(said)]),
        )
        captions, others = invent(), invent()
        changed = [["zz" if (n * 6 + k) % 4 == 3 else w for k, w in enumerate(line)] for n, line in enumerate(captions)]
        for name, said in {
            "40 of 100 lines": captions[:40] + others[40:],
            "every fourth word changed": changed,
        }.items():
            with self.subTest(name):
                self.setUp()
                self.refused("repeats", self.with_subtitles(track(said), track(captions)), translation=5, reference=6)
        self.setUp()
        self.package(self.with_subtitles(track(others), track(captions)), translation=5, reference=6)

    def test_a_leak_through_a_title_is_noticed_in_the_finished_copy(self):
        """The last check must work on its own, whatever the step before it did."""
        self.package(self.built["stereo"]["video"])
        video = self.given / "episode.mkv"
        remux(video, self.root / "leaky.mkv", "-map", 0, "-metadata:s:2", f"title={self.planted[0]}")
        shutil.move(self.root / "leaky.mkv", video)
        source = self.built["stereo"]["video"]
        expected = json.loads((self.given / "manifest.json").read_text())["streams"]
        with self.assertRaisesRegex(tool.Refused, "only the reference has"):
            tool.verify(
                self.given,
                expected,
                tool.lines(source, REFERENCE),
                [tool.replace(x, speaker="") for x in tool.lines(source, TRANSLATION)],
            )

    def test_a_leak_inside_the_finished_subtitle_is_noticed(self):
        source = self.built["stereo"]["video"]
        self.package(source)
        video, mark = self.given / "episode.mkv", self.planted[0]
        given, hidden = tool.lines(video, 2), tool.lines(source, REFERENCE)
        expected = json.loads((self.given / "manifest.json").read_text())["streams"]
        clean = "\n".join([*tool.plain((384, 288), given), ""])
        for name, text in {
            "header": clean.replace("[Script Info]", f"[Script Info]\n; {mark}"),
            "style name": clean.replace("Style: style-1,", f"Style: {mark},"),
            "effect": clean.replace(",0,0,0,,Keep", f",0,0,0,{mark},Keep"),
            "braces": clean.replace("Keep", "{" + mark + "}Keep"),
        }.items():
            with self.subTest(name):
                (self.root / "leaky.ass").write_text(text, encoding="utf-8")
                maps = ("-map", "0:v", "-map", "0:a", "-map", "1:0", "-metadata:s:s", "language=eng")
                remux(video, self.root / "leaky.mkv", "-i", self.root / "leaky.ass", *maps)
                shutil.move(self.root / "leaky.mkv", video)
                with self.assertRaisesRegex(tool.Refused, "more than its lines"):
                    tool.verify(self.given, expected, hidden, given)

    def test_a_caption_mark_split_over_two_reads_is_found(self):
        video = with_picture_captions(self.built["stereo"]["video"], self.root, "HIDDENWORDS", 0)
        with mock.patch.object(tool, "READ", 3):
            self.assertTrue(tool.has_picture_captions(video, PICTURE))

    def test_dvd_captions_are_refused_and_their_mark_by_chance_is_not(self):
        source, start = self.built["stereo"]["video"], b"\0\0\1\xb2"
        for name, data, expected in (
            ("dvd", start + b"CC\x01\xf8\x9e", True),
            ("chance", start + b"xCC\x01\xf8xGA94\x03", False),
        ):
            with self.subTest(name):
                folder = self.root / name
                folder.mkdir()
                video = with_picture_captions(source, folder, "", 0, instead=data)
                self.assertIn(b"CC\x01\xf8", video.read_bytes(), "the bytes must be there, or this proves nothing")
                self.assertEqual(tool.has_picture_captions(video, PICTURE), expected)

    def test_the_record_says_how_close_the_translation_came(self):
        self.package(self.built["stereo"]["video"])
        found = json.loads((self.hidden / "record.json").read_text())["translation_repeats"]
        self.assertEqual(set(found), {"identical", "shared", "same", "near", "own"})
        self.assertTrue(all(0 <= share < tool.SAME_LIMIT for share in found.values()), found)
        self.assertNotIn("translation_repeats", (self.given / "manifest.json").read_text())

    def test_another_package_called_tools_does_not_get_in_the_way(self):
        other = self.root / "site" / "tools"
        other.mkdir(parents=True)
        (other / "__init__.py").write_text("", encoding="utf-8")
        code = f"import sys; sys.path.append({str(other.parent)!r}); from tools import package_inputs"
        subprocess.run([sys.executable, "-B", "-c", code], cwd=ROOT, check=True)

    # --- what must still work

    def test_the_scorer_reads_the_reference_afterwards(self):
        self.package(self.built["stereo"]["video"])
        text = tool.reference_for(self.given, self.hidden).read_text(encoding="utf-8")
        for term in self.planted:
            self.assertIn(term, text)

    def test_a_reference_of_another_episode_or_a_changed_one_is_refused(self):
        self.package(self.built["stereo"]["video"])
        other = self.root / "other"
        tool.package(self.built["surround"]["video"], [ENGLISH], TRANSLATION, REFERENCE, other / "in", other / "out")
        with self.assertRaisesRegex(tool.Refused, "another input"):
            tool.reference_for(self.given, other / "out")
        with open(self.hidden / "reference.ass", "a", encoding="utf-8") as f:
            f.write("\n")
        with self.assertRaisesRegex(tool.Refused, "changed"):
            tool.reference_for(self.given, self.hidden)

    def test_without_a_translation_no_subtitle_is_given_at_all(self):
        manifest = self.package(self.built["stereo"]["video"], translation=None)
        self.assertEqual(manifest["condition"], "audio_only")
        self.assertEqual(
            [s["codec_type"] for s in tool.probe(self.given / "episode.mkv")["streams"]], ["video", "audio"]
        )
        self.assert_clean()
        self.assertNotIn("lamp", self.everything_given())

    def test_the_dub_and_the_translation_arrive_unchanged(self):
        source = self.built["surround"]["video"]
        self.package(source)
        copy = self.given / "episode.mkv"
        self.assertEqual(generate.heard_words(copy, 0), generate.heard_words(source, 1))
        self.assertEqual(self.shown(copy, 2), self.shown(source, TRANSLATION))

    def shown(self, video, index):
        return [(x.start, x.end, x.text) for x in tool.lines(video, index)]

    def test_line_breaks_positions_and_styles_stay_recognisable(self):
        head = "[Script Info]\nScriptType: v4.00+\nPlayResX: 1280\nPlayResY: 720\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize\n"
        head += "Style: Main,Arial,20\nStyle: Signs,Arial,20\n\n[Events]\n"
        head += "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        line = "Dialogue: 0,0:00:0{0}.00,0:00:0{0}.90,{1},,0,0,0,,{2}\n"
        body = line.format(1, "Main", r"{\i1}Keep it\Nup{\i0}") + line.format(
            2, "Signs", r"{\an8\pos(640,80.5)\fnSome Font}Harbour"
        )
        body += line.format(3, "Signs", r"{\p1}m 0 0 l 10 0 10 10{\p0}")
        self.package(self.with_subtitles(("ass", head + body)), translation=5)
        copy = self.given / "episode.mkv"
        got = [(x.style, x.place, x.text) for x in tool.lines(copy, 2)]
        self.assertEqual(got, [(1, "", r"Keep it\Nup"), (2, r"\an8\pos(640,80.5)", "Harbour")])
        self.assertEqual(tool.screen(copy, 2), (1280, 720))

    def test_an_episode_that_does_not_start_at_zero_keeps_its_times(self):
        video = self.root / "episode.mkv"
        remux(self.built["stereo"]["video"], video, "-map", 0, "-output_ts_offset", "2.5")
        self.package(video)
        self.assertEqual(self.shown(self.given / "episode.mkv", 2), self.shown(video, TRANSLATION))
        self.assertEqual(self.shown(video, TRANSLATION)[0][0], "0:00:03.50")
        self.assertIn("0:00:03.50", tool.reference_for(self.given, self.hidden).read_text(encoding="utf-8"))

    def test_an_ordinary_word_in_the_reference_is_no_leak(self):
        events = [
            [
                1.0,
                3.0,
                "s1",
                "Which language, style, dialogue, duration, video and episode index was that? Lavf matroska.",
            ]
        ]
        (self.root / "plain.ass").write_text(generate.ass(events), encoding="utf-8")
        video = self.root / "episode.mkv"
        remux(self.built["stereo"]["video"], video, "-i", self.root / "plain.ass", "-map", 0, "-map", "1:0")
        self.package(video, reference=5)

    def test_the_episode_is_only_read(self):
        source = self.built["stereo"]["video"]
        before = source.read_bytes(), source.stat().st_mtime_ns, sorted(source.parent.iterdir())
        self.package(source)
        self.assertEqual((source.read_bytes(), source.stat().st_mtime_ns, sorted(source.parent.iterdir())), before)

    # --- what is refused

    def test_half_an_episode_is_refused(self):
        self.refused("shorter than it claims", self.built["video-cut-off"]["video"])

    def test_a_video_that_does_not_say_how_long_it_is_is_refused(self):
        real = tool.probe

        def without_length(video):
            info = real(video)
            info["format"].pop("duration")
            return info

        with mock.patch.object(tool, "probe", without_length):
            self.refused("how long it is", self.built["stereo"]["video"])

    def test_half_an_episode_that_starts_late_is_refused(self):
        for ending in ("mkv", "mp4"):
            with self.subTest(ending):
                video = self.root / f"late.{ending}"
                maps = ("-map", "0:v", "-map", "0:a", "-map", "0:s", "-c:s", "ass" if ending == "mkv" else "mov_text")
                picture = ("-c:v", "copy" if ending == "mkv" else "mpeg4")
                command = ["ffmpeg", "-v", "error", "-i", str(self.built["stereo"]["video"]), *maps, "-c:a", "copy"]
                late = ["-output_ts_offset", "30", "-movflags", "+faststart", str(video)]
                subprocess.run([*command, *picture, *late], check=True)
                info = tool.probe(video)["format"]
                self.assertGreater(float(info["start_time"]), 25, "it must start late, or this proves nothing")
                data = video.read_bytes()
                video.write_bytes(data[: len(data) * 6 // 10])
                self.refused("shorter than it claims", video)

    def outlasting(self, ending, *more):
        """The stereo episode with one more subtitle, which goes on for a minute after the picture."""
        late = self.root / "late.srt"
        late.write_text("1\n00:00:01,000 --> 00:00:02,000\nOne\n\n2\n00:01:00,000 --> 00:01:20,000\nTwo\n", "utf-8")
        video = self.root / f"outlasting.{ending}"
        codecs = ("-c:s", "ass") if ending == "mkv" else ("-c:v", "mpeg4", "-c:s", "mov_text")
        maps = ("-i", late, "-map", "0:v", "-map", "0:a", "-map", "0:s", "-map", "1:0")
        remux(self.built["stereo"]["video"], video, *maps, after=(*codecs, "-movflags", "+faststart", *more))
        return video

    def test_a_subtitle_that_outlasts_the_picture_does_not_make_an_episode_half(self):
        for ending in ("mkv", "mp4"):
            with self.subTest(ending):
                video = self.outlasting(ending)
                if ending == "mkv":  # MP4 leaves subtitles out of the length of the file
                    picture = tool.picture_seconds(video, PICTURE)
                    self.assertGreater(float(tool.probe(video)["format"]["duration"]), picture + 30)
                self.package(video)
                shutil.rmtree(self.given)
                shutil.rmtree(self.hidden)

    def test_half_an_episode_is_refused_also_with_a_subtitle_that_outlasts_it(self):
        for ending in ("mkv", "mp4"):
            with self.subTest(ending):
                video = self.outlasting(ending)
                data = video.read_bytes()
                video.write_bytes(data[: len(data) * 6 // 10])
                self.refused("shorter than it claims", video)

    def test_a_picture_that_stops_before_the_sound_is_refused(self):
        source, video = self.built["stereo"]["video"], self.root / "stops.mkv"
        half = str(tool.picture_seconds(source, PICTURE) / 2)
        inputs = ("-t", half, "-i", source, "-map", "1:v", "-map", "0:a", "-map", "0:s")
        remux(source, video, *inputs)
        self.refused("shorter than it claims", video)

    def test_a_picture_that_claims_more_than_it_delivers_is_refused(self):
        # Codex's case: the picture's own tag says more than its packets contain, and the sound is intact. Two
        # seconds is under the tail allowance, so only a stream's own claim can catch it.
        video, real = self.built["stereo"]["video"], tool.probe
        picture = tool.picture_seconds(video, PICTURE)

        def overstated(path):
            info = real(path)
            for s in info["streams"]:
                if s["codec_type"] == "video":
                    s.setdefault("tags", {})["DURATION"] = f"00:00:{picture + 2:09.6f}"
            return info

        with mock.patch.object(tool, "probe", overstated):
            self.refused("shorter than it claims", video)

    def test_sound_that_claims_more_than_it_delivers_is_refused(self):
        # Claude's case: a copy cut at its end loses both streams, so the sound stops short of its own claim too.
        video, real = self.built["stereo"]["video"], tool.probe

        def overstated(path):
            info = real(path)
            for s in info["streams"]:
                if s["codec_type"] == "audio":
                    heard = tool.picture_seconds(path, s["index"])
                    s.setdefault("tags", {})["DURATION"] = f"00:00:{heard + 2:09.6f}"
            return info

        with mock.patch.object(tool, "probe", overstated):
            self.refused("shorter than it claims", video)

    def test_a_length_no_stream_states_must_be_explained_by_the_sound(self):
        # Codex's case: no DURATION tags at all, so the container's length is all there is, and it says more than the
        # packets contain. Nothing in the file accounts for the difference, so it is not a tail.
        video, real = self.built["stereo"]["video"], tool.probe

        def untagged(path):
            info = real(path)
            for s in info["streams"]:
                s.get("tags", {}).pop("DURATION", None)
            info["format"]["duration"] = f"{tool.picture_seconds(path, PICTURE) + 2:.6f}"
            return info

        with mock.patch.object(tool, "probe", untagged):
            self.refused("shorter than it claims", video)

    def test_sound_that_runs_on_a_little_after_the_picture_is_a_whole_episode(self):
        whole, video = self.built["stereo"]["video"], self.root / "tail.mkv"
        remux(whole, video, "-t", "18.8", "-i", whole, "-map", "1:v", "-map", "0:a", "-map", "0:s")
        sound = next(s["index"] for s in tool.probe(video)["streams"] if s["codec_type"] == "audio")
        tail = tool.picture_seconds(video, sound) - tool.picture_seconds(video, PICTURE)
        self.assertGreater(tail, tool.MISSING_SECONDS)
        self.package(video)

    def test_without_the_lengths_of_its_streams_the_length_of_the_file_counts(self):
        video, real = self.outlasting("mkv"), tool.probe

        def renamed(name):
            def changed(path):
                info = real(path)
                for s in info["streams"]:
                    length = s.get("tags", {}).pop("DURATION", None)
                    if name and length:
                        s["tags"][name] = length
                return info

            return mock.patch.object(tool, "probe", changed)

        with renamed(None):
            self.refused("shorter than it claims", video)
        with renamed("DURATION-eng"):  # as MKVToolNix can write it. The copy is made by FFmpeg, and is checked too
            self.package(video)

    def test_damaged_subtitles_are_refused_without_their_text(self):
        argv = ["x", str(self.built["stereo"]["video"]), "--audio", "2", "--reference", "4"]
        argv += ["--input", str(self.given), "--withheld", str(self.hidden)]
        for name, text in (("line", "Dialogue: 0,secret"), ("letters", None)):
            with self.subTest(name):
                broken = mock.Mock(return_value=text)
                if text is None:
                    broken.side_effect = UnicodeDecodeError("utf-8", b"secret\xff", 6, 7, "invalid")
                errors = io.StringIO()
                with (
                    mock.patch.object(tool, "raw_ass", broken),
                    mock.patch.object(sys, "argv", argv),
                    contextlib.redirect_stderr(errors),
                ):
                    self.assertEqual(tool.main(), 2)
                self.assertNotIn("secret", errors.getvalue())
                self.assertFalse(self.given.exists() or self.hidden.exists())

    def test_wrong_streams_are_refused(self):
        source = self.built["stereo"]["video"]
        self.refused("named twice", source, translation=REFERENCE)
        self.refused("named twice", source, audio=(ENGLISH, ENGLISH))
        self.refused("audio stream is not", source, audio=(TRANSLATION,))
        self.refused("reference stream is not", source, reference=JAPANESE)
        self.refused("translation stream is not", source, translation=99)
        self.refused("at least one audio", source, audio=())

    def test_the_folders_must_be_new_and_apart(self):
        source = self.built["stereo"]["video"]
        with self.assertRaisesRegex(tool.Refused, "apart"):
            tool.package(source, [ENGLISH], TRANSLATION, REFERENCE, self.given, self.given / "answers")
        self.given.mkdir(parents=True)
        (self.given / "mine.txt").write_text("keep")
        with self.assertRaisesRegex(tool.Refused, "must be new"):
            self.package(source)
        self.assertEqual((self.given / "mine.txt").read_text(), "keep")

    def test_the_command_says_why_without_paths_or_subtitle_text(self):
        command = [sys.executable, "tools/package_inputs.py", str(self.built["stereo"]["video"]), "--audio", "2"]
        command += [
            "--translation",
            "4",
            "--reference",
            "4",
            "--input",
            str(self.given),
            "--withheld",
            str(self.hidden),
        ]
        done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (2, "", "refused: a stream is named twice\n"))
        broken = self.root / "secret-name.mkv"
        broken.write_text("not a video")
        errors = io.StringIO()
        argv = [
            "x",
            str(broken),
            "--audio",
            "2",
            "--reference",
            "4",
            "--input",
            str(self.given),
            "--withheld",
            str(self.hidden),
        ]
        with mock.patch.object(sys, "argv", argv), contextlib.redirect_stderr(errors):
            self.assertEqual(tool.main(), 2)
        self.assertNotIn("secret-name", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
