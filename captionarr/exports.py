"""Inspect an installed subtitle and restore a missing, verified export without inference."""
import dataclasses
import json
import os
import stat

from . import jobs, planner, publish
from .store import StoreError


def revision(store, video, position, stages: planner.Stages) -> str:
    """Job desired_revision for an observed video and selected audio stream."""
    row = store.db.execute(
        "SELECT id FROM sighting WHERE path = ? AND until IS NULL",
        (os.fsencode(os.path.abspath(video)),),
    ).fetchone()
    if not row or type(position) is not int or position < 0 or not isinstance(stages, planner.Stages):
        raise StoreError("unknown source or stream")
    values = dataclasses.astuple(stages)
    if not all(isinstance(v, str) and v for v in values):
        raise StoreError("incomplete export stages")
    return "export-v1:" + json.dumps([row[0], position, *values], separators=(",", ":"))


def current(db, key, item, recording):
    """Called inside the publisher transaction too, including after a restart."""
    if not isinstance(key, str) or not key.startswith("export-v1:"):
        return False
    try:
        sighting, position, *stages = json.loads(key.split(":", 1)[1])
    except (TypeError, ValueError):
        return False
    if (type(sighting) is not int or type(position) is not int or len(stages) != 4
            or not all(isinstance(v, str) and v for v in stages)):
        return False
    return db.execute(
        "SELECT 1 FROM sighting s JOIN track t ON t.source = s.source "
        "JOIN source v ON v.id = s.source JOIN cut c ON c.id = v.cut "
        "WHERE s.id = ? AND s.until IS NULL AND t.position = ? AND c.item = ? AND t.recording = ?",
        (sighting, position, item, recording),
    ).fetchone() is not None


def _hold(reason):
    return planner.Decision("hold", reason, "unknown", "none")


def _check(store, destination, key):
    db = store.db
    if db.execute(
        "SELECT 1 FROM delivery WHERE destination = ? AND state IN "
        "('pending','staged','swapped','unresolved')", (destination,)
    ).fetchone():
        return _hold("pending_or_unresolved"), None
    row = db.execute(
        "SELECT d.id, d.installed_digest, d.intended_digest, p.item, p.recording, "
        "j.desired_revision, j.action FROM delivery d JOIN publication p ON p.id = d.publication "
        "JOIN job j ON j.id = p.job WHERE d.destination = ? AND d.state = 'verified' "
        "ORDER BY d.id DESC LIMIT 1", (destination,)
    ).fetchone()
    if not row or row["installed_digest"] != row["intended_digest"]:
        return _hold("origin_unknown"), None
    if key != row["desired_revision"] or not current(db, key, row["item"], row["recording"]):
        return _hold("revision_changed"), None
    lane = db.execute(
        "SELECT desired_revision FROM job_lane WHERE item = ? AND recording = ? AND action = ?",
        (row["item"], row["recording"], row["action"]),
    ).fetchone()
    if not lane or lane[0] != key:
        return _hold("superseded"), None
    try:
        try:
            mode = os.lstat(destination).st_mode
        except FileNotFoundError:
            if not os.path.isdir(os.path.dirname(destination)):
                return _hold("unverifiable"), None
        else:
            if not stat.S_ISREG(mode):
                return _hold("not_regular"), None
            if publish.digest_file(destination) != row["installed_digest"]:
                return _hold("changed_outside"), None
            return planner.Decision("skip", "current", "current", "none"), None
    except OSError:
        return _hold("unverifiable"), None
    saved = db.execute("SELECT data FROM export_copy WHERE digest = ?",
                       (row["installed_digest"],)).fetchone()
    if not saved or publish.digest_bytes(saved[0]) != row["installed_digest"]:
        return _hold("export_unavailable"), None
    return planner.Decision("restore", "missing", "nothing", "local"), (row, saved[0])


def inspect(store, destination, key):
    """Read-only integrity check for ensure requests. Never selects paid work or scoring."""
    with store.reading():
        return _check(store, os.path.normpath(destination), key)[0]


def restore(store, *, job, worker, attempt, destination, now=None):
    """Use a fresh job in the original lane with its own publication reservation."""
    destination = os.path.normpath(destination)
    with store.reading():
        request = jobs.get(store, job)
        decision, candidate = _check(store, destination, request["desired_revision"])
        if candidate is None:
            raise publish.Refused(decision.reason)
        row, data = candidate
        if any(row[field] != request[field] for field in ("item", "recording", "action")):
            raise publish.Refused("wrong export lane")
    return publish.publish(store, job=job, worker=worker, attempt=attempt,
                           destination=destination, data=data, now=now, restore_from=row["id"])
