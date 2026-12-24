"""Publish one verified sidecar with crash recovery (C14).

The destination is never written in place. Bytes are staged in a short-named
temporary file in the destination's own folder, the intent is persisted first
with the prior and intended digests and the recovery marker, the job's active
claim and the newest reservation are checked again right before one
``os.replace``, and the installed bytes are read back and verified. Only a
missing destination or one whose bytes still equal our last verified delivery,
there or at the place it was renamed from, may be written; anything else — a person's file, a hand edit, a symlink, a
non-subtitle name — is refused and left alone. A ``delivery`` row lets a
restart say which of old, new or unknown bytes the destination holds.
Synthetic files only; no media is embedded.

The calls to ``_write_temp`` and ``_replace`` are module-level so tests can stop
between steps and simulate a crash, a full destination or another writer.
"""

from __future__ import annotations

import errno
import hashlib
import math
import os
import secrets
import stat
import time

from . import backup, jobs, observe
from .store import StoreError, _writing

SUBTITLE_SUFFIXES = (".ass", ".srt")
EMBED_SUFFIXES = (".mkv",)  # a separate video with one subtitle track added
SUPPORTED_SUFFIXES = SUBTITLE_SUFFIXES + EMBED_SUFFIXES
COLUMNS = (
    "id, publication, destination, state, prior_digest, intended_digest, "
    "installed_digest, marker, source_ref, source_path, source_blocks, "
    "created, updated"
)


class Refused(StoreError):
    """A publication the store will not carry out."""


def digest_bytes(data):
    return hashlib.sha256(bytes(data)).hexdigest()


def digest_file(path):
    """Digest of the bytes at ``path``, or None when nothing is there."""
    try:
        with open(path, "rb") as handle:
            digest = hashlib.sha256()
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
        return digest.hexdigest()
    except FileNotFoundError:
        return None


BLOCK = 1 << 20  # a video is copied, and its beginning recognized, in blocks of this size
SHORT = 1 << 20  # bytes that may be read while the database is locked: every subtitle, and no video


def _digest_ahead(path, known):
    """The digest of a file, read before the database is locked and kept in ``known`` for :func:`_digest_now`."""
    try:
        before = observe.state(path)
    except FileNotFoundError:
        return digest_file(path)
    digest = digest_file(path)
    if digest is not None and observe.state(path) == before:
        known[before] = digest
    return digest


def _digest_now(path, known):
    """The digest of a file while the database is locked, when nobody else can write.

    A long file is not read here. It has to be the one that was read ahead, unchanged; a rename does not matter.
    Otherwise this fails like a file that cannot be read, so nothing is decided about it."""
    try:
        now = observe.state(path)
    except FileNotFoundError:
        return digest_file(path)
    if now[2] <= SHORT:
        return digest_file(path)
    if now not in known:
        raise OSError(errno.EBUSY, "a video changed while it was checked; try again")
    return known[now]


