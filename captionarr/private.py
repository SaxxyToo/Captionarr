"""Small database files beside ``state.db`` that only their owner can read: the login and the record."""

from __future__ import annotations

import contextlib
import os
import sqlite3
import stat


class AccessError(Exception):
    """The file cannot be used safely."""


class Refused(Exception):
    """No, with a fixed word as the reason. Never holds what was typed.

    ``code``: wrong, used or too old. ``short`` or ``long``: the new password. ``password``: wrong. ``wait``: not
    before ``wait`` seconds. ``session``: not signed in. ``setup``: there is no administrator yet. ``done``: there is
    one. ``proof``: the password has to be typed once more. ``share``: nothing is known by this name. ``permission``:
    this may not leave the computer."""

    def __init__(self, reason: str, wait: int = 0):
        super().__init__(reason)
        self.reason, self.wait = reason, wait


def give(folder, owner) -> None:
    """All of a folder that root made here goes to ``owner``, a result of ``os.stat``. For anybody else it is theirs."""
    if os.geteuid() != 0:
        return
    with contextlib.suppress(OSError):  # some disks have no owners
        for _, _, files, here in os.fwalk(folder):
            os.fchown(here, owner.st_uid, owner.st_gid)
            for name in files:
                if os.stat(name, dir_fd=here, follow_symlinks=False).st_nlink == 1:  # not a file of somewhere else
                    os.chown(name, owner.st_uid, owner.st_gid, dir_fd=here, follow_symlinks=False)


def why(error: Exception) -> str:
    """What went wrong, with the file if it is known."""
    return ": ".join([*getattr(error, "__notes__", ()), str(error)])


def own(path) -> None:
    """Makes sure of a plain file that only its owner can read.

    A container runs as root on the folder of somebody else. Then a new file goes to the owner of the folder, or that
    person could neither back it up nor reset the login."""
    with contextlib.suppress(FileExistsError):
        new = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            if os.geteuid() == 0:
                folder = os.stat(path.parent)
                with contextlib.suppress(OSError):  # some disks have no owners
                    os.fchown(new, folder.st_uid, folder.st_gid)
        finally:
            os.close(new)
    found = os.lstat(path)
    if not stat.S_ISREG(found.st_mode):
        raise AccessError(f"{path.name} is not a plain file")
    if os.geteuid() not in (0, found.st_uid):  # whoever owns it could read it again after any change here
        raise AccessError(f"{path.name} belongs to another user")
    if stat.S_IMODE(found.st_mode) & 0o077:
        with contextlib.suppress(OSError):
            os.chmod(path, 0o600)
        if stat.S_IMODE(os.lstat(path).st_mode) & 0o077:
            raise AccessError(f"{path.name} can be read by others, and this disk does not let that be changed")


@contextlib.contextmanager
def opened(path, steps, write=False):
    """The database, made or brought up to date first. ``steps`` are the statements of each version in turn."""
    own(path)
    db = sqlite3.connect(path, isolation_level=None, timeout=10)
    try:
        db.execute("PRAGMA synchronous = FULL")
        db.execute("PRAGMA secure_delete = ON")
        if (version := db.execute("PRAGMA user_version").fetchone()[0]) > len(steps):
            raise AccessError(f"a newer Captionarr wrote {path.name}; nothing was changed")
        if write or version < len(steps):
            db.execute("BEGIN IMMEDIATE")
        if version < len(steps):  # another program may have done it in the meantime
            for statement in (s for step in steps[db.execute("PRAGMA user_version").fetchone()[0] :] for s in step):
                db.execute(statement)
            db.execute(f"PRAGMA user_version = {len(steps)}")
        yield db
        if db.in_transaction:
            db.execute("COMMIT")
    except sqlite3.Error as error:
        error.add_note(path.name)
        raise
    finally:
        db.close()  # takes back what was not committed
