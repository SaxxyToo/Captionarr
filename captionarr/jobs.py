"""Durable job records, bounded claims and generation fencing (C12).

Jobs live in the same SQLite database as the C10 identities (migration step 3,
``JOBS``, after C13's ``WORDS`` step). A job names one item, one recording and one action; its desired
revision, claim attempt and generation decide which worker may finish it and
which generation may request publication. Everything is synthetic and made-up
state; nothing here touches media, paths or the network. Times are seconds on
the caller's clock and default to the wall clock.
"""

from __future__ import annotations

import json
import math
import os
import time

from .store import StoreError, _writing

ACTIVE = ("queued", "claimed", "paused")
COLUMNS = (
    "id, request_key, item, recording, action, desired_revision, fence, state, attempt, "
    "worker, claimed, lease_until, created, updated, evidence"
)


class Refused(StoreError):
    """A request the state machine will not perform."""


class UnknownJob(Refused):
    """No job has that id."""


class StaleClaim(Refused):
    """The caller does not hold the active claim for this job or generation."""


def request_key(item, recording, action, desired_revision):
    """The stable key of one logical request: a repeated event maps to the same key."""
    return json.dumps([item, recording, action, desired_revision], separators=(",", ":"))


def _now(now):
    value = time.time() if now is None else float(now)
    if not math.isfinite(value):
        raise ValueError("now must be a finite time")
    return value


def _name(value, what):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{what} must be non-empty text")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as error:
        raise ValueError(f"{what} must be valid text") from error
    return value


def _ident(value, what):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{what} must be an item or recording id")
    return value


def _lease(lease):
    if isinstance(lease, bool) or not isinstance(lease, (int, float)) or not math.isfinite(lease) or lease <= 0:
        raise ValueError("lease must be a finite positive number of seconds")


def _decode(row):
    job = {name: row[name] for name in COLUMNS.split(", ")}
    if job["evidence"] is not None:
        job["evidence"] = json.loads(job["evidence"])
    return job


def get(store, job_id):
    row = store.db.execute(f"SELECT {COLUMNS} FROM job WHERE id = ?", (job_id,)).fetchone()
    if row is None:
        raise UnknownJob(job_id)
    return _decode(row)


def history(store, job_id):
    """Every recorded event for a job, oldest first."""
    get(store, job_id)
    rows = store.db.execute(
        "SELECT at, kind, worker, fence, detail FROM job_event WHERE job = ? ORDER BY id",
        (job_id,),
    )
    return [
        {
            "at": row["at"],
            "kind": row["kind"],
            "worker": row["worker"],
            "fence": row["fence"],
            "detail": None if row["detail"] is None else json.loads(row["detail"]),
        }
        for row in rows
    ]


def _event(db, job_id, at, kind, worker=None, fence=None, detail=None):
    db.execute(
        "INSERT INTO job_event (job, at, kind, worker, fence, detail) VALUES (?, ?, ?, ?, ?, ?)",
        (job_id, at, kind, worker, fence,
         None if detail is None else json.dumps(detail, allow_nan=False)),
    )


def _lane(db, item, recording, action):
    return db.execute(
        "SELECT fence, active_job, desired_revision FROM job_lane "
        "WHERE item = ? AND recording = ? AND action = ?",
        (item, recording, action),
    ).fetchone()


