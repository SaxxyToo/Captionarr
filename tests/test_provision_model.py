"""Black-box tests for the model provisioner. Every file and every mirror here is imaginary."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools/provision_model.py"

# A catalogue entry small enough to write by hand. The sizes are the contract the tool checks against.
FILES = {"config.json": 12, "model.bin": 7, "tokenizer.json": 5}
BODY = {name: b"x" * size for name, size in FILES.items()}

DRIVER = """
import json, sys
sys.path.insert(0, {tools!r})
import provision_model
provision_model.MODELS.update(json.loads({catalogue!r}))
raise SystemExit(provision_model.main(sys.argv[1:]))
"""


class ProvisionTest(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.dir = Path(self.work.name)
        self.mirror = self.dir / "mirror"
        self.put()  # a complete mirror of one imaginary model

    def put(self, files=None):
        """Lay out a mirror in the shape the tool asks for: <mirror>/<owner>/<repo>/resolve/main."""
        where = self.mirror / "acme" / "speech" / "resolve" / "main"
        shutil.rmtree(where.parent.parent, ignore_errors=True)  # a second call describes the mirror completely
        where.mkdir(parents=True, exist_ok=True)
        for name, body in (BODY if files is None else files).items():
            (where / name).write_bytes(body)

    def run_tool(self, *args, catalogue=None):
        """Run the real tool with an imaginary catalogue, and return what a person would see."""
        said = json.dumps({"fixture": {"repo": "acme/speech", "files": dict(FILES)}} if catalogue is None else catalogue)
        driver = DRIVER.format(tools=str(ROOT / "tools"), catalogue=said)
        return subprocess.run(
            [sys.executable, "-c", driver, *args],
            cwd=self.dir,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_the_catalogue_says_what_each_model_costs(self):
        said = subprocess.run([sys.executable, str(TOOL), "--list"], text=True, capture_output=True, check=True)
        self.assertIn("large-v3", said.stdout)
        self.assertIn("MiB", said.stdout)

    def test_a_name_outside_the_catalogue_is_refused_and_the_names_are_given(self):
        said = self.run_tool("enormous", "--into", "models")
        self.assertEqual(said.returncode, 1)
        self.assertIn("refused", said.stderr)
        self.assertIn("fixture", said.stderr)

    def test_a_model_is_fetched_with_its_record_beside_it(self):
        said = self.run_tool("fixture", "--into", "models", "--source", str(self.mirror))
        self.assertEqual(said.returncode, 0, said.stderr)
        digest = said.stdout.strip()
        for name, body in BODY.items():
            self.assertEqual((self.dir / "models/fixture" / name).read_bytes(), body)
        record = json.loads((self.dir / "models/fixture.json").read_text(encoding="utf-8"))
        self.assertEqual(record["digest"], digest)
        self.assertEqual(record["files"]["model.bin"]["size"], 7)

    def test_nothing_but_the_model_goes_into_the_model_folder(self):
        self.assertEqual(self.run_tool("fixture", "--into", "models", "--source", str(self.mirror)).returncode, 0)
        self.assertEqual(
            sorted(one.name for one in (self.dir / "models/fixture").iterdir()), sorted(FILES)
        )

    def test_a_short_file_is_refused_and_leaves_nothing_behind(self):
        self.put({**BODY, "model.bin": b"x" * 3})
        said = self.run_tool("fixture", "--into", "models", "--source", str(self.mirror))
        self.assertEqual(said.returncode, 1)
        self.assertIn("model.bin", said.stderr)
        self.assertFalse((self.dir / "models/fixture/model.bin").exists())
        self.assertFalse(list((self.dir / "models/fixture").glob("*.part")))
        self.assertFalse((self.dir / "models/fixture.json").exists())

    def test_a_missing_file_is_refused_by_name(self):
        self.put({"config.json": b"x" * 12, "model.bin": b"x" * 7})
        said = self.run_tool("fixture", "--into", "models", "--source", str(self.mirror))
        self.assertEqual(said.returncode, 1)
        self.assertIn("tokenizer.json", said.stderr)

    def test_a_folder_that_is_not_empty_is_left_alone_unless_forced(self):
        self.assertEqual(self.run_tool("fixture", "--into", "models", "--source", str(self.mirror)).returncode, 0)
        again = self.run_tool("fixture", "--into", "models", "--source", str(self.mirror))
        self.assertEqual(again.returncode, 1)
        self.assertIn("--force", again.stderr)
        forced = self.run_tool("fixture", "--into", "models", "--source", str(self.mirror), "--force")
        self.assertEqual(forced.returncode, 0, forced.stderr)

    def test_a_check_passes_what_was_fetched(self):
        self.assertEqual(self.run_tool("fixture", "--into", "models", "--source", str(self.mirror)).returncode, 0)
        again = self.run_tool("--check", "fixture", "--into", "models")
        self.assertEqual(again.returncode, 0, again.stderr)

    def test_a_check_names_what_changed(self):
        self.assertEqual(self.run_tool("fixture", "--into", "models", "--source", str(self.mirror)).returncode, 0)
        (self.dir / "models/fixture/model.bin").write_bytes(b"y" * 7)
        said = self.run_tool("--check", "fixture", "--into", "models")
        self.assertEqual(said.returncode, 1)
        self.assertIn("model.bin", said.stderr)

    def test_a_folder_with_no_record_cannot_be_checked(self):
        (self.dir / "models/fixture").mkdir(parents=True)
        for name, body in BODY.items():
            (self.dir / "models/fixture" / name).write_bytes(body)
        said = self.run_tool("--check", "fixture", "--into", "models")
        self.assertEqual(said.returncode, 1)
        self.assertIn("no record", said.stderr)

    def test_a_model_without_a_required_file_is_refused_by_the_digest(self):
        where = self.dir / "models/fixture"
        where.mkdir(parents=True)
        (where / "config.json").write_bytes(b"x" * 12)
        (where / "model.bin").write_bytes(b"x" * 7)
        (self.dir / "models/fixture.json").write_text(json.dumps({"digest": "0", "files": {}}), encoding="utf-8")
        said = self.run_tool("--check", "fixture", "--into", "models")
        self.assertEqual(said.returncode, 1)
        self.assertIn("tokenizer.json", said.stderr)


if __name__ == "__main__":
    unittest.main()
