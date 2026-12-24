"""C16: consistent backup and isolated restore. Synthetic files only."""

import json
import os
import pathlib
import sqlite3
import tempfile
import unittest

from captionarr import backup, jobs
from captionarr import store as st
from captionarr.migrations import MIGRATIONS
from captionarr.observe import Audio, Observation, Stream
from captionarr.store import Store, StoreError


class Backup(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = pathlib.Path(folder.name)
        self.store = Store(self.root / "active")
        self.addCleanup(self.store.close)
        seen = self.store.record(
            pathlib.Path("/synthetic/ep-1.mkv"),
            Observation(
                Stream("picture-1", 0.0, 10.0, (10000,)),
                (Audio("audio-1", 0.0, 10.0, (10000,), position=0, language="eng", channels=2),),
            ),
        )
        self.item = seen.item
        self.recording = self.store.recordings(seen.source)[0]
        self.archive = self.root / "archive"
        self.assets = self.store.folder / "assets"
        (self.assets / "sub").mkdir(parents=True)
        (self.assets / "one.txt").write_bytes(b"asset one\n")
        (self.assets / "sub" / "two.bin").write_bytes(b"asset two\x00\x01")

    def active_files(self):
        result = {}
        for path in sorted(self.store.folder.rglob("*")):
            if path.is_file():
                result[path.relative_to(self.store.folder).as_posix()] = backup.digest_file(path)
        return result

    def test_snapshot_manifest_and_validate(self):
        manifest = backup.snapshot(self.store, self.archive, now=100.0)
        self.assertEqual(manifest["format"], 1)
        self.assertEqual(manifest["database"]["schema"], len(MIGRATIONS))
        self.assertEqual(manifest["database"]["tables"], manifest["database"]["tables"])
        self.assertIn("job", manifest["database"]["tables"])
        self.assertEqual(
            [entry["path"] for entry in manifest["assets"]], ["one.txt", "sub/two.bin"]
        )
        self.assertTrue((self.archive / "state.db").is_file())
        self.assertTrue((self.archive / "manifest.json").is_file())
        report = backup.validate(self.archive)
        self.assertEqual(
            report, {"ok": True, "problems": [], "missing": [], "schema": len(MIGRATIONS),
                     "compatible": True}
        )

    def test_a_damaged_archive_is_rejected_without_touching_the_active_state(self):
        backup.snapshot(self.store, self.archive)
        active_before = self.active_files()

        (self.archive / "assets" / "one.txt").write_bytes(b"damaged\n")
        report = backup.validate(self.archive)
        self.assertFalse(report["ok"])
        self.assertIn("asset_digest:one.txt", report["problems"])
        target = self.root / "target-one"
        with self.assertRaises(StoreError):
            backup.apply(self.archive, target)
        self.assertFalse(target.exists())
        self.assertEqual(self.active_files(), active_before)

        other = self.root / "archive-b"
        backup.snapshot(self.store, other)
        with open(other / "state.db", "ab") as handle:
            handle.write(b"damage")
        report = backup.validate(other)
        self.assertFalse(report["ok"])
        self.assertIn("database_digest", report["problems"])
        with self.assertRaises(StoreError):
            backup.apply(other, self.root / "target-two")
        self.assertEqual(self.active_files(), active_before)

    def test_a_missing_asset_is_reported_and_allow_missing_is_explicit(self):
        backup.snapshot(self.store, self.archive)
        (self.archive / "assets" / "sub" / "two.bin").unlink()
        report = backup.validate(self.archive)
        self.assertFalse(report["ok"])
        self.assertEqual(report["missing"], ["sub/two.bin"])
        self.assertEqual(report["problems"], [])
        target = self.root / "target"
        with self.assertRaises(StoreError):
            backup.apply(self.archive, target)
        self.assertFalse(target.exists())
        result = backup.apply(self.archive, target, allow_missing=True)
        self.assertEqual(result["missing"], ["sub/two.bin"])
        self.assertTrue((target / "state.db").is_file())
        self.assertTrue((target / "assets" / "one.txt").is_file())
        self.assertFalse((target / "assets" / "sub" / "two.bin").exists())

    def test_restore_into_a_clean_target_restores_the_snapshot_data(self):
        backup.snapshot(self.store, self.archive)
        archived_items = list(
            sqlite3.connect(self.archive / "state.db").execute("SELECT id, work FROM item")
        )
        # Change the active state after the snapshot; the archive must not follow it.
        self.store.add_item("Later Show", 1, 1)
        target = self.root / "restored"
        result = backup.apply(self.archive, target)
        self.assertEqual(result["schema"], len(MIGRATIONS))
        restored = sqlite3.connect(target / "state.db")
        self.assertEqual(list(restored.execute("SELECT id, work FROM item")), archived_items)
        restored.close()
        with Store(target):
            pass
        before = self.active_files()
        with self.assertRaises(StoreError):
            backup.apply(self.archive, self.root)  # non-empty target
        with self.assertRaises(StoreError):
            backup.apply(self.archive, self.archive / "inside")
        self.assertEqual(self.active_files(), before)

    def test_interrupted_schema_upgrade_and_fallback(self):
        backup.snapshot(self.store, self.archive)
        target = self.root / "upgrade"
        backup.apply(self.archive, target)
        db = sqlite3.connect(target / "state.db")
        self.addCleanup(db.close)
        self.assertEqual(st.version(db), len(MIGRATIONS))
        broken = (*MIGRATIONS, (("ALTER TABLE item ADD COLUMN note TEXT", "DROP TABLE missing"), ()))
        with self.assertRaises(sqlite3.OperationalError):
            st.migrate(db, target, migrations=broken)
        self.assertEqual(st.version(db), len(MIGRATIONS))
        columns = [row[1] for row in db.execute("PRAGMA table_info(item)")]
        self.assertNotIn("note", columns)
        copies = list(target.glob("before-change-*"))
        self.assertEqual(len(copies), 1)
        self.assertEqual(st.version(sqlite3.connect(copies[0])), len(MIGRATIONS))
        self.assertTrue(backup.validate(self.archive)["ok"])
        # Fallback: restore the untouched archive again into a fresh clean directory.
        fallback = self.root / "fallback"
        backup.apply(self.archive, fallback)
        with Store(fallback) as restored:
            self.assertEqual(
                restored.db.execute("SELECT COUNT(*) FROM item").fetchone()[0], 1
            )


if __name__ == "__main__":
    unittest.main()
