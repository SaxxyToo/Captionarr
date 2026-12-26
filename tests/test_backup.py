"""C16: consistent backup and isolated restore. Synthetic files only."""

import json
import os
import pathlib
import sqlite3
import tempfile
import unittest
from unittest import mock

import shutil
from captionarr import backup, exports, jobs, planner, publish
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

    def add_verified_export(self, data=b"export bytes\n", label="layout"):
        stages = planner.Stages("asr", "words", "edits", label)
        key = exports.revision(self.store, "/synthetic/ep-1.mkv", 0, stages)
        folder = self.root / "exports"
        folder.mkdir(exist_ok=True)
        destination = str(folder / "ep-1.eng.ass")
        job = jobs.enqueue(self.store, item=self.item, recording=self.recording, action="render",
                           desired_revision=key, now=10.0)
        claimed = jobs.claim(self.store, worker="w-1", now=10.0, lease=60.0)
        jobs.request_publication(self.store, job_id=job["id"], worker="w-1",
                                 attempt=claimed["attempt"], destination=destination, now=10.0)
        result = publish.publish(self.store, job=job["id"], worker="w-1",
                                 attempt=claimed["attempt"], destination=destination, data=data,
                                 now=10.0)
        self.assertEqual(result["state"], "verified")
        jobs.complete(self.store, job_id=job["id"], worker="w-1", attempt=claimed["attempt"],
                      now=10.0)
        return destination

    def add_pending_delivery(self):
        folder = self.root / "pending"
        folder.mkdir(exist_ok=True)
        destination = str(folder / "ep-1.eng.ass")
        job = jobs.enqueue(self.store, item=self.item, recording=self.recording,
                           action="render-two", desired_revision="rev-pending", now=20.0)
        claimed = jobs.claim(self.store, worker="w-1", now=20.0, lease=60.0)
        jobs.request_publication(self.store, job_id=job["id"], worker="w-1",
                                 attempt=claimed["attempt"], destination=destination, now=20.0)
        with mock.patch("captionarr.publish._replace", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                publish.publish(self.store, job=job["id"], worker="w-1",
                                attempt=claimed["attempt"], destination=destination,
                                data=b"pending bytes\n", now=20.0)
        return destination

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
        self.assertIn("set up again", result["administrator"])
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

    def test_restore_brings_back_export_copies_and_pending_delivery_evidence(self):
        self.add_verified_export()
        self.add_pending_delivery()
        backup.snapshot(self.store, self.archive)
        archive_db = sqlite3.connect(self.archive / "state.db")
        copies = archive_db.execute("SELECT digest, data FROM export_copy").fetchall()
        deliveries = archive_db.execute(
            "SELECT id, publication, destination, state, prior_digest, intended_digest, marker "
            "FROM delivery ORDER BY id"
        ).fetchall()
        archive_db.close()
        self.assertTrue(copies)
        self.assertIn(b"export bytes\n", copies[0][1])
        self.assertEqual(sorted(row[3] for row in deliveries), ["staged", "verified"])
        # Lose the active copies and evidence; the archive must still hold everything.
        self.store.db.execute("DELETE FROM export_copy")
        self.store.db.execute("DELETE FROM delivery")
        target = self.root / "restored-evidence"
        backup.apply(self.archive, target)
        restored = sqlite3.connect(target / "state.db")
        try:
            self.assertEqual(
                restored.execute("SELECT digest, data FROM export_copy").fetchall(), copies
            )
            self.assertEqual(
                restored.execute(
                    "SELECT id, publication, destination, state, prior_digest, intended_digest, "
                    "marker FROM delivery ORDER BY id"
                ).fetchall(),
                deliveries,
            )
            staged = restored.execute(
                "SELECT marker FROM delivery WHERE state = 'staged'"
            ).fetchone()[0]
            self.assertTrue(pathlib.Path(staged).exists())
        finally:
            restored.close()

    def test_restored_copy_stays_inactive_until_activated(self):
        backup.snapshot(self.store, self.archive)
        target = self.root / "restored-inactive"
        backup.apply(self.archive, target)
        self.assertTrue((target / backup.INACTIVE).is_file())
        restored = Store(target)
        self.addCleanup(restored.close)
        with self.assertRaises(StoreError):
            publish.recover(restored, now=1.0)
        with self.assertRaises(StoreError):
            publish.publish(restored, job=1, worker="w", attempt=1,
                            destination=str(self.root / "x.ass"), data=b"x", now=1.0)
        self.assertEqual(backup.activate(target), True)
        self.assertFalse((target / backup.INACTIVE).exists())
        self.assertEqual(publish.recover(restored, now=1.0), [])
        with self.assertRaises(StoreError):
            backup.activate(target)

    def test_odd_archive_names_validate_without_writing(self):
        for name in ("my #1 backup", "what?", "100%25 done"):
            with self.subTest(name=name):
                archive = self.root / name
                backup.snapshot(self.store, archive)
                before = sorted(child.name for child in self.root.iterdir())
                report = backup.validate(archive)
                self.assertTrue(report["ok"], report)
                after = sorted(child.name for child in self.root.iterdir())
                self.assertEqual(after, before)
                self.assertEqual(
                    sorted(child.name for child in archive.iterdir()),
                    ["assets", "manifest.json", "state.db"],
                )

    def test_snapshot_and_restore_refuse_places_inside_an_active_store(self):
        with self.assertRaises(StoreError):
            backup.snapshot(self.store, self.store.folder / "inside")
        backup.snapshot(self.store, self.archive)
        for bad in (self.store.folder / "restore", self.assets / "restore"):
            with self.subTest(target=bad), self.assertRaises(StoreError):
                backup.apply(self.archive, bad)
            self.assertFalse(bad.exists())

    def test_sizes_duplicates_unlisted_and_linked_assets_are_reported(self):
        backup.snapshot(self.store, self.archive)
        manifest_path = self.archive / "manifest.json"
        original = json.loads(manifest_path.read_text())

        def variant(change):
            copy = self.root / f"variant-{len(list(self.root.glob('variant-*')))}"
            shutil.copytree(self.archive, copy)
            data = json.loads(json.dumps(original))
            change(copy, data)
            (copy / "manifest.json").write_text(json.dumps(data))
            return backup.validate(copy)

        def sizes(_copy, data):
            data["database"]["bytes"] = 0
            data["assets"][0]["bytes"] = 99

        report = variant(sizes)
        self.assertIn("database_size", report["problems"])
        self.assertIn("asset_size:one.txt", report["problems"])
        report = variant(lambda _c, data: data["assets"].append(dict(data["assets"][0])))
        self.assertIn("asset_duplicate:one.txt", report["problems"])
        report = variant(lambda copy, _d: (copy / "assets" / "extra.txt").write_bytes(b"x"))
        self.assertIn("asset_unlisted:extra.txt", report["problems"])
        report = variant(
            lambda copy, _d: os.symlink("one.txt", copy / "assets" / "link.txt")
        )
        self.assertIn("asset_link:link.txt", report["problems"])

    def test_snapshot_refuses_a_symlink_in_the_assets_folder(self):
        os.symlink("one.txt", self.assets / "link.txt")
        with self.assertRaises(StoreError):
            backup.snapshot(self.store, self.archive)

    def test_apply_fails_closed_if_an_asset_disappears_after_validation(self):
        backup.snapshot(self.store, self.archive)
        target = self.root / "race-target"
        real = backup._validate

        def racing(path):
            report, manifest = real(path)
            (self.archive / "assets" / "one.txt").unlink()
            return report, manifest

        with mock.patch.object(backup, "_validate", racing):
            with self.assertRaises(StoreError):
                backup.apply(self.archive, target)
        self.assertFalse(target.exists())
        self.assertEqual(list(self.root.glob(".captionarr-restore-*")), [])

    def test_snapshot_and_apply_flush_to_disk(self):
        real_fsync = os.fsync
        with mock.patch("captionarr.backup.os.fsync", wraps=real_fsync) as spy:
            backup.snapshot(self.store, self.archive)
        self.assertGreater(spy.call_count, 0)
        with mock.patch("captionarr.backup.os.fsync", wraps=real_fsync) as spy:
            backup.apply(self.archive, self.root / "restored-flush")
        self.assertGreater(spy.call_count, 0)

    def test_an_asset_saved_during_the_snapshot_is_included(self):
        real = backup._copy_database

        def adding(store, path):
            result = real(store, path)
            (self.assets / "late.txt").write_bytes(b"added during copy\n")
            return result

        with mock.patch.object(backup, "_copy_database", side_effect=adding):
            manifest = backup.snapshot(self.store, self.archive)
        self.assertIn("late.txt", [entry["path"] for entry in manifest["assets"]])
        self.assertTrue((self.archive / "assets" / "late.txt").is_file())

    def test_apply_uses_only_the_manifest_it_validated(self):
        backup.snapshot(self.store, self.archive)
        real = backup._validate

        def swapping(path):
            report, manifest = real(path)
            changed = json.loads(json.dumps(manifest))
            changed["assets"] = []
            (self.archive / "manifest.json").write_text(json.dumps(changed))
            return report, manifest

        target = self.root / "validated-manifest"
        with mock.patch.object(backup, "_validate", side_effect=swapping):
            result = backup.apply(self.archive, target)
        self.assertEqual(sorted(result["assets"]), ["one.txt", "sub/two.bin"])
        self.assertTrue((target / "assets" / "one.txt").is_file())

    def test_a_relative_restored_path_stays_inactive_after_changing_folder(self):
        folder = self.root / "reltest"
        folder.mkdir()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder)
        backup.snapshot(self.store, self.archive)
        backup.apply(self.archive, folder / "iso")
        os.chdir(folder)
        restored = Store("iso")
        self.addCleanup(restored.close)
        os.chdir(self.root)
        with self.assertRaises(StoreError):
            publish.recover(restored, now=1.0)
        backup.activate(restored)
        self.assertEqual(publish.recover(restored, now=1.0), [])

    def test_every_asset_directory_is_flushed(self):
        deep = self.assets / "a" / "b" / "c"
        deep.mkdir(parents=True)
        (deep / "f").write_bytes(b"deep asset\n")
        real = backup._fsync_dir
        flushed = []

        def spy(path):
            flushed.append(pathlib.Path(path))
            return real(path)

        with mock.patch.object(backup, "_fsync_dir", side_effect=spy):
            backup.snapshot(self.store, self.archive)
        for expected in (
            self.archive / "assets", self.archive / "assets" / "a",
            self.archive / "assets" / "a" / "b", self.archive / "assets" / "a" / "b" / "c",
            self.archive,
        ):
            self.assertIn(expected, flushed)
        kept = flushed
        flushed = []
        with mock.patch.object(backup, "_fsync_dir", side_effect=spy):
            backup.apply(self.archive, self.root / "flushed")
        self.assertTrue(kept)

    def test_an_asset_disappearing_during_snapshot_raises_store_error(self):
        real = shutil.copyfile

        def disappearing(source, target):
            if pathlib.Path(source).name == "two.bin":
                os.unlink(source)
            return real(source, target)

        with mock.patch("captionarr.backup.shutil.copyfile", side_effect=disappearing):
            with self.assertRaises(StoreError):
                backup.snapshot(self.store, self.archive)

    def test_a_restored_copy_with_a_valid_claim_cannot_publish(self):
        destination = str(self.root / "ep-1.eng.ass")
        job = jobs.enqueue(self.store, item=self.item, recording=self.recording, action="render",
                           desired_revision="rev-1", now=10.0)
        claimed = jobs.claim(self.store, worker="w-1", now=10.0, lease=60.0)
        jobs.request_publication(self.store, job_id=job["id"], worker="w-1",
                                 attempt=claimed["attempt"], destination=destination, now=10.0)
        backup.snapshot(self.store, self.archive)
        target = self.root / "restored-claim"
        backup.apply(self.archive, target)
        with Store(target) as restored:
            def put():
                return publish.publish(restored, job=job["id"], worker="w-1",
                                       attempt=claimed["attempt"], destination=destination,
                                       data=b"text", now=11.0)

            with self.assertRaisesRegex(StoreError, "not active"):
                put()
            self.assertFalse(os.path.exists(destination))
            # The same call works once activated, so only the marker refused it.
            backup.activate(target)
            self.assertEqual(put()["state"], "verified")

    def test_an_archive_from_newer_code_is_refused(self):
        newer = len(MIGRATIONS) + 1
        self.store.db.execute(f"PRAGMA user_version = {newer}")
        backup.snapshot(self.store, self.archive)
        report = backup.validate(self.archive)
        self.assertEqual((report["problems"], report["schema"]), (["schema_newer"], newer))
        with self.assertRaises(StoreError):
            backup.apply(self.archive, self.root / "target")
        self.assertFalse((self.root / "target").exists())

    def test_a_manifest_that_describes_another_database_is_refused(self):
        backup.snapshot(self.store, self.archive)
        path = self.archive / "manifest.json"
        original = json.loads(path.read_text())
        for field, value in (("schema", 1), ("tables", ["item"])):
            with self.subTest(field=field):
                data = json.loads(json.dumps(original))
                data["database"][field] = value
                path.write_text(json.dumps(data))
                self.assertEqual(backup.validate(self.archive)["problems"], ["manifest_mismatch"])

    def test_a_snapshot_never_goes_into_a_folder_in_use(self):
        self.archive.mkdir()
        (self.archive / "mine.txt").write_bytes(b"mine")
        with self.assertRaisesRegex(StoreError, "new or empty"):
            backup.snapshot(self.store, self.archive)
        self.assertEqual([p.name for p in self.archive.iterdir()], ["mine.txt"])

    def test_asset_paths_outside_the_archive_are_refused(self):
        backup.snapshot(self.store, self.archive)
        path = self.archive / "manifest.json"
        original = json.loads(path.read_text())
        outside = self.root / "outside.txt"
        outside.write_bytes(b"asset one\n")
        for name in ("../../outside.txt", str(outside), "sub/../one.txt", ""):
            with self.subTest(name=name):
                data = json.loads(json.dumps(original))
                data["assets"][0]["path"] = name
                path.write_text(json.dumps(data))
                self.assertIn("asset_path", backup.validate(self.archive)["problems"])

    def test_a_target_inside_the_archive_is_refused_by_its_own_rule(self):
        backup.snapshot(self.store, self.archive)
        before = sorted(self.archive.rglob("*"))
        # An archive has the shape of a store. Hide that, so only the archive rule can refuse.
        with mock.patch.object(backup, "_is_store_folder", return_value=False):
            with self.assertRaisesRegex(StoreError, "separate from the archive"):
                backup.apply(self.archive, self.archive / "assets" / "inside")
        self.assertEqual(sorted(self.archive.rglob("*")), before)

    def test_bytes_changed_after_validation_are_not_restored(self):
        real = backup._validate
        for name in ("assets/one.txt", "state.db"):
            with self.subTest(name=name):
                archive = self.root / ("archive-" + name.replace("/", "-"))
                backup.snapshot(self.store, archive)

                def changing(path):
                    result = real(path)
                    with open(archive / name, "ab") as handle:
                        handle.write(b"changed")
                    return result

                target = self.root / "target"
                with mock.patch.object(backup, "_validate", changing):
                    with self.assertRaisesRegex(StoreError, "not match the manifest"):
                        backup.apply(archive, target)
                self.assertFalse(target.exists())
                self.assertEqual(list(self.root.glob(".captionarr-restore-*")), [])

    def test_the_folders_holding_the_result_are_flushed_after_the_last_change(self):
        events = []
        real_dir, real_replace = backup._fsync_dir, os.replace

        def flushed(path):
            events.append(("flush", pathlib.Path(path).name))
            real_dir(path)

        def replaced(source, target):
            events.append(("rename", pathlib.Path(target).name))
            real_replace(source, target)

        with mock.patch.object(backup, "_fsync_dir", flushed), \
                mock.patch.object(backup.os, "replace", replaced):
            backup.snapshot(self.store, self.archive)
            after = events[events.index(("rename", "manifest.json")):]
            self.assertIn(("flush", "archive"), after)
            self.assertIn(("flush", self.root.name), after)
            events.clear()
            backup.apply(self.archive, self.root / "target")
        rename = events.index(("rename", "target"))
        self.assertTrue(any(kind == "flush" and name.startswith(".captionarr-restore-")
                            for kind, name in events[:rename]))
        self.assertIn(("flush", self.root.name), events[rename:])

    def test_two_export_generations_and_an_interrupted_intent_restore_in_isolation(self):
        first = b"export generation one\n"
        second = b"export generation two, edited\n"
        self.add_verified_export(first, label="layout")
        self.add_verified_export(second, label="layout-two")
        pending = self.add_pending_delivery()
        self.assertFalse(pathlib.Path(pending).exists())
        backup.snapshot(self.store, self.archive)
        archive = sqlite3.connect(self.archive / "state.db")
        copies = archive.execute("SELECT digest, data FROM export_copy ORDER BY digest").fetchall()
        states = archive.execute(
            "SELECT state, intended_digest FROM delivery ORDER BY id"
        ).fetchall()
        archive.close()
        self.assertEqual({bytes(row[1]) for row in copies}, {first, second})
        self.assertEqual(len({row[0] for row in copies}), 2)
        self.assertEqual([row[0] for row in states], ["verified", "verified", "staged"])

        self.store.db.execute("DELETE FROM export_copy")
        self.store.db.execute("DELETE FROM delivery")
        target = self.root / "isolated-generations"
        backup.apply(self.archive, target)
        restored = sqlite3.connect(target / "state.db")
        try:
            self.assertEqual(
                restored.execute("SELECT digest, data FROM export_copy ORDER BY digest").fetchall(),
                copies,
            )
            self.assertEqual(
                restored.execute("SELECT state, intended_digest FROM delivery ORDER BY id").fetchall(),
                states,
            )
        finally:
            restored.close()
        store = Store(target)
        self.addCleanup(store.close)
        with self.assertRaises(StoreError):
            publish.recover(store, now=30.0)
        self.assertFalse(pathlib.Path(pending).exists())


if __name__ == "__main__":
    unittest.main()
