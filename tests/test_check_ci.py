"""Exercise the CI command against a disposable checkout with no network setup."""

import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CHECK = Path(__file__).resolve().parents[1] / "tools/check_ci.py"


class CheckCommand(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "checkout"
        self.put("tools/check_ci.py", CHECK.read_text(encoding="utf-8"))
        self.put(
            "README.md",
            "[Local](docs/guide%20one.md#first-steps)\n[Remote](https://example.invalid)",
        )
        self.put("docs/guide one.md", "# First steps\n")

    def put(self, relative, data):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data, encoding="utf-8")

    def check(self, success, message, *, path=None, base=None, env_extra=None):
        env = os.environ.copy()
        env.pop("CHECK_CI_BASE", None)
        env.pop("GITHUB_EVENT_PATH", None)
        if path is not None:
            env["PATH"] = path
        if base is not None:
            env["CHECK_CI_BASE"] = base
        if env_extra:
            env.update(env_extra)
        result = subprocess.run(
            [sys.executable, "-B", str(self.root / "tools/check_ci.py")],
            cwd=self.root.parent,
            env=env,
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0 if success else 1, output)
        self.assertIn(message, output)

    def suite(self, body="self.assertTrue(True)"):
        self.put("tests/__init__.py", "")
        self.put(
            "tests/test_demo.py",
            f"import unittest\nclass Example(unittest.TestCase):\n    def test_one(self):\n        {body}\n",
        )

    def test_reports_the_sqlite_runtime_even_when_a_check_fails(self):
        self.put("README.md", "[Missing](missing.md)")
        self.check(False, f"SQLite runtime {sqlite3.sqlite_version}")

    def test_docs_only_reports_what_ran(self):
        self.check(True, "documentation only", path="")

    def test_links_anchors_and_repair(self):
        self.put("docs/guide one.md", "# Renamed\n")
        self.check(False, "missing anchor")
        self.put("docs/guide one.md", "# First steps\n[Bad](missing.md)\n")
        self.check(False, "missing target")
        self.put("docs/guide one.md", "# First steps\n```md\n[Example](missing.md)\n```\n")
        self.check(True, "1 internal link")

    def test_duplicate_headings_inline_examples_and_fragments(self):
        self.put(
            "docs/guide one.md",
            "# First steps\n# First steps\n[Second](#first-steps-1)\n`[Fake](missing)`",
        )
        self.check(True, "2 internal link")

    def test_outside_link_cannot_inspect_host_files(self):
        self.put("README.md", "[Outside](../outside.md)")
        (self.root.parent / "outside.md").write_text("# Outside", encoding="utf-8")
        self.check(False, "outside checkout")

    def test_failed_assertion_and_repair(self):
        self.suite("self.fail('deliberate failure')")
        self.check(False, "deliberate failure")
        self.suite()
        self.check(True, "1 run, 0 skipped")

    def test_skips_fail_even_with_a_passing_test(self):
        self.suite("self.skipTest('deliberate skip')")
        self.put(
            "tests/test_other.py",
            "import unittest\nclass Other(unittest.TestCase):\n    def test_ok(self): pass\n",
        )
        self.check(False, "2 run, 1 skipped")

    def test_zero_discovery_and_missing_modules(self):
        self.put("tests/__init__.py", "")
        self.check(False, "no tests discovered")
        self.suite()
        self.put("tests/test_empty.py", "")
        self.check(False, "tests/test_empty.py")

    def test_deleted_suite_is_not_docs_only(self):
        self.put("tools/check_protocol.py", "")
        self.check(False, "missing test suite")
        self.suite()
        self.check(False, "tests/test_protocol.py")

    def test_missing_media_tool_stops_fixtures(self):
        self.suite()
        self.put("tests/test_episode_fixtures.py", "raise AssertionError('must not import')\n")
        self.check(False, "ffmpeg", path="")
        binary = self.root.parent / "bin"
        binary.mkdir()
        (binary / "ffmpeg").touch()
        (binary / "ffmpeg").chmod(0o755)
        self.check(False, "ffprobe", path=str(binary))

    def test_expected_failure_is_reported_and_blocks(self):
        self.put("tests/__init__.py", "")
        self.put(
            "tests/test_demo.py",
            "import unittest\n"
            "class Example(unittest.TestCase):\n"
            "    @unittest.expectedFailure\n"
            "    def test_one(self):\n"
            "        self.fail('deliberate failure')\n",
        )
        self.check(False, "1 expected failures")

    def test_test_class_outside_discovery_is_reported(self):
        self.suite()
        self.put(
            "tests/checks.py",
            "import unittest\nclass Loose(unittest.TestCase):\n"
            "    def test_x(self): pass\n",
        )
        self.check(False, "tests/checks.py")

    def git(self, *args):
        result = subprocess.run(
            [
                "git", "-C", str(self.root),
                "-c", "user.name=Test",
                "-c", "user.email=test@example.invalid",
                "-c", "commit.gpgsign=false",
                *args,
            ],
            text=True,
            capture_output=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def test_removed_test_module_needs_a_mention(self):
        self.suite()
        self.put(
            "tests/test_old.py",
            "import unittest\nclass Old(unittest.TestCase):\n    def test_a(self): pass\n",
        )
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "base")
        base = self.git("rev-parse", "HEAD")
        (self.root / "tests/test_old.py").unlink()
        self.check(False, "missing test module: tests/test_old.py", base=base)
        event = self.root.parent / "event.json"
        event.write_text(
            '{"pull_request": {"title": "Drop old", "body": "Removes test: tests/test_old.py"}}',
            encoding="utf-8",
        )
        self.check(True, "1 run", base=base, env_extra={"GITHUB_EVENT_PATH": str(event)})

    def test_a_command_line_does_not_cover_a_removed_module(self):
        self.suite()
        self.put(
            "tests/test_old.py",
            "import unittest\nclass Old(unittest.TestCase):\n    def test_a(self): pass\n",
        )
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "base")
        base = self.git("rev-parse", "HEAD")
        (self.root / "tests/test_old.py").unlink()
        event = self.root.parent / "event.json"
        event.write_text(
            '{"pull_request": {"title": "Drop old", "body": '
            '"Ran python3 -B -m unittest tests.test_old\\nRemoves tests/test_old.py"}}',
            encoding="utf-8",
        )
        self.check(
            False,
            "missing test module: tests/test_old.py",
            base=base,
            env_extra={"GITHUB_EVENT_PATH": str(event)},
        )

    def test_unreadable_base_revision_fails(self):
        self.suite()
        self.git("init", "-q")
        self.check(False, "cannot read base revision", base="0" * 40)

    def test_a_prefix_mention_does_not_cover_a_removed_module(self):
        self.suite()
        self.put(
            "tests/test_protocol.py",
            "import unittest\nclass P(unittest.TestCase):\n    def test_a(self): pass\n",
        )
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "base")
        base = self.git("rev-parse", "HEAD")
        (self.root / "tests/test_protocol.py").unlink()
        event = self.root.parent / "event.json"
        event.write_text(
            '{"pull_request": {"title": "Update test_protocol_extra", "body": ""}}',
            encoding="utf-8",
        )
        self.check(
            False,
            "missing test module: tests/test_protocol.py",
            base=base,
            env_extra={"GITHUB_EVENT_PATH": str(event)},
        )

    def test_a_docstring_example_is_not_a_stray_test_class(self):
        self.suite()
        self.put(
            "tests/helpers.py",
            '"""Example:\n\nclass Demo(unittest.TestCase):\n"""\n',
        )
        self.check(True, "1 run")

    def test_a_multiline_test_class_outside_discovery_is_reported(self):
        self.suite()
        self.put(
            "tests/checks.py",
            "import unittest\nclass Hidden(\n    unittest.TestCase\n):\n"
            "    def test_x(self): pass\n",
        )
        self.check(False, "tests/checks.py")

    def test_an_async_test_class_outside_discovery_is_reported(self):
        self.suite()
        self.put(
            "tests/async_checks.py",
            "import unittest\nclass Later(unittest.IsolatedAsyncioTestCase):\n"
            "    async def test_x(self): pass\n",
        )
        self.check(False, "tests/async_checks.py")

    def test_an_option_like_base_is_refused(self):
        self.suite()
        self.git("init", "-q")
        self.check(False, "cannot read base revision", base="--all")

    def test_media_files_outside_the_allowlist_fail(self):
        (self.root / "episode.mkv").write_bytes(b"\x1a\x45\xdf\xa3synthetic")
        self.check(False, "media file not allowed: episode.mkv")

    def test_the_committed_tone_pair_is_allowed(self):
        source = Path(__file__).resolve().parents[1] / "tests/fixtures/media"
        media = self.root / "tests/fixtures/media"
        media.mkdir(parents=True)
        shutil.copyfile(source / "tone.wav", media / "tone.wav")
        shutil.copyfile(source / "tone.ass", media / "tone.ass")
        self.suite()
        self.check(True, "1 run, 0 skipped")

    def test_another_subtitle_file_is_rejected(self):
        (self.root / "extras").mkdir()
        (self.root / "extras" / "show.srt").write_text(
            "1\n00:00:01,000 --> 00:00:02,000\nNot a committed fixture\n", encoding="utf-8"
        )
        self.check(False, "media file not allowed: extras/show.srt")

    def test_a_media_signature_in_a_text_named_file_is_rejected(self):
        (self.root / "notes.txt").write_bytes(b"\x1a\x45\xdf\xa3not really text")
        self.check(False, "media signature in a non-media file: notes.txt")

    def test_typescript_files_are_not_media(self):
        self.put("web/src/app.ts", "export const value = 1\n")
        self.put("web/src/app.d.ts", "export type Value = string\n")
        self.suite()
        self.check(True, "1 run, 0 skipped")

    def test_mpeg_transport_stream_by_signature_is_rejected(self):
        packet = b"\x47" + b"\x00" * 187
        (self.root / "clip.txt").write_bytes(packet * 3)
        self.check(False, "media signature in a non-media file: clip.txt")

    def test_subtitle_text_under_another_name_is_rejected(self):
        (self.root / "dump.txt").write_text("[Script Info]\nTitle: leaked\n", encoding="utf-8")
        self.check(False, "media file not allowed: dump.txt (subtitle text)")
        (self.root / "dump.txt").write_text("WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nHi\n",
                                             encoding="utf-8")
        self.check(False, "media file not allowed: dump.txt (subtitle text)")
        (self.root / "dump.txt").write_text(
            "1\n00:00:01,000 --> 00:00:02,000\nPrivate line\n", encoding="utf-8"
        )
        self.check(False, "media file not allowed: dump.txt (subtitle text)")

    def test_more_media_suffixes_are_rejected(self):
        for name in ("track.ac3", "mix.eac3", "captions.ssa", "disc.mks", "book.m4b"):
            with self.subTest(name=name):
                (self.root / name).write_bytes(b"placeholder")
                self.check(False, f"media file not allowed: {name}")
                (self.root / name).unlink()

    def test_an_allowlisted_fixture_with_changed_bytes_is_rejected(self):
        media = self.root / "tests/fixtures/media"
        media.mkdir(parents=True)
        (media / "tone.wav").write_bytes(b"RIFF\x00\x00\x00\x00WAVEchanged")
        self.check(False, "allowlisted media fixture changed: tests/fixtures/media/tone.wav")
