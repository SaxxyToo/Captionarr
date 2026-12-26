"""C42: who may open Captionarr. Every password and code here is made up."""

import contextlib
import io
import os
import pathlib
import sqlite3
import stat
import tempfile
import threading
import traceback
import unittest
from unittest import mock

from captionarr import access, backup
from captionarr.access import DAY, HOUR, Access, AccessError, Refused
from captionarr.store import Store

GOOD = "a made-up password"
CHEAP = (2**4, 8, 1)


class Case(unittest.TestCase):
    cost = CHEAP

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = pathlib.Path(folder.name).resolve()
        self.now = 1_800_000_000.0
        patch = mock.patch.object(access, "COST", self.cost)
        patch.start()
        self.addCleanup(patch.stop)
        self.access = self.another()

    def another(self):
        return Access(self.folder, clock=lambda: self.now)

    def refused(self, reason, call, *values):
        with self.assertRaises(Refused) as caught:
            call(*values)
        self.assertEqual(caught.exception.reason, reason)
        return caught.exception

    def ready(self):
        return self.access.set_up(self.access.invite(), GOOD)

    def rows(self, sql):
        with contextlib.closing(sqlite3.connect(self.folder / access.NAME)) as db:
            return db.execute(sql).fetchall()


class Setup(Case):
    def test_the_code_makes_one_administrator_and_works_once(self):
        self.assertFalse(self.access.ready())
        code = self.access.invite()
        self.assertRegex(code, r"\A([A-HJ-NP-Z2-9]{4}-){3}[A-HJ-NP-Z2-9]{4}\Z")
        token = self.access.set_up(code, GOOD)
        self.assertTrue(self.access.ready())
        self.assertTrue(self.access.check(token).proved)
        self.refused("done", self.access.set_up, code, "another made-up one")
        self.assertIsNone(self.access.invite())
        self.assertEqual(self.rows("SELECT * FROM code"), [])
        self.access.sign_in(GOOD)

    def test_without_the_code_there_is_no_setup(self):
        self.refused("code", self.access.set_up, "", GOOD)
        self.access.invite()
        for wrong in ("", "AAAA-AAAA-AAAA-AAAA", "\ud800"):
            self.refused("code", self.access.set_up, wrong, GOOD)
        self.assertFalse(self.access.ready())

    def test_a_wrong_code_says_nothing_about_the_password(self):
        self.access.invite()
        self.refused("code", self.access.set_up, "wrong", "short")

    def test_a_code_can_be_typed_carelessly(self):
        self.access.set_up(f" {self.access.invite().lower().replace('-', ' ')}\n", GOOD)

    def test_a_code_ends_after_an_hour_and_when_there_is_a_new_one(self):
        first = self.access.invite()
        second = self.access.invite()
        self.refused("code", self.access.set_up, first, GOOD)
        self.now += HOUR
        self.refused("code", self.access.set_up, second, GOOD)
        third = self.access.invite()
        self.now += HOUR - 1
        self.access.set_up(third, GOOD)

    def test_two_at_the_same_moment_make_one_administrator(self):
        code, real, both = self.access.invite(), access._slow, threading.Barrier(2, timeout=10)

        def slow(*values):
            both.wait()  # both have passed the first look at the code
            return real(*values)

        people = {"made-up password one": self.another(), "made-up password two": self.another()}
        results = []

        def go(password):
            try:
                results.append(("in", password, people[password].set_up(code, password)))
            except Refused as no:
                results.append((no.reason, password, None))

        with mock.patch.object(access, "_slow", slow):
            threads = [threading.Thread(target=go, args=(p,)) for p in people]
            [t.start() for t in threads]
            [t.join() for t in threads]
        self.assertEqual(sorted(r[0] for r in results), ["done", "in"])
        winner = next(r for r in results if r[0] == "in")
        self.assertIsNotNone(self.access.check(winner[2]))
        self.access.sign_in(winner[1])
        self.assertEqual(self.rows("SELECT count(*) FROM administrator"), [(1,)])

    def test_the_length_of_a_password(self):
        code = self.access.invite()
        self.refused("short", self.access.set_up, code, "x" * 11)
        self.refused("long", self.access.set_up, code, "x" * 1025)
        self.access.set_up(code, "x" * 12)