def _write_temp(path, data):
    descriptor = os.open(
        path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o666
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        _remove(path)
        raise


def _write_temp_from(path, source):
    """Stage a copy of a file, streaming it so a video is never held in memory."""
    descriptor = os.open(
        path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o666
    )
    try:
        with os.fdopen(descriptor, "wb") as handle, open(source, "rb") as origin:
            for block in iter(lambda: origin.read(BLOCK), b""):
                handle.write(block)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        _remove(path)
        raise


def _blocks(source):
    """The digests of all blocks of a file, one after the other."""
    with open(source, "rb") as handle:
        return b"".join(hashlib.sha256(block).digest() for block in iter(lambda: handle.read(BLOCK), b""))


def _beginning(row, marker, source=None):
    """The state of a half-written copy when every byte of it was ours, or None. This reads all of it.

    With ``source``, the same video built again, any length can be compared. Recovery has only the digests of the
    blocks, so a copy that stops inside a block is not proven there."""
    if not marker or row["source_blocks"] is None:
        return None
    try:
        if not stat.S_ISREG(os.lstat(marker).st_mode):
            return None
        before = observe.state(marker)
        with open(marker, "rb") as handle, open(source or os.devnull, "rb") as whole:
            for n, block in enumerate(iter(lambda: handle.read(BLOCK), b"")):
                if source:
                    ours = block == whole.read(len(block))
                else:
                    ours = hashlib.sha256(block).digest() == row["source_blocks"][n * 32 : n * 32 + 32]
                if not ours:
                    return None
        return before
    except OSError:
        return None


def _remove_beginning(marker, proven):
    """Delete a half-written copy if it is still the file that :func:`_beginning` proved."""
    if proven is None or observe.state(marker) != proven:
        return False
    _remove(marker)
    return True


def _clear_leftovers(store, destination, intended, source, at):
    """Remove what earlier attempts at the same video left behind and recovery could not prove."""
    for row in delivery(store, destination=destination):
        if row["state"] == "unresolved" and row["intended_digest"] == intended and row["marker"]:
            try:
                if _remove_beginning(row["marker"], _beginning(row, row["marker"], source)):
                    _advance(store, row["id"], at, "unresolved", state="abandoned", marker=None)
            except OSError:
                pass  # it can go the next time


def _source_place(db, row):
    """Where the source of a staged video has to be, or None when another video was recorded there since."""
    found = db.execute(
        "SELECT source FROM sighting WHERE path = ? AND until IS NULL ORDER BY id DESC LIMIT 1", (row["source_path"],)
    ).fetchone()
    return os.fsdecode(row["source_path"]) if found and found["source"] == row["source_ref"] else None


def _source_ahead(store, row):
    """The state of the source of a staged video, or None when it is not the recorded one. This reads all of it."""
    if row["source_ref"] is None:
        return None
    try:
        place = _source_place(store.db, row)
        seen = None if place is None else observe.observe(place)
    except (observe.Unusable, OSError):
        return None
    return seen.state if seen is not None and store.is_source(row["source_ref"], seen) else None


def _source_still(db, row, state):
    """Whether the source is the file that had this ``state`` when it was observed. Short enough for a locked database."""
    if row["source_ref"] is None:
        return True
    try:
        place = _source_place(db, row)
        return None not in (place, state) and observe.state(place) == state
    except OSError:
        return False


def _replace(source, destination):
    os.replace(source, destination)


def _sync_dir(folder):
    try:
        descriptor = os.open(folder, os.O_RDONLY)
    except OSError:
        return
    try:
        try:
            os.fsync(descriptor)
        except OSError:
            pass
    finally:
        os.close(descriptor)


def _remove(path):
    if path is None:
        return
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


def _folder(destination):
    return os.path.dirname(os.path.abspath(destination)) or "."


def _remove_if_ours(path, expected, known=None):
    """Delete a marker only when its bytes are the ones we staged. ``known`` is for a locked database."""
    if path and (digest_file(path) if known is None else _digest_now(path, known)) == expected:
        _remove(path)
        return True
    return False


def _remove_unfinished(path, data):
    """Delete a staged copy that a stopped process left behind half-written.

    Only a regular file that is the beginning of our own text goes, so nothing can be lost.
    Anything else at that name stays.
    """
    try:
        found = os.lstat(path)
        if not stat.S_ISREG(found.st_mode) or found.st_size >= len(data):
            return False
        with open(path, "rb") as handle:
            if not data.startswith(handle.read(len(data))):
                return False
    except FileNotFoundError:
        return False
    _remove(path)
    return True


def _saved_copy(db, digest):
    """The text we meant to publish, saved with the intent, or None."""
    row = db.execute("SELECT data FROM export_copy WHERE digest = ?", (digest,)).fetchone()
    return row["data"] if row and digest_bytes(row["data"]) == digest else None


def _decode(row):
    return {name: row[name] for name in COLUMNS.split(", ")}


def _get(store, delivery_id):
    row = store.db.execute(f"SELECT {COLUMNS} FROM delivery WHERE id = ?", (delivery_id,)).fetchone()
    if row is None:
        raise StoreError("there is no such delivery")
    return _decode(row)


def _update(store, delivery_id, at, **fields):
    fields["updated"] = at
    assignments = ", ".join(f"{name} = ?" for name in fields)
    with _writing(store.db):
        store.db.execute(
            f"UPDATE delivery SET {assignments} WHERE id = ?",
            (*fields.values(), delivery_id),
        )
    return _get(store, delivery_id)


def _advance(store, delivery_id, at, from_state, **fields):
    """Change a delivery only from the state the caller last saw."""
    fields["updated"] = at
    assignments = ", ".join(f"{name} = ?" for name in fields)
    with _writing(store.db):
        changed = store.db.execute(
            f"UPDATE delivery SET {assignments} WHERE id = ? AND state = ?",
            (*fields.values(), delivery_id, from_state),
        ).rowcount
    return _get(store, delivery_id) if changed else None


def delivery(store, *, destination=None, publication=None):
    """Delivery records, oldest first; optionally filtered."""
    query = f"SELECT {COLUMNS} FROM delivery"
    filters, params = [], []
    if publication is not None:
        filters.append("publication = ?")
        params.append(publication)
    if filters:
        query += " WHERE " + " AND ".join(filters)
    query += " ORDER BY id"
    rows = [_decode(row) for row in store.db.execute(query, params)]
    if destination is not None:
        wanted = os.path.normpath(os.fspath(destination))
        rows = [row for row in rows if os.path.normpath(row["destination"]) == wanted]
    return rows


def _reservation(db, job, destination):
    row = db.execute(
        "SELECT id, item, recording, destination, attempt, generation FROM publication "
        "WHERE job = ? AND destination = ? ORDER BY id DESC LIMIT 1",
        (job, destination),
    ).fetchone()
    if row is None:
        raise StoreError("there is no publication reservation for that job and destination")
    return row


def _latest_publication(db, destination):
    return db.execute(
        "SELECT id, job, attempt FROM publication WHERE destination = ? ORDER BY id DESC LIMIT 1",
        (destination,),
    ).fetchone()


def _source_current(db, job):
    from .exports import current

    key = job["desired_revision"]
    return not key.startswith("export-v1:") or current(db, key, job["item"], job["recording"])


def _guard(db, job, worker, attempt, destination, publication_id, at):
    """The job must hold its active claim and be the newest reservation for the destination."""
    claim = jobs._active_claim(db, job, worker, attempt, at)
    if not _source_current(db, claim):
        raise Refused("export source changed")
    latest = _latest_publication(db, destination)
    if (
        latest is None
        or latest["id"] != publication_id
        or latest["job"] != job
        or latest["attempt"] != attempt
    ):
        raise jobs.StaleClaim(job)


def _last_verified_digest(db, destination):
    row = db.execute(
        "SELECT installed_digest FROM delivery WHERE destination = ? AND state = 'verified' "
        "ORDER BY id DESC LIMIT 1",
        (destination,),
    ).fetchone()
    return row["installed_digest"] if row else None


def gone_elsewhere(db, destination, item, digest=None, read=None):
    """Our verified deliveries that may have been renamed to ``destination`` with their video, newest first.

    Each is the last text we verified at another place for the same item, and it is gone from there. The
    recording may differ: a better release brings a new name and new audio at once. A text that is still
    in place somewhere is a copy, and an old place that cannot be read proves nothing. A text that is older
    than our last one at ``destination`` for the same recording is out of date there; the text of another
    cut says nothing about it. ``digest`` limits it to a file
    that was found: an edit or the text of another item is not ours. ``read`` replaces :func:`digest_file`."""
    rows = db.execute(
        "SELECT d.id, d.destination, d.installed_digest FROM delivery d "
        "JOIN publication p ON p.id = d.publication "
        "WHERE d.state = 'verified' AND d.destination != ? AND p.item = ? "
        "AND (? IS NULL OR d.installed_digest = ?) AND d.id = (SELECT max(l.id) FROM delivery l "
        "JOIN publication q ON q.id = l.publication WHERE l.destination = d.destination "
        "AND l.state = 'verified' AND q.item = p.item) "
        "AND d.id > (SELECT coalesce(max(h.id), 0) FROM delivery h JOIN publication r ON r.id = h.publication "
        "WHERE h.destination = ? AND h.state = 'verified' AND r.item = p.item "
        "AND r.recording = p.recording) ORDER BY d.id DESC",
        (destination, item, digest, digest, destination),
    ).fetchall()
    in_place = set()
    for row in rows:
        try:
            there = (read or digest_file)(row["destination"]) == row["installed_digest"]
        except OSError:
            there = True
        if there:
            in_place.add(row["installed_digest"])
    return [row["id"] for row in rows if row["installed_digest"] not in in_place]


def publish(store, *, job, worker, attempt, destination, data=None, now=None, restore_from=None,
            source=None, source_seen=None):
    """Publish bytes or a file as the verified output for a reserved generation.

    Give either ``data`` bytes (a sidecar) or ``source``, a regular file copied
    as a stream (a video with a subtitle embedded); the intended digest, staging,
    swap and verification are the same. The job's active claim (worker, attempt,
    lease, lane generation) and the newest reservation for the destination are
    required at the start and again right before the swap. The destination may
    be absent or hold our own last verified bytes, also when they were renamed
    together with their video; anything else is refused untouched.

    ``source_seen`` is ``(source, path, state)`` of the video a file was made
    from. That video must still be there, unchanged, when the file is installed.
    Videos are read before the database is locked, never while it is.
    """
    at = time.time() if now is None else float(now)
    if not math.isfinite(at):
        raise ValueError("now must be a finite time")
    if backup.inactive(store):
        raise StoreError("this restored copy is not active; activate it first")
    if not isinstance(destination, (str, os.PathLike)):
        raise StoreError("destination must be a path")
    destination = os.fspath(destination)
    if not isinstance(destination, str) or not destination.strip():
        raise StoreError("destination must be a path")
    try:
        destination.encode("utf-8")
    except UnicodeEncodeError as error:
        raise StoreError("destination must be valid text") from error
    lowered = destination.lower()
    is_subtitle = lowered.endswith(SUBTITLE_SUFFIXES)
    is_embed = lowered.endswith(EMBED_SUFFIXES)
    if not (is_subtitle or is_embed):
        raise Refused("the destination is not a supported subtitle or video file")
    if (data is None) == (source is None):
        raise StoreError("provide either sidecar data or a source file")
    if is_embed and source is None:
        raise Refused("an .mkv destination needs a file source, not sidecar data")
    if is_subtitle and source is not None:
        raise Refused("a subtitle destination needs sidecar data, not a file source")
    if not os.path.isabs(destination):
        raise Refused("the destination must be an absolute path")
    destination = os.path.normpath(destination)
    if data is not None:
        if not isinstance(data, (bytes, bytearray)):
            raise StoreError("sidecar data must be bytes")
        data = bytes(data)
        intended = digest_bytes(data)
        source_blocks = None
    else:
        if not isinstance(source, (str, os.PathLike)):
            raise StoreError("the source file must be a path")
        source = os.fspath(source)
        if not isinstance(source, str) or not source.strip():
            raise StoreError("the source file must be a path")
        try:
            source.encode("utf-8")
        except UnicodeEncodeError as error:
            raise StoreError("the source path must be valid text") from error
        if not os.path.isabs(source):
            raise Refused("the source file must be an absolute path")
        source = os.path.normpath(source)
        if os.path.islink(source) or not os.path.isfile(source):
            raise Refused("the source is not a readable regular file")
        intended = digest_file(source)
        if intended is None:
            raise Refused("the source is not a readable regular file")
        source_blocks = _blocks(source)
        if restore_from is not None:
            raise Refused("a video is built again, not restored")
    db = store.db
    folder = _folder(destination)
    ref, seen_at, seen_state = source_seen or (None, None, None)
    known = {}

    if not os.path.isdir(folder):
        raise StoreError("the destination folder is not available")
    if os.path.islink(destination):
        raise Refused("the destination is a symbolic link")
    if os.path.isdir(destination):
        raise Refused("the destination is a directory")

    ahead = _reservation(db, job, destination)
    before = db.execute(f"SELECT {COLUMNS} FROM delivery WHERE publication = ?", (ahead["id"],)).fetchone()
    present = _digest_ahead(destination, known)
    proven = None
    if before is not None and before["marker"]:
        _digest_ahead(before["marker"], known)
        proven = _beginning(before, before["marker"], source)
    if present is not None:
        gone_elsewhere(db, destination, ahead["item"], present, lambda path: _digest_ahead(path, known))

    unproven = None
    with _writing(db):
        reserve = _reservation(db, job, destination)
        publication_id = reserve["id"]
        _guard(db, job, worker, attempt, destination, publication_id, at)
        row = db.execute(
            f"SELECT {COLUMNS} FROM delivery WHERE publication = ?", (publication_id,)
        ).fetchone()
        if row is None:
            present = _digest_now(destination, known)
            if restore_from is not None:
                from .exports import compatible, moved

                last = db.execute(
                    "SELECT max(id) FROM delivery WHERE destination = ? AND state = 'verified'",
                    (destination,)
                ).fetchone()[0]
                source = db.execute(
                    "SELECT d.installed_digest, j.desired_revision FROM delivery d "
                    "JOIN publication p ON p.id = d.publication JOIN job j ON j.id = p.job "
                    "WHERE d.id = ? AND d.state = 'verified'", (restore_from,)
                ).fetchone()
                if (present is not None or source is None or source["installed_digest"] != intended
                        or (last != restore_from
                            and restore_from not in moved(store, destination, reserve["item"], intended))
                        or not compatible(store, source["desired_revision"],
                                          jobs.get(store, job)["desired_revision"])):
                    raise Refused("the export changed before restoration")
            if present is not None:
                last = _last_verified_digest(db, destination)
                if last != present and not gone_elsewhere(
                    db, destination, reserve["item"], present, lambda path: _digest_now(path, known)
                ):
                    raise Refused("the destination is not ours to replace")
            marker = os.path.join(folder, f".captionarr-{secrets.token_hex(6)}.tmp")
            if data is not None and jobs.get(store, job)["desired_revision"].startswith("export-v1:"):
                db.execute(
                    "INSERT INTO export_copy (digest, data) VALUES (?, ?) "
                    "ON CONFLICT(digest) DO UPDATE SET data = excluded.data "
                    "WHERE export_copy.data != excluded.data",
                    (intended, data),
                )
            delivery_id = db.execute(
                "INSERT INTO delivery (publication, destination, state, prior_digest, "
                "intended_digest, marker, source_ref, source_path, source_blocks, created, updated) "
                "VALUES (?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?)",
                (publication_id, destination, present, intended, marker, ref,
                 None if ref is None else os.fsencode(seen_at), source_blocks, at, at),
            ).lastrowid
        else:
            current = _decode(row)
            if current["state"] == "verified":
                if intended != current["intended_digest"]:
                    raise Refused("a verified delivery cannot be replaced")
                present = _digest_now(destination, known)
                if present == intended and current["installed_digest"] == intended:
                    return current
                if present is None:
                    raise StoreError("the delivered file is missing")
                if present == current["installed_digest"]:
                    raise Refused("a verified delivery cannot be replaced")
                raise Refused("the destination has changed since it was verified")
            if current["state"] in ("abandoned", "failed", "unresolved"):
                raise Refused(f"this delivery is {current['state']}")
            if current["intended_digest"] != intended:
                raise Refused("another payload is pending for this publication")
            delivery_id = current["id"]
            if current["state"] == "pending" and not _remove_if_ours(current["marker"], intended, known):
                if data is not None:
                    _remove_unfinished(current["marker"], data)
                elif os.path.lexists(current["marker"]) and not _remove_beginning(current["marker"], proven):
                    unproven = delivery_id
                    db.execute(
                        "UPDATE delivery SET state = 'unresolved', updated = ? WHERE id = ?",
                        (at, delivery_id),
                    )

    if unproven is not None:
        raise Refused("the staged copy is not the beginning of the recorded bytes")
    if source is not None:
        _clear_leftovers(store, destination, intended, source, at)
    current = _get(store, delivery_id)
    marker = current["marker"]
    try:
        if current["state"] == "pending":
            try:
                if data is not None:
                    _write_temp(marker, data)
                else:
                    _write_temp_from(marker, source)
            except OSError:
                _advance(store, delivery_id, at, "pending", state="failed", marker=None)
                raise
            mode = None
            if current["prior_digest"] is not None:
                try:
                    mode = os.stat(destination).st_mode & 0o7777
                except OSError:
                    mode = None
            if mode is not None:
                try:
                    os.chmod(marker, mode)
                except OSError:
                    pass
            moved = _advance(store, delivery_id, at, "pending", state="staged")
            if moved is None:
                _remove_if_ours(marker, intended)
                raise Refused("the delivery changed underneath")
            current = moved
        if current["state"] == "staged":
            staged = _digest_ahead(marker, known) if marker else None
            if staged != intended:
                _advance(store, delivery_id, at, "staged", state="unresolved")
                raise StoreError("the staged copy does not match the intended bytes")
            present = _digest_ahead(destination, known)
            if present != current["prior_digest"] and present != intended:
                _advance(store, delivery_id, at, "staged", state="abandoned", marker=None)
                _remove_if_ours(marker, intended)
                raise Refused("the destination changed since the intent was made")
            outcome = None
            with _writing(db):
                _guard(db, job, worker, attempt, destination, publication_id, at)
                marker_now = _digest_now(marker, known) if marker else None
                again = _digest_now(destination, known)
                if marker_now != intended:
                    outcome = "marker"
                elif again != current["prior_digest"] and again != intended:
                    outcome = "destination"
                elif not _source_still(db, current, seen_state):
                    outcome = "source"
                elif again != intended:
                    try:
                        _replace(marker, destination)
                        _sync_dir(folder)
                        outcome = "swapped"
                    except OSError:
                        try:
                            after = _digest_now(destination, known)
                        except OSError:
                            outcome = "unknown"
                        else:
                            if after == intended:
                                outcome = "swapped"
                            elif after == current["prior_digest"]:
                                outcome = "failed"
                            else:
                                outcome = "unknown"
                else:
                    _remove_if_ours(marker, intended, known)
                    outcome = "swapped"
            if outcome == "marker":
                _advance(store, delivery_id, at, "staged", state="unresolved")
                raise StoreError("the staged copy does not match the intended bytes")
            if outcome == "destination":
                _advance(store, delivery_id, at, "staged", state="unresolved")
                raise Refused("the destination changed since the intent was made")
            if outcome == "source":
                _remove_if_ours(marker, intended)
                _advance(store, delivery_id, at, "staged", state="abandoned", marker=None)
                raise Refused("the source video changed or is no longer the observed one")
            if outcome == "failed":
                _remove_if_ours(marker, intended)
                _advance(store, delivery_id, at, "staged", state="failed", marker=None)
                raise OSError("the swap failed and the prior bytes remain")
            if outcome == "unknown":
                raise OSError("the destination could not be read after the swap")
            moved = _advance(store, delivery_id, at, "staged", state="swapped", marker=None)
            if moved is None:
                raise Refused("the delivery changed underneath")
            current = moved
        if current["state"] == "swapped":
            installed = digest_file(destination)
            if installed != intended:
                _advance(store, delivery_id, at, "swapped", state="unresolved")
                raise StoreError("installed bytes do not match the intended digest")
            _sync_dir(folder)
            moved = _advance(store, delivery_id, at, "swapped", state="verified",
                             installed_digest=installed)
            if moved is None:
                again = _get(store, delivery_id)
                if again["state"] == "verified" and again["installed_digest"] == installed:
                    return again
                raise Refused("the delivery changed underneath")
            return moved
        return current
    except KeyboardInterrupt:
        raise

def _authorized_to_install(db, row, at, seen):
    """Recovery may install staged bytes only for the still-active claim of the newest reservation."""
    latest = _latest_publication(db, row["destination"])
    if latest is None or latest["id"] != row["publication"]:
        return False
    publication = db.execute(
        "SELECT job, attempt FROM publication WHERE id = ?", (row["publication"],)
    ).fetchone()
    if publication is None:
        return False
    job = db.execute(
        "SELECT state, worker, attempt, lease_until, fence, item, recording, action, desired_revision "
        "FROM job WHERE id = ?",
        (publication["job"],),
    ).fetchone()
    if (
        job is None
        or not _source_current(db, job)
        or not _source_still(db, row, seen)
        or job["state"] != "claimed"
        or job["worker"] is None
        or job["attempt"] != publication["attempt"]
        or job["lease_until"] is None
        or at > job["lease_until"]
    ):
        return False
    lane = db.execute(
        "SELECT fence, active_job FROM job_lane WHERE item = ? AND recording = ? AND action = ?",
        (job["item"], job["recording"], job["action"]),
    ).fetchone()
    return (
        lane is not None
        and lane["fence"] == job["fence"]
        and lane["active_job"] == publication["job"]
    )


def recover(store, *, now=None):
    """Resolve deliveries interrupted between staging, swap and verification.

    A missing or unreadable destination folder leaves the row untouched and is
    reported as waiting; other unreadable destinations do not stop later rows.
    New bytes already installed are recorded as verified; staged bytes are
    installed only while the delivery is the newest reservation of the still
    active claim (same worker, attempt, lease and lane); old bytes alone abandon
    the pending intent; anything else is left untouched and marked unresolved.
    A staged copy that was only half written is removed when the saved text, or the
    recorded digests of a video, prove that every byte of it is ours.
    Authorization and the swap happen in one write transaction. Videos are read
    before and after it.
    """
    at = time.time() if now is None else float(now)
    if not math.isfinite(at):
        raise ValueError("now must be a finite time")
    if backup.inactive(store):
        raise StoreError("this restored copy is not active; activate it first")
    db = store.db
    rows = db.execute(
        f"SELECT {COLUMNS} FROM delivery WHERE state IN ('pending', 'staged', 'swapped') "
        "ORDER BY id"
    ).fetchall()
    actions = []
    for row in rows:
        current, known = _decode(row), {}
        delivery_id = current["id"]
        destination = current["destination"]
        marker = current["marker"]
        intended = current["intended_digest"]
        try:
            if not os.path.isdir(_folder(destination)):
                actions.append({"delivery": delivery_id, "action": "waiting"})
                continue
            if os.path.islink(destination):
                _update(store, delivery_id, at, state="unresolved")
                actions.append({"delivery": delivery_id, "action": "unresolved"})
                continue
            present = _digest_ahead(destination, known)
            marker_present = bool(marker) and (os.path.exists(marker) or os.path.islink(marker))
            marker_ours = marker_present and _digest_ahead(marker, known) == intended
            if marker_present and not marker_ours:
                if _remove_beginning(marker, _beginning(current, marker)):
                    marker_present = False
                else:
                    saved = _saved_copy(db, intended)
                    if saved is not None and _remove_unfinished(marker, saved):
                        marker_present = False
        except OSError:
            actions.append({"delivery": delivery_id, "action": "waiting"})
            continue
        if present == intended:
            try:
                _remove_if_ours(marker, intended)
            except OSError:
                pass
            _update(store, delivery_id, at, state="verified", installed_digest=intended, marker=None)
            actions.append({"delivery": delivery_id, "action": "verified"})
        elif present != current["prior_digest"]:
            _update(store, delivery_id, at, state="unresolved")
            actions.append({"delivery": delivery_id, "action": "unresolved"})
        elif marker_present and not marker_ours:
            _update(store, delivery_id, at, state="unresolved")
            actions.append({"delivery": delivery_id, "action": "unresolved"})
        else:
            seen = _source_ahead(store, current)
            try:
                outcome = None
                with _writing(db):
                    fresh = db.execute(
                        f"SELECT {COLUMNS} FROM delivery WHERE id = ?", (delivery_id,)
                    ).fetchone()
                    if fresh is None or _decode(fresh)["state"] not in (
                        "pending", "staged", "swapped"
                    ):
                        outcome = "changed"
                    else:
                        marker_now = _digest_now(marker, known) if marker else None
                        marker_now_present = bool(marker) and (
                            os.path.exists(marker) or os.path.islink(marker)
                        )
                        now_present = _digest_now(destination, known)
                        if marker_now_present and marker_now != intended:
                            db.execute(
                                "UPDATE delivery SET state = 'unresolved', updated = ? WHERE id = ?",
                                (at, delivery_id),
                            )
                            outcome = "unresolved"
                        elif not _authorized_to_install(db, current, at, seen):
                            _remove_if_ours(marker, intended, known)
                            db.execute(
                                "UPDATE delivery SET state = 'abandoned', marker = NULL, updated = ? "
                                "WHERE id = ?",
                                (at, delivery_id),
                            )
                            outcome = "abandoned"
                        elif now_present == intended:
                            _remove_if_ours(marker, intended, known)
                            db.execute(
                                "UPDATE delivery SET state = 'verified', installed_digest = ?, "
                                "marker = NULL, updated = ? WHERE id = ?",
                                (intended, at, delivery_id),
                            )
                            outcome = "verified"
                        elif now_present != current["prior_digest"]:
                            db.execute(
                                "UPDATE delivery SET state = 'unresolved', updated = ? WHERE id = ?",
                                (at, delivery_id),
                            )
                            outcome = "unresolved"
                        elif not marker_now_present:
                            db.execute(
                                "UPDATE delivery SET state = 'abandoned', marker = NULL, updated = ? "
                                "WHERE id = ?",
                                (at, delivery_id),
                            )
                            outcome = "abandoned"
                        else:
                            try:
                                _replace(marker, destination)
                                _sync_dir(_folder(destination))
                            except OSError:
                                try:
                                    after = _digest_now(destination, known)
                                except OSError:
                                    after = None
                                    outcome = "waiting"
                                if outcome is None:
                                    if after == intended:
                                        db.execute(
                                            "UPDATE delivery SET state = 'verified', "
                                            "installed_digest = ?, marker = NULL, updated = ? "
                                            "WHERE id = ?",
                                            (intended, at, delivery_id),
                                        )
                                        outcome = "verified"
                                    elif after == current["prior_digest"]:
                                        _remove_if_ours(marker, intended, known)
                                        db.execute(
                                            "UPDATE delivery SET state = 'failed', marker = NULL, "
                                            "updated = ? WHERE id = ?",
                                            (at, delivery_id),
                                        )
                                        outcome = "failed"
                                    else:
                                        db.execute(
                                            "UPDATE delivery SET state = 'unresolved', "
                                            "updated = ? WHERE id = ?",
                                            (at, delivery_id),
                                        )
                                        outcome = "unresolved"
                            else:
                                db.execute(
                                    "UPDATE delivery SET state = 'swapped', marker = NULL, updated = ? "
                                    "WHERE id = ?",
                                    (at, delivery_id),
                                )
                                outcome = "swapped"
                if outcome == "swapped":
                    try:
                        installed = digest_file(destination)
                    except OSError:
                        installed = None
                    result = {"state": "unresolved"}
                    if installed == intended:
                        result = {"state": "verified", "installed_digest": installed}
                    moved = _advance(store, delivery_id, at, "swapped", **result)
                    outcome = "changed" if moved is None else "completed" if installed == intended else "unresolved"
                actions.append({"delivery": delivery_id, "action": outcome})
            except OSError:
                actions.append({"delivery": delivery_id, "action": "waiting"})
    return actions