def enqueue(store, *, item, recording, action, desired_revision, now=None):
    """Record one logical request, or return the existing one.

    A repeated event with the same item, recording, action and desired revision
    returns the existing job only while it is queued, claimed or paused. Any
    other state — done, cancelled, superseded or failed — starts a new logical
    request in the next generation of the lane and supersedes whatever was still
    active: the caller has looked at the destination again, so a finished job
    does not overrule it.
    """
    at = _now(now)
    _ident(item, "item")
    _ident(recording, "recording")
    _name(action, "action")
    _name(desired_revision, "desired_revision")
    db = store.db
    with _writing(db):
        owner = db.execute("SELECT item FROM recording WHERE id = ?", (recording,)).fetchone()
        if owner is None or owner["item"] != item:
            raise Refused("that recording does not belong to that item")
        key = request_key(item, recording, action, desired_revision)
        row = db.execute(
            f"SELECT {COLUMNS} FROM job WHERE request_key = ? ORDER BY id DESC LIMIT 1", (key,)
        ).fetchone()
        if row is not None:
            existing = _decode(row)
            if existing["state"] in ("queued", "claimed", "paused"):
                return existing

        lane = _lane(db, item, recording, action)
        fence = (lane["fence"] if lane else 0) + 1
        stale = [
            row["id"]
            for row in db.execute(
                "SELECT id FROM job WHERE item = ? AND recording = ? AND action = ? "
                "AND state IN ('queued', 'claimed', 'paused')",
                (item, recording, action),
            )
        ]
        for job_id in stale:
            db.execute(
                "UPDATE job SET state = 'superseded', worker = NULL, lease_until = NULL, "
                "updated = ? WHERE id = ?",
                (at, job_id),
            )
            _event(db, job_id, at, "superseded", fence=fence)
        db.execute(
            "INSERT INTO job_lane (item, recording, action, fence, active_job, desired_revision) "
            "VALUES (?, ?, ?, ?, NULL, ?) "
            "ON CONFLICT (item, recording, action) DO UPDATE SET "
            "fence = excluded.fence, desired_revision = excluded.desired_revision",
            (item, recording, action, fence, desired_revision),
        )
        job_id = db.execute(
            "INSERT INTO job (request_key, item, recording, action, desired_revision, fence, "
            "state, attempt, created, updated) VALUES (?, ?, ?, ?, ?, ?, 'queued', 0, ?, ?)",
            (key, item, recording, action, desired_revision, fence, at, at),
        ).lastrowid
        db.execute(
            "UPDATE job_lane SET active_job = ? WHERE item = ? AND recording = ? AND action = ?",
            (job_id, item, recording, action),
        )
        _event(db, job_id, at, "enqueued", fence=fence)
        return get(store, job_id)


