"""C42: the record of what was done with the login and with sharing. Everything here is made up."""

import contextlib
import os
import pathlib
import sqlite3
import stat
import tempfile
from unittest import mock

from captionarr import access, backup, private, record

from captionarr.store import Store, StoreError
from tests.test_access import GOOD, Case


class Lines(Case):
    def lines(self):
        return [(x.what, x.who, x.about, x.result) for x in reversed(self.access.record.read().lines)]

    def test_each_step_is_there_with_its_result_and_its_session(self):
        first = self.ready()
        self.refused("password", self.access.sign_in, "wrong")
        second = self.access.sign_in(GOOD)
        self.access.prove(second, GOOD)
        self.access.sign_out(first)
        self.access.sign_out_everywhere(second)
        self.access.reset()
        a, b = access.label(first), access.label(second)
        self.assertEqual(self.lines(), [
            ("set_up", None, None, "done"),
            ("sign_in", None, None, "refused"),
            ("sign_in", None, None, "done"),
            ("prove", b, None, "done"),
            ("sign_out", a, None, "done"),
            ("sign_out_everywhere", b, None, "done"),
            ("reset", None, None, "done"),
        ])  # fmt: skip

    def test_nothing_secret_is_in_it(self):
        code = self.access.invite()
        self.refused("code", self.access.set_up, "WRNG-CDEA-BCDE-FGHJ", GOOD)
        token = self.access.set_up(code, GOOD)
        self.refused("password", self.access.sign_in, "another secret")
        self.access.sign_out(token)
        data = (self.folder / record.NAME).read_bytes()
        for secret in (GOOD, "another secret", code, code.replace("-", ""), "WRNG", token, access.change_key(token)):
            self.assertNotIn(secret.encode(), data)
        self.assertNotIn(access._digest(token), data)
        self.assertNotIn(access._digest(token).hex()[:6].encode(), data)
        self.assertEqual(len(access.label(token)), 6)
        self.assertEqual(stat.S_IMODE((self.folder / record.NAME).stat().st_mode), 0o600)

    def test_the_line_is_written_before_the_thing_is_done(self):
        self.ready()
        seen = []

        def slow(*given):
            seen.append(self.lines()[-1])
            raise MemoryError

        with mock.patch.object(access, "_slow", slow), self.assertRaises(MemoryError):
            self.access.sign_in(GOOD)
        self.assertEqual(seen, [("sign_in", None, None, None)])
        self.assertEqual(self.lines()[-1], ("sign_in", None, None, "failed"))

    def test_what_cannot_be_recorded_is_not_done(self):
        token = self.ready()
        (self.folder / record.NAME).write_bytes(b"something else" * 100)
        for call in (lambda: self.access.sign_in(GOOD), self.access.reset, lambda: self.access.sign_out(token)):
            with self.assertRaises(sqlite3.Error) as no:
                call()
            self.assertEqual(private.why(no.exception), "record.db: file is not a database")
        self.assertIsNotNone(self.access.check(token))
        self.assertTrue(self.access.ready())

    def test_a_result_that_cannot_be_written_stays_unknown(self):
        self.ready()
        with mock.patch.object(record.Record, "_end", side_effect=sqlite3.OperationalError("disk full")):
            self.assertTrue(self.access.check(self.access.sign_in(GOOD)))
        self.assertEqual(self.lines()[-1], ("sign_in", None, None, None))

    def test_wrong_codes_cannot_fill_the_disk(self):
        self.access.invite()

        def tries(number):
            for _ in range(number):
                self.refused("code", self.access.set_up, "wrong", GOOD)
            return len(self.lines())

        self.assertEqual(tries(20), 1)
        self.now += record.SELDOM
        self.assertEqual(tries(20), 2)
        self.now -= 10 * record.SELDOM  # the clock was set back
        self.assertEqual(tries(20), 3)

    def test_a_try_that_has_to_wait_adds_nothing(self):
        self.ready()
        for _ in range(access.FREE):
            self.refused("password", self.access.sign_in, "wrong")
        before = len(self.lines())
        for _ in range(20):
            self.refused("wait", self.access.sign_in, "wrong")
        self.assertEqual(len(self.lines()), before)

    def test_lines_are_only_added(self):
        self.ready()
        with contextlib.closing(sqlite3.connect(self.folder / record.NAME)) as db:
            for change in ("UPDATE line SET what = 'x'", "DELETE FROM line", "UPDATE result SET result = 'x'",
                           "DELETE FROM result"):  # fmt: skip
                with self.assertRaisesRegex(sqlite3.IntegrityError, "only added to"):
                    db.execute(change)
        with self.assertRaises(ValueError), self.access.record.doing("something else"):
            self.fail("this was done")

    def test_a_long_record_is_read_in_parts(self):
        for _ in range(5):
            self.access.reset()
        first = self.access.record.read(limit=2)
        self.assertEqual(([x.id for x in first.lines], first.more), ([5, 4], True))
        rest = self.access.record.read(before=4, limit=3, what="reset")
        self.assertEqual(([x.id for x in rest.lines], rest.more), ([3, 2, 1], False))
        self.assertEqual(self.access.record.read(what="send").lines, ())


