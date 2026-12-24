"""Black-box tests for the readiness check. Every file here is imaginary."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "tools/check_install.py"


class InstallTest(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.dir = Path(self.work.name)
        self.model = self.dir / "model"
        self.model.mkdir()
        for name, size in (("config.json", 12), ("model.bin", 64), ("tokenizer.json", 8)):
            (self.model / name).write_bytes(b"x" * size)
        self.state = self.dir / "state"

    def run_check(self, *args):
        return subprocess.run(
            [sys.executable, str(CHECK), *args], text=True, capture_output=True, check=False
        )

    def test_an_installation_that_is_there_is_said_to_be_there(self):
        said = self.run_check("--model", str(self.model), "--state", str(self.state))
        self.assertEqual(said.returncode, 0, said.stdout + said.stderr)
        self.assertEqual(said.stdout.count("ok"), 3)
        self.assertEqual(said.stdout.count("missing"), 0)

    def test_the_two_programs_are_reported_when_one_cannot_be_found(self):
        answer = subprocess.run(
            [sys.executable, "-c", "import sys; sys.path.insert(0, %r); import check_install; "
             "check_install.PROGRAMS = ('ffmpeg', 'a-program-nobody-has'); "
             "raise SystemExit(check_install.main(['--model', %r]))" % (str(ROOT / "tools"), str(self.model))],
            text=True, capture_output=True,
        )
        self.assertEqual(answer.returncode, 1)
        self.assertIn("a-program-nobody-has", answer.stdout)

    def test_a_model_without_a_file_says_which_one(self):
        (self.model / "tokenizer.json").unlink()
        said = self.run_check("--model", str(self.model), "--state", str(self.state))
        self.assertEqual(said.returncode, 1)
        self.assertIn("tokenizer.json", said.stdout)

    def test_an_empty_model_file_is_not_a_model(self):
        (self.model / "model.bin").write_bytes(b"")
        said = self.run_check("--model", str(self.model), "--state", str(self.state))
        self.assertEqual(said.returncode, 1)
        self.assertIn("empty", said.stdout)

    def test_a_state_folder_that_cannot_be_made_is_reported(self):
        blocker = self.dir / "blocker"
        blocker.write_text("a file where a folder should be", encoding="utf-8")
        said = self.run_check("--model", str(self.model), "--state", str(blocker / "state"))
        self.assertEqual(said.returncode, 1)
        self.assertIn("cannot be written", said.stdout)

    def test_nothing_asked_for_checks_only_the_programs(self):
        said = self.run_check()
        self.assertEqual(said.returncode, 0, said.stdout + said.stderr)
        self.assertEqual(len(said.stdout.strip().splitlines()), 3)

    def test_nothing_is_written_into_the_state_folder_afterwards(self):
        self.run_check("--model", str(self.model), "--state", str(self.state))
        self.assertEqual(list(self.state.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