class Password(Case):
    def test_only_the_right_one_signs_in(self):
        self.refused("setup", self.access.sign_in, GOOD)
        first = self.ready()
        second = self.access.sign_in(GOOD)
        self.assertNotEqual(first, second)
        self.assertIsNotNone(self.access.check(first))
        self.assertIsNotNone(self.access.check(second))
        self.refused("password", self.access.sign_in, GOOD.upper())
        self.refused("password", self.access.sign_in, "\ud800")
        with mock.patch.object(access, "_slow", side_effect=AssertionError("computed")):
            self.refused("password", self.access.sign_in, "x" * 10**6)

    def test_a_letter_typed_in_two_ways_is_the_same(self):
        self.access.set_up(self.access.invite(), "un caf\u00e9 invent\u00e9")
        self.access.sign_in("un cafe\u0301 invente\u0301")

    def test_wrong_ones_are_slowed_down_and_nobody_is_locked_out(self):
        token, waits = self.ready(), []
        for _ in range(12):
            self.refused("password", self.access.sign_in, "wrong")
            with mock.patch.object(access, "_slow", side_effect=AssertionError("computed while waiting")):
                try:
                    self.access.sign_in(GOOD)
                except Refused as no:
                    self.assertEqual(no.reason, "wait")
                    waits.append(no.wait)
                    self.now += no.wait
                except AssertionError:  # not slowed down yet. Such a try counts as well
                    waits.append(0)
        self.assertEqual(waits, [0, 0, 1, 2, 4, 8, 16, 30, 30, 30, 30, 30])
        self.assertIsNotNone(self.access.check(token))
        self.access.sign_in(GOOD)
        self.assertEqual(self.rows("SELECT * FROM misses"), [])

    def test_a_restart_or_a_second_process_gives_no_free_try(self):
        self.ready()
        for _ in range(5):
            self.refused("password", self.another().sign_in, "wrong")
        self.refused("wait", self.another().sign_in, GOOD)

    def test_a_clock_that_was_wrong_locks_nobody_out(self):
        self.ready()
        for _ in range(5):
            self.refused("password", self.access.sign_in, "wrong")
        self.now -= 365 * DAY
        self.access.sign_in(GOOD)

    def test_a_wait_is_at_least_a_second(self):
        self.ready()
        for _ in range(5):
            self.refused("password", self.access.sign_in, "wrong")
        times = iter([self.now + 0.5, self.now + 5, self.now + 5])  # the clock goes on between two looks at it
        self.access.clock = lambda: next(times)
        self.assertGreaterEqual(self.refused("wait", self.access.sign_in, GOOD).wait, 1)

    def test_one_password_at_a_time(self):
        self.ready()
        with self.access._alone():
            self.assertEqual(self.refused("wait", self.access.sign_in, GOOD).wait, 1)
        self.access.sign_in(GOOD)

    def test_a_reset_during_a_sign_in_wins(self):
        self.ready()
        real = access._slow

        def slow(*values):
            found = real(*values)
            self.another().reset()
            return found

        with mock.patch.object(access, "_slow", slow):
            self.refused("password", self.access.sign_in, GOOD)
        self.assertEqual(self.rows("SELECT * FROM session"), [])

    def test_a_higher_cost_is_taken_over_at_the_next_sign_in(self):
        self.ready()
        with mock.patch.object(access, "COST", (2**5, 8, 2)):
            self.refused("password", self.access.sign_in, "wrong")
            self.assertEqual(self.rows("SELECT n, r, p FROM administrator"), [CHEAP])
            self.access.sign_in(GOOD)
            self.assertEqual(self.rows("SELECT n, r, p FROM administrator"), [(2**5, 8, 2)])
            self.access.sign_in(GOOD)


