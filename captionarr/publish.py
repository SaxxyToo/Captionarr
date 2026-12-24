"""Publish one verified sidecar with crash recovery (C14).

The destination is never written in place. Bytes are staged in a temporary file
in the destination's own folder, the intent is persisted first with the prior
and intended digests and a recovery marker, the destination's digest is checked
again, the staged file replaces the destination with one ``os.replace``, and the
installed bytes are read back and verified. A ``delivery`` row lets a restart
say plainly which of old, new or unknown bytes the destination holds. Synthetic
files only; no media is embedded.

The calls to ``_write_temp`` and ``_replace`` are module-level so tests can stop
between steps and simulate a crash, a full destination or another writer.
"""

from __future__ import annotations

import hashlib
import os
import time

from .store import StoreError, _writing

COLUMNS = (
    "id, publication, destination, state, prior_digest, intended_digest, "
    "installed_digest, marker, created, updated"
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


def _write_temp(path, data):
    with open(path, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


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


def delivery(store, *, destination=None, publication=None):
    """Delivery records, oldest first; optionally filtered."""
    query = f"SELECT {COLUMNS} FROM delivery"
    filters, params = [], []
    for column, value in (("destination", destination), ("publication", publication)):
        if value is not None:
            filters.append(f"{column} = ?")
            params.append(value)
    if filters:
        query += " WHERE " + " AND ".join(filters)
    query += " ORDER BY id"
    return [_decode(row) for row in store.db.execute(query, params)]


def _reservation(db, job, destination):
    row = db.execute(
        "SELECT id, item, recording, destination, generation FROM publication "
        "WHERE job = ? AND destination = ? ORDER BY id DESC LIMIT 1",
        (job, destination),
    ).fetchone()
    if row is None:
        raise StoreError("there is no publication reservation for that job and destination")
    return row


def publish(store, *, job, destination, data, now=None):
    """Publish bytes as the verified sidecar for a reserved generation.

    Staging happens beside the destination; the destination is replaced only
    after its digest still matches the record; the installed bytes are read back
    before the delivery is marked verified. A newer generation already holding
    the destination, a verified delivery with other bytes, or a destination
    changed after the intent all raise ``Refused`` and leave the files alone.
    """
    at = time.time() if now is None else float(now)
    destination = os.fspath(destination)
    if not destination.strip():
        raise StoreError("destination must be a path")
    if not isinstance(data, (bytes, bytearray)):
        raise StoreError("sidecar data must be bytes")
    data = bytes(data)
    intended = digest_bytes(data)
    db = store.db

    with _writing(db):
        reserve = _reservation(db, job, destination)
        publication_id = reserve["id"]
        generation = reserve["generation"]
        newer = db.execute(
            "SELECT 1 FROM delivery d JOIN publication p ON p.id = d.publication "
            "WHERE p.destination = ? AND p.generation > ? AND d.state IN "
            "('pending', 'staged', 'swapped', 'verified') LIMIT 1",
            (destination, generation),
        ).fetchone()
        if newer is not None:
            raise Refused("a newer generation exists for that destination")
        row = db.execute(
            f"SELECT {COLUMNS} FROM delivery WHERE publication = ?", (publication_id,)
        ).fetchone()
        if row is None:
            folder = os.path.dirname(os.path.abspath(destination)) or "."
            marker = os.path.join(
                folder, f".{os.path.basename(destination)}.{publication_id}.captionarr.tmp"
            )
            delivery_id = db.execute(
                "INSERT INTO delivery (publication, destination, state, prior_digest, "
                "intended_digest, marker, created, updated) VALUES (?, ?, 'pending', ?, ?, ?, ?, ?)",
                (publication_id, destination, digest_file(destination), intended, marker, at, at),
            ).lastrowid
        else:
            current = _decode(row)
            if current["state"] == "verified":
                if current["intended_digest"] == intended:
                    return current
                raise Refused("a verified delivery cannot be replaced")
            if current["state"] in ("abandoned", "failed", "unresolved"):
                raise Refused(f"this delivery is {current['state']}")
            if current["intended_digest"] != intended:
                raise Refused("another payload is pending for this publication")
            delivery_id = current["id"]

    current = _get(store, delivery_id)
    marker = current["marker"]
    folder = os.path.dirname(os.path.abspath(destination)) or "."
    try:
        if current["state"] == "pending":
            _write_temp(marker, data)
            current = _update(store, delivery_id, at, state="staged")
        if current["state"] == "staged":
            present = digest_file(destination)
            if present != current["prior_digest"]:
                if present == intended:
                    current = _update(store, delivery_id, at, state="swapped", marker=None)
                else:
                    _remove(marker)
                    _update(store, delivery_id, at, state="abandoned", marker=None)
                    raise Refused("the destination changed since the intent was made")
            else:
                _replace(marker, destination)
                _sync_dir(folder)
                current = _update(store, delivery_id, at, state="swapped", marker=None)
        if current["state"] == "swapped":
            installed = digest_file(destination)
            if installed != intended:
                _update(store, delivery_id, at, state="unresolved")
                raise StoreError("installed bytes do not match the intended digest")
            _sync_dir(folder)
            return _update(store, delivery_id, at, state="verified", installed_digest=installed)
        return current
    except OSError:
        if current["state"] in ("pending", "staged"):
            _remove(marker)
            _update(store, delivery_id, at, state="failed", marker=None)
        raise


def recover(store, *, now=None):
    """Resolve deliveries interrupted between staging, swap and verification.

    The destination decides: verified new bytes are recorded as such; old bytes
    with a complete staged copy are finished; old bytes alone abandon the
    pending intent; anything else is left untouched and marked unresolved.
    """
    at = time.time() if now is None else float(now)
    db = store.db
    rows = db.execute(
        f"SELECT {COLUMNS} FROM delivery WHERE state IN ('pending', 'staged', 'swapped') "
        "ORDER BY id"
    ).fetchall()
    actions = []
    for row in rows:
        current = _decode(row)
        delivery_id = current["id"]
        destination = current["destination"]
        marker = current["marker"]
        intended = current["intended_digest"]
        present = digest_file(destination)
        if present == intended:
            _remove(marker)
            _update(store, delivery_id, at, state="verified", installed_digest=intended, marker=None)
            actions.append({"delivery": delivery_id, "action": "verified"})
        elif present == current["prior_digest"]:
            if marker and digest_file(marker) == intended:
                folder = os.path.dirname(os.path.abspath(destination)) or "."
                try:
                    _replace(marker, destination)
                    _sync_dir(folder)
                except OSError:
                    _remove(marker)
                    _update(store, delivery_id, at, state="failed", marker=None)
                    actions.append({"delivery": delivery_id, "action": "failed"})
                    continue
                installed = digest_file(destination)
                if installed == intended:
                    _update(store, delivery_id, at, state="verified", installed_digest=installed,
                            marker=None)
                    actions.append({"delivery": delivery_id, "action": "completed"})
                else:
                    _update(store, delivery_id, at, state="unresolved")
                    actions.append({"delivery": delivery_id, "action": "unresolved"})
            else:
                _remove(marker)
                _update(store, delivery_id, at, state="abandoned", marker=None)
                actions.append({"delivery": delivery_id, "action": "abandoned"})
        else:
            _update(store, delivery_id, at, state="unresolved")
            actions.append({"delivery": delivery_id, "action": "unresolved"})
    return actions