class Upgrade(Case):
    def test_a_login_from_before_goes_on(self):
        token = self.ready()
        path = self.folder / access.NAME
        with contextlib.closing(sqlite3.connect(path)) as db:
            db.executescript("DROP TABLE permission; PRAGMA user_version = 1")
        (self.folder / record.NAME).unlink()
        again = self.another()
        self.assertIsNotNone(again.check(token))
        self.assertFalse(again.permitted("x"))
        self.assertEqual(self.rows("PRAGMA user_version"), [(len(access.STEPS),)])


class Copy(Case):
    def setUp(self):
        super().setUp()
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        self.other = pathlib.Path(other.name).resolve()
        self.ready()
        self.store = Store(self.folder)
        self.addCleanup(self.store.close)

    def test_a_backup_takes_the_record_along_and_not_the_login(self):
        backup.snapshot(self.store, self.other / "copy")
        self.assertTrue(backup.validate(self.other / "copy")["ok"])
        said = backup.apply(self.other / "copy", self.other / "back")
        self.assertIn("sharing is off", said["administrator"])
        self.assertFalse((self.other / "back" / access.NAME).exists())
        for folder in ("copy", "back"):
            self.assertEqual(stat.S_IMODE((self.other / folder / record.NAME).stat().st_mode), 0o600)
        again = access.Access(self.other / "back", clock=lambda: self.now)
        self.assertFalse(again.ready())
        self.assertEqual([x.what for x in again.record.read().lines], ["set_up"])

    def test_what_root_makes_goes_to_the_owner_of_the_folder_around_it(self):
        owner, given = self.other.stat(), []

        def note(place, user, group, **_):
            given.append((user, group))

        with mock.patch.object(os, "geteuid", return_value=0), mock.patch.object(os, "chown", note), \
                mock.patch.object(os, "fchown", note):  # fmt: skip
            backup.snapshot(self.store, self.other / "new" / "copy")
            made = sum(1 for _ in (self.other / "new").rglob("*")) + 1
            self.assertEqual(given, [(owner.st_uid, owner.st_gid)] * made)
            given.clear()
            backup.apply(self.other / "new" / "copy", self.other / "also" / "back")
            made = sum(1 for _ in (self.other / "also").rglob("*")) + 1
            self.assertEqual(given[-made:], [(owner.st_uid, owner.st_gid)] * made)
            given.clear()
            (self.other / "empty").mkdir()
            backup.apply(self.other / "new" / "copy", self.other / "empty")
            made = sum(1 for _ in (self.other / "empty").rglob("*")) + 1
            self.assertEqual(given, [(owner.st_uid, owner.st_gid)] * made)
        given.clear()
        with mock.patch.object(os, "geteuid", return_value=1000), mock.patch.object(os, "chown", note), \
                mock.patch.object(os, "fchown", note):  # fmt: skip
            private.give(self.other, owner)
        self.assertEqual(given, [])

    def test_only_what_was_made_here_is_given_away(self):
        (self.other / "mine").write_text("x")
        os.link(self.other / "mine", self.other / "linked")
        with mock.patch.object(os, "geteuid", return_value=0), mock.patch.object(os, "chown") as chown, \
                mock.patch.object(os, "fchown") as fchown:  # fmt: skip
            private.give(self.other, self.other.stat())
            self.assertEqual((chown.call_count, fchown.call_count), (0, 1))
            chown.reset_mock()
            backup.snapshot(self.store, self.other / "copy")
            self.assertEqual({c.args[0] for c in chown.call_args_list} & {"mine", "linked"}, set())

    def test_a_restore_that_fails_leaves_no_folder(self):
        backup.snapshot(self.store, self.other / "copy")
        with mock.patch.object(backup.shutil, "copyfile", side_effect=OSError("disk full")), self.assertRaises(OSError):
            backup.apply(self.other / "copy", self.other / "back")
        self.assertEqual([p.name for p in self.other.iterdir()], ["copy"])

    def test_a_changed_record_is_noticed(self):
        for name, change, problem in (
            ("a", lambda p: p.write_bytes(p.read_bytes() + b"x"), "record_digest"),
            ("d", lambda p: p.write_bytes(p.read_bytes().replace(b"set_up", b"reset!")), "record_digest"),
            ("b", lambda p: p.unlink(), "record_entry"),
            ("c", lambda p: (p.rename(p.with_name("x")), p.symlink_to("x")), "record_entry"),
        ):
            backup.snapshot(self.store, self.other / name)
            change(self.other / name / record.NAME)
            self.assertEqual(backup.validate(self.other / name)["problems"], [problem])
            with self.assertRaises(StoreError):
                backup.apply(self.other / name, self.other / "back")

    def test_a_backup_from_before_there_was_a_record(self):
        (self.folder / record.NAME).unlink()
        backup.snapshot(self.store, self.other / "copy")
        backup.apply(self.other / "copy", self.other / "back")
        self.assertFalse((self.other / "back" / record.NAME).exists())
        (self.other / "copy" / record.NAME).write_bytes(b"from elsewhere")
        self.assertEqual(backup.validate(self.other / "copy")["problems"], ["record_unlisted"])

    def test_a_damaged_record_is_said_so(self):
        (self.folder / record.NAME).write_bytes(b"something else" * 100)
        with self.assertRaisesRegex(StoreError, "record of the login"):
            backup.snapshot(self.store, self.other / "copy")
        self.assertFalse((self.other / "copy" / backup.MANIFEST).exists())
