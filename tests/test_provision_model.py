"""Black-box tests for the model provisioner. Every file, mirror and hash here is imaginary."""

import hashlib
import json
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools/provision_model.py"
COMMIT = "0123456789abcdef0123456789abcdef01234567"

# A catalogue entry small enough to write by hand. The size and the digest are the contract the tool checks.
BODY = {"config.json": b"a configuration", "model.bin": b"weights", "tokenizer.json": b"tokens"}
FILES = {name: [len(body), hashlib.sha256(body).hexdigest()] for name, body in BODY.items()}

DRIVER = """
import json, sys
sys.path.insert(0, {tools!r})
import provision_model
provision_model.MODELS.update(json.loads({catalogue!r}))
{before}
sys.exit(provision_model.main(sys.argv[1:]))
"""


def catalogue(files=None):
    return {"fixture": {"repo": "acme/speech", "commit": COMMIT, "files": dict(FILES if files is None else files)}}


class Imaginary(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.dir = Path(self.work.name)
        self.mirror = self.dir / "mirror"
        self.put()

    def put(self, files=None):
        """Lay out a mirror in the shape the tool asks for: <mirror>/<owner>/<repo>/resolve/<commit>."""
        where = self.mirror / "acme" / "speech" / "resolve" / COMMIT
        shutil.rmtree(self.mirror, ignore_errors=True)  # a second call describes the mirror completely
        where.mkdir(parents=True, exist_ok=True)
        for name, body in (BODY if files is None else files).items():
            (where / name).write_bytes(body)

    def run_tool(self, *args, said=None, before=""):
        """Run the real tool against an imaginary catalogue and return what a person would see."""
        driver = DRIVER.replace("{tools!r}", repr(str(ROOT / "tools"))).replace(
            "{catalogue!r}", repr(json.dumps(catalogue() if said is None else said))
        ).replace("{before}", before)
        return subprocess.run(
            [sys.executable, "-c", driver, *args], cwd=self.dir, text=True, capture_output=True, check=False
        )

    def fetched(self):
        return self.run_tool("fixture", "--into", "models", "--source", str(self.mirror))


class ProvisionTest(Imaginary):
    def test_the_catalogue_says_what_each_model_costs(self):
        said = subprocess.run([sys.executable, str(TOOL), "--list"], text=True, capture_output=True, check=True)
        self.assertIn("large-v3", said.stdout)
        self.assertIn("MiB", said.stdout)
        self.assertIn("files", said.stdout)

    def test_a_name_outside_the_catalogue_is_refused_and_the_names_are_given(self):
        said = self.run_tool("enormous", "--into", "models")
        self.assertEqual(said.returncode, 1)
        self.assertIn("refused", said.stderr)
        self.assertIn("fixture", said.stderr)

    def test_a_model_is_fetched_with_its_record_beside_it(self):
        said = self.fetched()
        self.assertEqual(said.returncode, 0, said.stderr)
        for name, body in BODY.items():
            self.assertEqual((self.dir / "models/fixture" / name).read_bytes(), body)
        record = json.loads((self.dir / "models/fixture.json").read_text(encoding="utf-8"))
        self.assertEqual(record["digest"], said.stdout.strip())
        self.assertEqual(record["commit"], COMMIT)
        self.assertEqual(record["files"]["model.bin"]["sha256"], FILES["model.bin"][1])

    def test_nothing_but_the_model_goes_into_the_model_folder(self):
        self.assertEqual(self.fetched().returncode, 0)
        self.assertEqual(sorted(one.name for one in (self.dir / "models/fixture").iterdir()), sorted(BODY))
        self.assertFalse(list((self.dir / "models").glob(".fixture*")))  # no staging left behind

    def test_a_file_of_the_right_length_but_another_digest_is_refused(self):
        self.put({**BODY, "model.bin": b"OTHER!!"})
        said = self.fetched()
        self.assertEqual(said.returncode, 1)
        self.assertIn("digest", said.stderr)
        self.assertIn("model.bin", said.stderr)

    def test_a_short_file_is_refused_and_leaves_nothing_behind(self):
        self.put({**BODY, "model.bin": b"xxx"})
        said = self.fetched()
        self.assertEqual(said.returncode, 1)
        self.assertIn("model.bin", said.stderr)
        self.assertFalse((self.dir / "models/fixture").exists())
        self.assertFalse((self.dir / "models/fixture.json").exists())
        self.assertFalse(list((self.dir / "models").glob("*.part")))

    def test_fetching_again_after_a_failure_is_not_refused(self):
        self.put({**BODY, "model.bin": b"short"})
        self.assertEqual(self.fetched().returncode, 1)
        self.put()  # the publisher is fine again
        said = self.fetched()
        self.assertEqual(said.returncode, 0, said.stderr)

    def test_a_missing_file_is_refused_by_name(self):
        self.put({"config.json": BODY["config.json"], "model.bin": BODY["model.bin"]})
        said = self.fetched()
        self.assertEqual(said.returncode, 1)
        self.assertIn("tokenizer.json", said.stderr)

    def test_a_folder_that_is_not_empty_is_left_alone_unless_forced(self):
        self.assertEqual(self.fetched().returncode, 0)
        again = self.fetched()
        self.assertEqual(again.returncode, 1)
        self.assertIn("--force", again.stderr)
        forced = self.run_tool("fixture", "--into", "models", "--source", str(self.mirror), "--force")
        self.assertEqual(forced.returncode, 0, forced.stderr)

    def test_a_check_passes_what_was_fetched(self):
        self.assertEqual(self.fetched().returncode, 0)
        again = self.run_tool("--check", "fixture", "--into", "models")
        self.assertEqual(again.returncode, 0, again.stderr)

    def test_a_check_names_what_changed(self):
        self.assertEqual(self.fetched().returncode, 0)
        (self.dir / "models/fixture/model.bin").write_bytes(b"weights!")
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

    def test_a_broken_record_is_refused_without_a_traceback(self):
        self.assertEqual(self.fetched().returncode, 0)
        (self.dir / "models/fixture.json").write_text("{not json", encoding="utf-8")
        said = self.run_tool("--check", "fixture", "--into", "models")
        self.assertEqual(said.returncode, 1)
        self.assertIn("cannot be read", said.stderr)
        self.assertNotIn("Traceback", said.stderr)

    def test_a_model_without_a_required_file_is_refused_by_the_digest(self):
        where = self.dir / "models/fixture"
        where.mkdir(parents=True)
        (where / "config.json").write_bytes(BODY["config.json"])
        (where / "model.bin").write_bytes(BODY["model.bin"])
        (self.dir / "models/fixture.json").write_text(
            json.dumps({"digest": "0", "files": {}}), encoding="utf-8")
        said = self.run_tool("--check", "fixture", "--into", "models")
        self.assertEqual(said.returncode, 1)
        self.assertIn("tokenizer.json", said.stderr)


class FailureTest(Imaginary):
    """Whatever fails, the answer is one line without a path, and a model that worked still works."""

    def refused(self, *args, **more):
        said = self.run_tool(*args, **more)
        self.assertEqual(said.returncode, 1, said.stdout + said.stderr)
        self.assertTrue(said.stderr.startswith("refused: "), said.stderr)
        self.assertEqual(len(said.stderr.splitlines()), 1, said.stderr)
        self.assertNotIn(self.work.name, said.stderr)
        return said.stderr

    def passes_check(self):
        said = self.run_tool("--check", "fixture", "--into", "models")
        self.assertEqual(said.returncode, 0, said.stderr)

    def left(self):
        return sorted(one.name for one in (self.dir / "models").iterdir())

    def stop(self, source, how):
        """Let one of the renames go wrong: the one that moves ``source``."""
        return (
            "import os, errno\nreal = os.replace\ndef broken(a, b):\n"
            f"    if os.path.basename(a) == {source!r}: {how}\n    return real(a, b)\nos.replace = broken"
        )

    def test_the_old_model_survives_a_last_step_that_fails(self):
        self.assertEqual(self.fetched().returncode, 0)
        kept = self.dir / "models/fixture/mark"
        for source in (".fixture", ".fixture.json"):  # the new model, and then its record
            with self.subTest(source=source):
                kept.write_text("old")
                full = self.stop(source, "raise OSError(errno.ENOSPC, 'No space left on device', str(a))")
                again = ("fixture", "--into", "models", "--source", str(self.mirror), "--force")
                self.assertIn("No space left", self.refused(*again, before=full))
                self.assertEqual(self.left(), ["fixture", "fixture.json"])
                self.assertTrue(kept.exists())
                kept.unlink()
                self.passes_check()

    def test_a_first_fetch_whose_last_step_fails_leaves_nothing(self):
        for source in (".fixture", ".fixture.json"):
            with self.subTest(source=source):
                full = self.stop(source, "raise OSError(errno.ENOSPC, 'No space left on device', str(a))")
                self.refused("fixture", "--into", "models", "--source", str(self.mirror), before=full)
                self.assertEqual(self.left(), [])

    def test_a_run_that_was_killed_in_the_last_step_gives_the_old_model_back(self):
        for source in (".fixture", ".fixture.json"):
            with self.subTest(source=source):
                shutil.rmtree(self.dir / "models", ignore_errors=True)
                self.assertEqual(self.fetched().returncode, 0)
                (self.dir / "models/fixture/mark").write_text("old")
                again = ("fixture", "--into", "models", "--source", str(self.mirror), "--force")
                self.assertEqual(self.run_tool(*again, before=self.stop(source, "os._exit(9)")).returncode, 9)
                self.assertIn("already there", self.refused("fixture", "--into", "models"))
                self.assertTrue((self.dir / "models/fixture/mark").exists())
                self.assertEqual(self.run_tool(*again).returncode, 0)
                self.assertEqual(self.left(), ["fixture", "fixture.json"])
                self.passes_check()

    def test_places_that_cannot_be_used(self):
        self.assertIn("No such file", self.refused("fixture", "--into", "models", "--source", str(self.dir / "gone")))
        (self.dir / "file").write_text("not a folder")
        self.refused("fixture", "--into", "file/models", "--source", str(self.mirror))
        self.refused("fixture", "--into", "models", "--source", "http://[")
        (self.dir / "elsewhere").mkdir()
        (self.dir / "elsewhere/mine").write_text("kept")
        (self.dir / "models").mkdir(exist_ok=True)
        (self.dir / "models/fixture").symlink_to(self.dir / "elsewhere")
        self.assertIn("link", self.refused("fixture", "--into", "models", "--source", str(self.mirror), "--force"))
        self.assertEqual((self.dir / "elsewhere/mine").read_text(), "kept")

    def test_a_server_that_breaks_off(self):
        for name, answer in (
            ("no HTTP", b"hello\r\n\r\n"),
            ("inside a chunk", b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nff\r\nabc"),
        ):
            with self.subTest(name), socket.create_server(("127.0.0.1", 0)) as server:

                def serve(server=server, answer=answer):
                    with server.accept()[0] as line:
                        line.recv(65536)
                        line.sendall(answer)

                thread = threading.Thread(target=serve, daemon=True)
                thread.start()
                self.refused("fixture", "--into", "models", "--source", f"http://127.0.0.1:{server.getsockname()[1]}")
                thread.join(10)
                self.assertEqual(self.left(), [])

    def test_records_that_are_json_and_no_record(self):
        self.assertEqual(self.fetched().returncode, 0)
        for text in ("[]", "3", '{"digest": "0", "files": []}', '{"digest": "0", "files": {"model.bin": 3}}'):
            with self.subTest(text):
                (self.dir / "models/fixture.json").write_text(text)
                self.assertIn("cannot be read", self.refused("--check", "fixture", "--into", "models"))


class CatalogueTest(unittest.TestCase):
    """What the catalogue must say, so a file list cannot be trimmed back into a model that will not load."""

    def setUp(self):
        sys.path.insert(0, str(ROOT))
        from tools import provision_model

        self.models = provision_model.MODELS

    def test_every_entry_pins_a_commit_and_a_digest_for_every_file(self):
        for name, spec in self.models.items():
            with self.subTest(model=name):
                self.assertRegex(spec["commit"], r"^[0-9a-f]{40}$")
                self.assertIn("model.bin", spec["files"])
                for file_name, (size, digest) in spec["files"].items():
                    self.assertGreater(size, 0)
                    self.assertRegex(digest, r"^[0-9a-f]{64}$")

    def test_large_v3_carries_the_two_files_it_cannot_load_without(self):
        # Both were missing from the first version of this catalogue: without vocabulary.json faster-whisper
        # cannot build the tokenizer, and without preprocessor_config.json it reads 80 mel bands instead of 128.
        files = self.models["large-v3"]["files"]
        for one in ("vocabulary.json", "preprocessor_config.json"):
            self.assertIn(one, files)

    def test_small_carries_its_vocabulary(self):
        self.assertIn("vocabulary.txt", self.models["small"]["files"])


class AgreementWithTheLibraryTest(unittest.TestCase):
    """The tool and the library must agree on what a model is, or the record means nothing."""

    def test_both_compute_the_same_digest(self):
        sys.path.insert(0, str(ROOT))
        from captionarr import whisper
        from tools import provision_model

        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "model"
            folder.mkdir()
            for name, body in BODY.items():
                (folder / name).write_bytes(body)
            (folder / "vocabulary.txt").write_bytes(b"more words")  # a file the library also digests
            mine = provision_model.digest(folder)[0]
            theirs = whisper._digest(folder)[0]
        self.assertEqual(mine, theirs)


if __name__ == "__main__":
    unittest.main()