def claim(store, *, worker, now=None, lease):
    """Claim the oldest ready job for a bounded lease, or return None.

    Only a queued job at the lane's active generation can be claimed. The
    returned ``attempt`` is the claim token to pass to renew, complete and
    request_publication.
    """
    _lease(lease)
    _name(worker, "worker")
    at = _now(now)
    db = store.db
    with _writing(db):
        row = db.execute(
            "SELECT j.id FROM job j JOIN job_lane l ON l.item = j.item "
            "AND l.recording = j.recording AND l.action = j.action "
            "WHERE j.state = 'queued' AND l.active_job = j.id AND l.fence = j.fence "
            "ORDER BY j.created, j.id LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        job_id = row["id"]
        db.execute(
            "UPDATE job SET state = 'claimed', worker = ?, claimed = ?, lease_until = ?, "
            "attempt = attempt + 1, updated = ? WHERE id = ? AND state = 'queued'",
            (worker, at, at + lease, at, job_id),
        )
        job = get(store, job_id)
        _event(db, job_id, at, "claimed", worker=worker, fence=job["fence"],
               detail={"attempt": job["attempt"], "lease_until": job["lease_until"]})
        return job


def _active_claim(db, job_id, worker, attempt, at):
    row = db.execute(f"SELECT {COLUMNS} FROM job WHERE id = ?", (job_id,)).fetchone()
    if row is None:
        raise UnknownJob(job_id)
    job = _decode(row)
    lane = _lane(db, job["item"], job["recording"], job["action"])
    if (
        job["state"] != "claimed"
        or job["worker"] != worker
        or job["attempt"] != attempt
        or job["lease_until"] is None
        or at > job["lease_until"]
        or lane is None
        or lane["fence"] != job["fence"]
        or lane["active_job"] != job["id"]
    ):
        raise StaleClaim(job_id)
    return job


def renew(store, *, job_id, worker, attempt, now=None, lease):
    """Extend the lease of a claim that is still active. A stale claim raises."""
    _lease(lease)
    _name(worker, "worker")
    at = _now(now)
    db = store.db
    with _writing(db):
        job = _active_claim(db, job_id, worker, attempt, at)
        db.execute(
            "UPDATE job SET lease_until = ?, updated = ? WHERE id = ?",
            (at + lease, at, job_id),
        )
        _event(db, job_id, at, "renewed", worker=worker, fence=job["fence"],
               detail={"attempt": attempt, "lease_until": at + lease})
        return get(store, job_id)


def complete(store, *, job_id, worker, attempt, now=None, evidence=None):
    """Finish the active claim. A cancelled, superseded or expired claim is refused.

    If a late worker brings evidence for a claim that is no longer active, the
    evidence is kept in the job's history (``late_evidence``) in the same
    transaction and with the job's own fence; nothing else changes and the call
    still raises ``StaleClaim``.
    """
    at = _now(now)
    _name(worker, "worker")
    if evidence is not None:
        try:
            serialized = json.dumps(evidence, allow_nan=False)
        except (TypeError, ValueError) as error:
            raise ValueError("evidence must be finite JSON data") from error
    else:
        serialized = None
    db = store.db
    stale = None
    with _writing(db):
        row = db.execute("SELECT fence FROM job WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            raise UnknownJob(job_id)
        try:
            job = _active_claim(db, job_id, worker, attempt, at)
        except StaleClaim as exc:
            stale = exc
            if serialized is not None:
                _event(db, job_id, at, "late_evidence", worker=worker, fence=row["fence"],
                       detail={"attempt": attempt, "evidence": evidence})
        else:
            db.execute(
                "UPDATE job SET state = 'done', lease_until = NULL, updated = ?, evidence = ? "
                "WHERE id = ?",
                (at, serialized, job_id),
            )
            _event(db, job_id, at, "completed", worker=worker, fence=job["fence"],
                   detail={"attempt": attempt})
            return get(store, job_id)
    raise stale


def fail(store, *, job_id, worker, attempt, now=None, reason=None):
    """Mark an active claim as failed. The lane may then be asked for again."""
    at = _now(now)
    _name(worker, "worker")
    db = store.db
    with _writing(db):
        job = _active_claim(db, job_id, worker, attempt, at)
        db.execute(
            "UPDATE job SET state = 'failed', lease_until = NULL, updated = ?, evidence = ? "
            "WHERE id = ?",
            (at, None if reason is None else json.dumps({"reason": reason}, allow_nan=False), job_id),
        )
        _event(db, job_id, at, "failed", worker=worker, fence=job["fence"],
               detail={"attempt": attempt, "reason": reason})
        return get(store, job_id)


def request_publication(store, *, job_id, worker, attempt, destination, now=None):
    """Reserve the next publication generation for an active claim.

    Generations are monotonic per destination — one publication authority per
    output, across recordings. A job may ask only once per destination and gets
    the same generation back on a repeat. A job with a higher id that already
    reserved the destination wins: the older job is refused, because a late
    worker cannot replace a newer result. Only a claim that is still active may
    request one; a late worker, a cancelled or superseded generation and an
    expired lease are refused.

    A row here records that a generation was *reserved* for a job; it does not
    say the bytes were written. The publisher (C14) owns the reserved-versus-
    written state and its recovery; an interrupted retry keeps its old row.
    """
    at = _now(now)
    _name(worker, "worker")
    _name(destination, "destination")
    destination = os.path.normpath(destination)
    db = store.db
    with _writing(db):
        job = _active_claim(db, job_id, worker, attempt, at)
        latest = db.execute(
            "SELECT job FROM publication WHERE destination = ? ORDER BY job DESC LIMIT 1",
            (destination,),
        ).fetchone()
        if latest is not None and latest["job"] > job_id:
            raise Refused("a newer result already holds that destination")
        already = db.execute(
            "SELECT generation FROM publication WHERE job = ? AND attempt = ? AND destination = ? "
            "ORDER BY id LIMIT 1",
            (job_id, attempt, destination),
        ).fetchone()
        if already is not None:
            return already["generation"]
        generation = db.execute(
            "SELECT COALESCE(MAX(generation), 0) + 1 FROM publication WHERE destination = ?",
            (destination,),
        ).fetchone()[0]
        db.execute(
            "INSERT INTO publication (job, item, recording, destination, attempt, generation, "
            "worker, requested) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (job_id, job["item"], job["recording"], destination, attempt, generation, worker, at),
        )
        _event(db, job_id, at, "publication_requested", worker=worker, fence=job["fence"],
               detail={"attempt": attempt, "destination": destination, "generation": generation})
        return generation


def cancel(store, *, job_id, now=None):
    """Cancel the job and fence its generation; a late worker can no longer finish it."""
    at = _now(now)
    db = store.db
    with _writing(db):
        job = get(store, job_id)
        if job["state"] == "cancelled":
            return job
        if job["state"] not in ACTIVE:
            raise Refused(f"cannot cancel a {job['state']} job")
        lane = _lane(db, job["item"], job["recording"], job["action"])
        if lane is not None and lane["fence"] == job["fence"]:
            db.execute(
                "UPDATE job_lane SET fence = fence + 1, active_job = NULL, "
                "desired_revision = NULL WHERE item = ? AND recording = ? AND action = ?",
                (job["item"], job["recording"], job["action"]),
            )
        db.execute(
            "UPDATE job SET state = 'cancelled', worker = NULL, lease_until = NULL, updated = ? "
            "WHERE id = ?",
            (at, job_id),
        )
        _event(db, job_id, at, "cancelled", fence=job["fence"])
        return get(store, job_id)


def pause(store, *, job_id, now=None):
    """Stop a queued or claimed job until it is resumed. Any claim is released."""
    at = _now(now)
    db = store.db
    with _writing(db):
        job = get(store, job_id)
        if job["state"] == "paused":
            return job
        if job["state"] not in ("queued", "claimed"):
            raise Refused(f"cannot pause a {job['state']} job")
        db.execute(
            "UPDATE job SET state = 'paused', worker = NULL, lease_until = NULL, updated = ? "
            "WHERE id = ?",
            (at, job_id),
        )
        _event(db, job_id, at, "paused", fence=job["fence"])
        return get(store, job_id)


def resume(store, *, job_id, now=None):
    """Return a paused job to the queue only while its generation is still active."""
    at = _now(now)
    db = store.db
    with _writing(db):
        job = get(store, job_id)
        if job["state"] != "paused":
            raise Refused(f"cannot resume a {job['state']} job")
        lane = _lane(db, job["item"], job["recording"], job["action"])
        if lane is None or lane["fence"] != job["fence"] or lane["active_job"] != job["id"]:
            raise Refused("this generation is no longer active")
        db.execute("UPDATE job SET state = 'queued', updated = ? WHERE id = ?", (at, job_id))
        _event(db, job_id, at, "resumed", fence=job["fence"])
        return get(store, job_id)


def recover(store, *, now=None):
    """Re-queue active jobs whose claim lease ran out, as after a coordinator restart.

    Returns the ids that were returned to the queue. The old attempt stays
    recorded and remains fenced out. Pending publication records are kept.
    """
    at = _now(now)
    db = store.db
    with _writing(db):
        expired = [
            (row["id"], row["fence"])
            for row in db.execute(
                "SELECT id, fence FROM job WHERE state = 'claimed' AND lease_until < ? ORDER BY id",
                (at,),
            )
        ]
        recovered = []
        for job_id, fence in expired:
            job = get(store, job_id)
            lane = _lane(db, job["item"], job["recording"], job["action"])
            if lane is None or lane["fence"] != fence or lane["active_job"] != job_id:
                continue
            db.execute(
                "UPDATE job SET state = 'queued', worker = NULL, lease_until = NULL, updated = ? "
                "WHERE id = ?",
                (at, job_id),
            )
            _event(db, job_id, at, "lease_expired", fence=fence,
                   detail={"attempt": job["attempt"]})
            recovered.append(job_id)
        return recovered


def publications(store, *, item=None, recording=None, destination=None):
    """Publication reservations, oldest first; optionally filtered."""
    query = "SELECT job, destination, attempt, generation, worker, requested FROM publication"
    filters = []
    params = []
    if destination is not None:
        destination = os.path.normpath(destination)
    for column, value in (("item", item), ("recording", recording), ("destination", destination)):
        if value is not None:
            filters.append(f"{column} = ?")
            params.append(value)
    if filters:
        query += " WHERE " + " AND ".join(filters)
    query += " ORDER BY id"
    return [
        {
            "job": row["job"],
            "destination": row["destination"],
            "attempt": row["attempt"],
            "generation": row["generation"],
            "worker": row["worker"],
            "requested": row["requested"],
        }
        for row in store.db.execute(query, params)
    ]