class Sessions(Case):
    def test_it_ends_a_week_after_the_last_use(self):
        token = self.ready()
        for _ in range(3):
            self.now += 7 * DAY - 1
            self.assertIsNotNone(self.access.check(token))
        self.now += 7 * DAY
        self.assertIsNone(self.access.check(token))

    def test_it_ends_after_thirty_days_in_any_case(self):
        token = self.ready()
        for _ in range(29):
            self.now += DAY
            self.assertIsNotNone(self.access.check(token))
        self.now += DAY
        self.assertIsNone(self.access.check(token))

    def test_a_page_that_only_listens_does_not_keep_it_open(self):
        token = self.ready()
        for _ in range(6):
            self.now += DAY
            self.assertIsNotNone(self.access.check(token, use=False))
        self.now += DAY
        self.assertIsNone(self.access.check(token, use=False))

    def test_a_clock_that_was_wrong_opens_nothing_for_long(self):
        self.now += 365 * DAY
        token = self.ready()
        self.now -= 30
        self.assertIsNotNone(self.access.check(token))
        self.now -= 365 * DAY
        self.assertIsNone(self.access.check(token))

    def test_signing_out_ends_one_or_all(self):
        one, two, three = self.ready(), self.access.sign_in(GOOD), self.access.sign_in(GOOD)
        self.access.sign_out(one)
        self.assertEqual([bool(self.access.check(t)) for t in (one, two, three)], [False, True, True])
        self.access.sign_out_everywhere()
        self.assertEqual([bool(self.access.check(t)) for t in (one, two, three)], [False, False, False])

    def test_a_value_that_is_no_session(self):
        token = self.ready()
        for wrong in ("", token[:-1], token + "=", token.swapcase(), "\ud800"):
            self.assertIsNone(self.access.check(wrong))

    def test_the_password_once_more(self):
        token = self.ready()
        self.now += 600
        self.assertFalse(self.access.check(token).proved)
        self.refused("password", self.access.prove, token, "wrong")
        self.assertFalse(self.access.check(token).proved)
        self.access.prove(token, GOOD)
        self.assertTrue(self.access.check(token).proved)
        self.refused("session", self.access.prove, "nothing", GOOD)

    def test_a_wrong_password_is_no_use_of_the_session(self):
        for word, still in (("wrong", False), (GOOD, True)):
            token = self.access.sign_in(GOOD) if self.access.ready() else self.ready()
            self.now += 6 * DAY
            with contextlib.suppress(Refused):
                self.access.prove(token, word)
            self.now += 2 * DAY
            self.assertEqual(self.access.check(token) is not None, still)

    def test_a_session_that_ends_while_the_password_is_looked_at(self):
        token, real = self.ready(), access._slow

        def slow(*values):
            self.another().sign_out_everywhere()
            return real(*values)

        with mock.patch.object(access, "_slow", slow):
            self.refused("session", self.access.prove, token, GOOD)

    def test_old_ones_are_cleared_away(self):
        self.ready()
        self.now += 31 * DAY
        self.access.sign_in(GOOD)
        self.assertEqual(self.rows("SELECT count(*) FROM session"), [(1,)])

    def test_the_key_for_changes_belongs_to_one_session(self):
        one, two = self.ready(), self.access.sign_in(GOOD)
        self.assertTrue(access.may_change(one, access.change_key(one)))
        for wrong in ("", one, access.change_key(two), "\ud800"):
            self.assertFalse(access.may_change(one, wrong))


