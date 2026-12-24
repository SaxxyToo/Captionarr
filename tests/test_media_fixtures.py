"""#77: the committed synthetic audio and ASS pair, and the CI media guard."""

import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave

ROOT = pathlib.Path(__file__).resolve().parents[1]
WAV = ROOT / "tests/fixtures/media/tone.wav"
ASS = ROOT / "tests/fixtures/media/tone.ass"
CHECK = ROOT / "tools/check_ci.py"


class MediaFixtures(unittest.TestCase):
    def test_the_tone_wav_is_a_small_deterministic_sine_tone(self):
        with wave.open(str(WAV), "rb") as handle:
            self.assertEqual(
                (handle.getnchannels(), handle.getsampwidth(), handle.getframerate(),
                 handle.getnframes()),
                (1, 2, 8000, 2000),
            )
            frames = handle.readframes(2000)
        self.assertEqual(len(frames), 4000)
        self.assertNotEqual(frames, b"\x00" * 4000)
        self.assertEqual(WAV.stat().st_size, 4044)
        self.assertEqual(
            hashlib.sha256(WAV.read_bytes()).hexdigest(),
            "f9bbe28bc5af66266961c931e2cd7ae4b6c3f863428ef2b1ade242690c42d327",
        )

    def test_the_tone_ass_is_a_tiny_synthetic_subtitle_file(self):
        text = ASS.read_text(encoding="utf-8")
        self.assertIn("[Script Info]", text)
        self.assertIn("[Events]", text)
        self.assertIn("Synthetic tone fixture.", text)
        self.assertLess(ASS.stat().st_size, 1024)
        self.assertEqual(
            hashlib.sha256(ASS.read_bytes()).hexdigest(),
            "dd72ef43d16d14bff0ae390cb4e9c4a40c461e0004765ca6935fa69e1d05f8ef",
        )
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name",
             "-of", "json", str(ASS)],
            capture_output=True, text=True, check=True,
        )
        streams = json.loads(probe.stdout).get("streams", [])
        self.assertTrue(streams)
        self.assertEqual(streams[0]["codec_type"], "subtitle")

    def check_in(self, root):
        (root / "tools").mkdir(exist_ok=True)
        shutil.copyfile(CHECK, root / "tools" / "check_ci.py")
        env = os.environ.copy()
        env.pop("CHECK_CI_BASE", None)
        env.pop("GITHUB_EVENT_PATH", None)
        return subprocess.run(
            [sys.executable, "-B", str(root / "tools" / "check_ci.py")],
            cwd=root.parent, env=env, capture_output=True, text=True, timeout=20, check=False,
        )

    def test_the_guard_allows_this_pair_and_rejects_real_media(self):
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder) / "checkout"
            media = root / "tests/fixtures/media"
            media.mkdir(parents=True)
            shutil.copyfile(WAV, media / "tone.wav")
            shutil.copyfile(ASS, media / "tone.ass")
            (root / "README.md").write_text("# Synthetic checkout\n", encoding="utf-8")
            (root / "tests" / "__init__.py").write_text("", encoding="utf-8")
            (root / "tests" / "test_pass.py").write_text(
                "import unittest\nclass Pass(unittest.TestCase):\n"
                "    def test_one(self):\n        self.assertTrue(True)\n",
                encoding="utf-8",
            )
            allowed = self.check_in(root)
            self.assertEqual(allowed.returncode, 0, allowed.stdout + allowed.stderr)
            (root / "episode-show.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nPrivate\n",
                                                   encoding="utf-8")
            rejected = self.check_in(root)
            self.assertEqual(rejected.returncode, 1, rejected.stdout + rejected.stderr)
            self.assertIn("media file not allowed: episode-show.srt", rejected.stderr)
            self.assertNotIn("Private", rejected.stderr)


if __name__ == "__main__":
    unittest.main()
