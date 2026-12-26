"""Who may open Captionarr: one administrator, a password and sessions. See decision 0014.

Everything is in ``access.db`` beside ``state.db``, which only its owner can read. A backup does not take it along. It
holds hashes and the permissions of sharing.py: whoever reads it finds no password, no setup code and nothing to sign in
with. What is done here goes into the record first (record.py).

``python3 -m captionarr.access FOLDER reset`` is for a forgotten password. It ends every session, removes the
administrator and prints a new setup code. The library stays as it is.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import hmac
import pathlib
import secrets
import sqlite3
import sys
import threading
import time
import unicodedata
from dataclasses import dataclass

from .private import AccessError, Refused, opened, why
from .record import Record

NAME = "access.db"
LEAST, MOST = 12, 1024  # characters of a password
COST = (2**16, 8, 2)  # of scrypt: 64 MiB and about a quarter of a second
CODE = 16  # characters of a setup code, 5 bits each
LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # without I, O, 0 and 1
HOUR, DAY = 3600, 86400
CODE_LASTS = HOUR
UNUSED, LONGEST = 7 * DAY, 30 * DAY  # a session ends after so long without use, and after so long in any case
PROVED = 600  # seconds for which a typed password allows a sensitive change
NOTE = 300  # seconds between two notes that a session was used
FREE = 5  # wrong passwords before the next try has to wait
PAUSE = 30  # seconds, the longest wait
ASTRAY = 60  # seconds that a clock may be set back without ending anything

STEPS = (
    (
        "CREATE TABLE administrator (id INTEGER PRIMARY KEY CHECK (id = 1), salt BLOB NOT NULL, n INTEGER NOT NULL,"
        " r INTEGER NOT NULL, p INTEGER NOT NULL, hash BLOB NOT NULL)",
        "CREATE TABLE code (id INTEGER PRIMARY KEY CHECK (id = 1), hash BLOB NOT NULL, made REAL NOT NULL)",
        "CREATE TABLE session (hash BLOB PRIMARY KEY, made REAL NOT NULL, used REAL NOT NULL, proved REAL NOT NULL)",
        "CREATE TABLE misses (id INTEGER PRIMARY KEY CHECK (id = 1), number INTEGER NOT NULL, last REAL NOT NULL)",
    ),
    ("CREATE TABLE permission (id TEXT PRIMARY KEY, at REAL NOT NULL)",),
)


@dataclass(frozen=True)
class Session:
    proved: bool  # the password was typed a short while ago


def _digest(text: str) -> bytes:
    """Enough for a random value. A password goes through ``_slow``."""
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).digest()


def _plain(password: str) -> str:
    return unicodedata.normalize("NFKC", password)  # one letter can be typed in two ways


def _slow(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    data = _plain(password).encode("utf-8", "surrogatepass")
    return hashlib.scrypt(data, salt=salt, n=n, r=r, p=p, maxmem=256 * n * r, dklen=32)


def label(token: str) -> str:
    """A short name of a session for the record. The session cannot be found from it."""
    return hashlib.sha256(b"label" + _digest(token)).hexdigest()[:6]


def change_key(token: str) -> str:
    """What a page sends along with a change. Made from the session, and the session cannot be found from it."""
    return hmac.new(token.encode("utf-8", "surrogatepass"), b"change", hashlib.sha256).hexdigest()


def may_change(token: str, key: str) -> bool:
    return hmac.compare_digest(change_key(token).encode(), key.encode("utf-8", "surrogatepass"))


class Access:
    def __init__(self, folder, clock=time.time):
        self.path = pathlib.Path(folder) / NAME
        self.clock = clock
        self.record = Record(folder, clock)
        self._busy = threading.Lock()
        with self._open():
            pass

    def _open(self, write=False):
        return opened(self.path, STEPS, write)

    def _within(self, then: float, span: float) -> bool:
        """A time ahead of the clock counts as over, so a clock that was wrong can neither lock nor open for long."""
        return -ASTRAY <= self.clock() - then < span

    @contextlib.contextmanager
    def _alone(self):
        """One password at a time for each ``Access``, so a program makes one and keeps it.

        The others are sent away at once, so they cannot use up memory or threads."""
        if not self._busy.acquire(blocking=False):
            raise Refused("wait", 1)
        try:
            yield
        finally:
            self._busy.release()

    # the first setup

    def ready(self) -> bool:
        """Whether there is an administrator."""
        with self._open() as db:
            return db.execute("SELECT 1 FROM administrator").fetchone() is not None

    def _new_code(self, db) -> str:
        code = "".join(secrets.choice(LETTERS) for _ in range(CODE))
        db.execute("INSERT OR REPLACE INTO code VALUES (1, ?, ?)", (_digest(code), self.clock()))
        return "-".join(code[i : i + 4] for i in range(0, CODE, 4))

    def invite(self) -> str | None:
        """A new setup code, and the one before stops working. None if there is an administrator."""
        with self._open(write=True) as db:
            if db.execute("SELECT 1 FROM administrator").fetchone():
                return None
            return self._new_code(db)

    def _check_code(self, db, code: str) -> None:
        if db.execute("SELECT 1 FROM administrator").fetchone():
            raise Refused("done")
        row = db.execute("SELECT hash, made FROM code").fetchone()
        typed = _digest("".join(code.upper().replace("-", " ").split()))
        if row is None or not self._within(row[1], CODE_LASTS) or not hmac.compare_digest(row[0], typed):
            raise Refused("code")

    def set_up(self, code: str, password: str) -> str:
        """Makes the administrator and signs in. The code is checked first, so nobody else learns anything."""
        try:
            with self._open() as db:
                self._check_code(db, code)
        except Refused as no:
            if no.reason == "code":
                self.record.refused("set_up")
            raise
        if len(password) > MOST:
            raise Refused("long")
        if len(_plain(password)) < LEAST:
            raise Refused("short")
        with self._alone(), self.record.doing("set_up"):
            salt = secrets.token_bytes(16)
            made = _slow(password, salt, *COST)
            with self._open(write=True) as db:
                self._check_code(db, code)  # somebody else may have been faster
                db.execute("INSERT INTO administrator VALUES (1, ?, ?, ?, ?, ?)", (salt, *COST, made))
                db.execute("DELETE FROM code")
                return self._new_session(db)

    def reset(self) -> str:
        """Removes the administrator, every session and every permission to share. Returns a new setup code.

        For the command on the computer only. It asks nobody, so no address may lead here."""
        with self.record.doing("reset"), self._open(write=True) as db:
            for table in ("administrator", "session", "misses", "permission"):
                db.execute(f"DELETE FROM {table}")
            return self._new_code(db)

    # the password

    def _check_password(self, password: str, then, what: str, who: str | None = None):
        """Runs ``then(db)`` if the password is right, in the step that forgets the wrong ones.

        A try counts as wrong before it is looked at. So neither a crash nor a second process gives a free one."""
        with self._alone():
            with self._open(write=True) as db:
                row = db.execute("SELECT salt, n, r, p, hash FROM administrator").fetchone()
                if row is None:
                    raise Refused("setup")
                number, last = db.execute("SELECT number, last FROM misses").fetchone() or (0, 0.0)
                pause = min(PAUSE, 2 ** min(number - FREE, 10)) if number >= FREE else 0
                if self._within(last, pause):
                    raise Refused("wait", max(1, min(pause, int(last + pause - self.clock()) + 1)))
                db.execute("INSERT OR REPLACE INTO misses VALUES (1, ?, ?)", (number + 1, self.clock()))
            with self.record.doing(what, who):
                *how, stored = row
                if len(password) > MOST or not hmac.compare_digest(_slow(password, *how), stored):
                    raise Refused("password")
                fresh = None
                if tuple(how[1:]) != COST:
                    salt = secrets.token_bytes(16)
                    fresh = (salt, *COST, _slow(password, salt, *COST))
                with self._open(write=True) as db:
                    if db.execute("SELECT hash FROM administrator").fetchone() != (stored,):  # reset in the meantime
                        raise Refused("password")
                    if fresh:
                        db.execute("UPDATE administrator SET salt = ?, n = ?, r = ?, p = ?, hash = ?", fresh)
                    db.execute("DELETE FROM misses")
                    return then(db)

    def sign_in(self, password: str) -> str:
        """The secret of a new session, for the cookie. It is stored nowhere."""
        return self._check_password(password, self._new_session, "sign_in")

    def prove(self, token: str, password: str) -> None:
        """The password once more, before a sensitive change."""

        def then(db):
            if self._session(db, token) is None:
                raise Refused("session")
            now = self.clock()
            db.execute("UPDATE session SET used = ?, proved = ? WHERE hash = ?", (now, now, _digest(token)))

        if self.check(token, use=False) is None:
            raise Refused("session")
        self._check_password(password, then, "prove", label(token))

    # sessions

    def _new_session(self, db) -> str:
        for mark, made, used in db.execute("SELECT hash, made, used FROM session").fetchall():
            if not (self._within(made, LONGEST) and self._within(used, UNUSED)):
                db.execute("DELETE FROM session WHERE hash = ?", (mark,))
        token, now = secrets.token_urlsafe(32), self.clock()
        db.execute("INSERT INTO session VALUES (?, ?, ?, ?)", (_digest(token), now, now, now))
        return token

    def _session(self, db, token: str):
        row = db.execute("SELECT made, used, proved FROM session WHERE hash = ?", (_digest(token),)).fetchone()
        return row if row and self._within(row[0], LONGEST) and self._within(row[1], UNUSED) else None

    def check(self, token: str, use: bool = True) -> Session | None:
        """The session, or None. A page that only listens is no use: ``use=False``, or it would never end."""
        with self._open() as db:
            row = self._session(db, token)
            if row is None:
                return None
            if use and not self._within(row[1], NOTE):
                db.execute("UPDATE session SET used = ? WHERE hash = ?", (self.clock(), _digest(token)))
            return Session(proved=self._within(row[2], PROVED))

    def sign_out(self, token: str) -> None:
        with self.record.doing("sign_out", label(token)), self._open(write=True) as db:
            db.execute("DELETE FROM session WHERE hash = ?", (_digest(token),))

    def sign_out_everywhere(self, token: str | None = None) -> None:
        who = label(token) if token else None
        with self.record.doing("sign_out_everywhere", who), self._open(write=True) as db:
            db.execute("DELETE FROM session")

    # permissions to share, for sharing.py

    def permitted(self, share: str) -> bool:
        with self._open() as db:
            return db.execute("SELECT 1 FROM permission WHERE id = ?", (share,)).fetchone() is not None

    def permit(self, token: str, share: str, about: str, allow: bool) -> None:
        def fits(session):
            if session is None:
                raise Refused("session")
            if allow and not self._within(session[2], PROVED):
                raise Refused("proof")

        with self._open() as db:
            fits(self._session(db, token))
        with self.record.doing("allow" if allow else "forbid", label(token), about), self._open(write=True) as db:
            fits(self._session(db, token))  # it may have ended in the meantime
            if allow:
                db.execute("INSERT OR REPLACE INTO permission VALUES (?, ?)", (share, self.clock()))
            else:
                db.execute("DELETE FROM permission WHERE id = ?", (share,))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m captionarr.access", description="Administrator access.")
    parser.add_argument("folder", type=pathlib.Path, help="the folder that holds state.db")
    parser.add_argument("action", choices=("reset",), help="remove the administrator and print a new setup code")
    given = parser.parse_args(argv)
    if not (given.folder / "state.db").is_file():
        print("There is no Captionarr in this folder. Nothing was changed.", file=sys.stderr)
        return 1
    try:
        code = Access(given.folder).reset()
    except (AccessError, OSError, sqlite3.Error) as error:
        print(f"Nothing was changed: {why(error)}", file=sys.stderr)
        return 1
    print("The administrator is removed, everybody is signed out and sharing is off. The library is as it was.")
    print(f"Setup code, for one hour: {code}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