class File(Case):
    def test_a_reset_leaves_nothing_but_a_new_code(self):
        token, (old,) = self.ready(), self.rows("SELECT hash FROM administrator")
        for _ in range(5):
            self.refused("password", self.access.sign_in, "wrong")
        code = self.another().reset()
        self.assertFalse(self.access.ready())
        self.assertIsNone(self.access.check(token))
        self.refused("setup", self.access.sign_in, GOOD)
        self.assertNotIn(old[0], (self.folder / access.NAME).read_bytes())
        self.access.set_up(code, "a new made-up password")
        self.access.sign_in("a new made-up password")  # without a wait for the tries before

    def test_no_secret_is_written_or_said(self):
        code = self.access.invite()
        token, said = self.access.set_up(code, GOOD), []
        for call in (
            lambda: self.access.sign_in(GOOD + "x"),
            lambda: self.access.sign_in(GOOD + "\ud800"),
            lambda: self.access.set_up(code, GOOD),
            lambda: self.access.prove(token + "x", GOOD),
        ):
            try:
                call()
            except Refused as no:
                said += [repr(no), "".join(traceback.format_exception(no))]
        self.assertEqual(len(said), 8)
        said += [repr(self.access), repr(vars(self.access)), repr(self.access.check(token))]
        stored = b"".join(p.read_bytes() for p in self.folder.rglob("*") if p.is_file())
        for secret in (GOOD, token, code, code.replace("-", ""), access.change_key(token)):
            self.assertNotIn(secret, "\n".join(said))
            self.assertNotIn(secret.encode(), stored)

    def test_only_its_owner_can_read_it(self):
        path = self.folder / access.NAME
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        path.chmod(0o644)
        self.ready()
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        path.chmod(0o644)
        for effect in (None, PermissionError):  # a disk that ignores it, or that says so
            with mock.patch.object(os, "chmod", side_effect=effect), self.assertRaises(AccessError):
                self.access.ready()

    def test_a_file_of_another_user_is_refused(self):
        for me, fits in ((os.stat(self.folder / access.NAME).st_uid + 1, False), (0, True)):  # 0 reads everything
            with mock.patch.object(os, "geteuid", return_value=me):
                if fits:
                    self.assertFalse(self.access.ready())
                else:
                    with self.assertRaisesRegex(AccessError, "another user"):
                        self.access.ready()

    def test_a_new_file_made_by_root_goes_to_the_owner_of_the_folder(self):
        folder = self.folder.stat()
        for me, effect, calls in ((0, None, 2), (0, PermissionError, 2), (folder.st_uid or 1000, None, 0)):
            for name in (access.NAME, "record.db"):
                (self.folder / name).unlink(missing_ok=True)
            with mock.patch.object(os, "geteuid", return_value=me), \
                    mock.patch.object(os, "fchown", side_effect=effect) as given:  # fmt: skip
                if me and not folder.st_uid:  # the tests themselves run as root
                    with self.assertRaises(AccessError):
                        self.another()
                else:
                    self.another().reset()
                    self.another().reset()  # what is there already keeps its owner
            self.assertEqual([c.args[1:] for c in given.call_args_list], [(folder.st_uid, folder.st_gid)] * calls)

    def test_a_link_is_not_followed(self):
        path = self.folder / access.NAME
        path.rename(self.folder / "elsewhere")
        path.symlink_to(self.folder / "elsewhere")
        (self.folder / "elsewhere").chmod(0o644)
        with self.assertRaisesRegex(AccessError, "plain file"):
            self.access.ready()
        self.assertEqual(stat.S_IMODE((self.folder / "elsewhere").stat().st_mode), 0o644)

    def test_without_the_file_nobody_gets_in(self):
        token = self.ready()
        (self.folder / access.NAME).unlink()
        self.assertIsNone(self.access.check(token))
        self.refused("setup", self.access.sign_in, GOOD)
        self.refused("code", self.access.set_up, "", GOOD)

    def test_a_newer_file_is_left_alone(self):
        with contextlib.closing(sqlite3.connect(self.folder / access.NAME)) as db:
            db.execute("PRAGMA user_version = 99")
        before = (self.folder / access.NAME).read_bytes()
        with self.assertRaises(AccessError):
            self.another()
        self.assertEqual((self.folder / access.NAME).read_bytes(), before)

    def test_a_backup_leaves_it_out(self):
        self.ready()
        with tempfile.TemporaryDirectory() as other, Store(self.folder) as store:
            target = pathlib.Path(other).resolve() / "copy"
            backup.snapshot(store, target)
            found = {p.name for p in target.rglob("*") if p.is_file()}
            self.assertEqual(found, {"state.db", "manifest.json", "record.db"})


class Command(Case):
    def run_it(self, *given):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            return access.main([str(g) for g in given]), out.getvalue(), err.getvalue()

    def test_it_gives_a_code_that_works(self):
        Store(self.folder).close()
        token, before = self.ready(), (self.folder / "state.db").read_bytes()
        done, said, _ = self.run_it(self.folder, "reset")
        self.assertEqual(done, 0)
        self.assertIsNone(self.access.check(token))
        Access(self.folder).set_up(said.split()[-1], GOOD)
        self.assertEqual((self.folder / "state.db").read_bytes(), before)

    def test_a_wrong_folder_is_left_alone(self):
        with tempfile.TemporaryDirectory() as other:
            self.assertEqual(self.run_it(other, "reset")[0], 1)
            self.assertEqual(os.listdir(other), [])


class Cost(Case):
    cost = access.COST

    def test_the_real_cost_works(self):
        self.ready()
        self.access.sign_in(GOOD)
        self.assertEqual(self.rows("SELECT n, r, p FROM administrator"), [(2**16, 8, 2)])


if __name__ == "__main__":
    unittest.main()
