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
        # The first observation names a stable (path, source) pair across outages.
        "SELECT first.id FROM sighting live JOIN sighting first "
        "ON first.path = live.path AND first.source = live.source "
        "WHERE live.path = ? AND live.until IS NULL ORDER BY first.id LIMIT 1",
        (os.fsencode(os.path.abspath(video)),),
    ).fetchone()
    if not row or type(position) is not int or position < 0 or not isinstance(stages, planner.Stages):
        raise StoreError("unknown source or stream")
    values = dataclasses.astuple(stages)
    if not all(isinstance(v, str) and v for v in values):
        raise StoreError("incomplete export stages")
    return "export-v1:" + json.dumps([row[0], position, *values], separators=(",", ":"))


def _parse(key):
    """The sighting, stream position and stages that a key names, or None."""
    if not isinstance(key, str) or not key.startswith("export-v1:"):
        return None
    try:
        sighting, position, *stages = json.loads(key.split(":", 1)[1])
    except (TypeError, ValueError):
        return None
    if (type(sighting) is not int or type(position) is not int or len(stages) != 4
            or not all(isinstance(v, str) and v for v in stages)):
        return None
    return sighting, position, stages


def _stream(db, key):
    """The recorded audio stream a key names, whether or not its video is still there."""
    named = _parse(key)
    return named and db.execute(
        "SELECT t.source, t.position, t.recording FROM sighting s JOIN track t ON t.source = s.source "
        "WHERE s.id = ? AND t.position = ?", named[:2]
    ).fetchone()


def compatible(store, delivered, wanted):
    """Whether a subtitle made for one key is right for another, by the rule of ``planner.explain``.

    Every stage is equal, and ``Store.fits`` calls the two audio streams the same: the picture may be
    encoded again and tags may change, the sound and its times may not. It says nothing about which
    video is there now; that is ``current``."""
    if delivered == wanted:
        return True
    old, new = _stream(store.db, delivered), _stream(store.db, wanted)
    return bool(old and new) and _parse(delivered)[2] == _parse(wanted)[2] and store.fits(
        old["source"], old["position"], new["source"], new["position"]) == "same"


def current(db, key, item, recording):
    """Called inside the publisher transaction too, including after a restart."""
    named = _parse(key)
    if named is None:
        return False
    sighting, position, _ = named
    return db.execute(
        "SELECT 1 FROM sighting first JOIN sighting s "
        "ON first.path = s.path AND first.source = s.source "
        "JOIN track t ON t.source = s.source "
        "JOIN source v ON v.id = s.source JOIN cut c ON c.id = v.cut "
        "WHERE first.id = ? AND s.until IS NULL AND t.position = ? AND c.item = ? AND t.recording = ?",
        (sighting, position, item, recording),
    ).fetchone() is not None


def published(store, destination):
    """The last verified delivery at this path, as ``planner.explain`` wants it, or None.

    It says nothing about the file that is there now, nor about one that was renamed (see ``inspect``)."""
    row = store.db.execute(
        "SELECT j.desired_revision, d.installed_digest, p.generation FROM delivery d "
        "JOIN publication p ON p.id = d.publication JOIN job j ON j.id = p.job "
        "WHERE d.destination = ? AND d.state = 'verified' ORDER BY d.id DESC LIMIT 1",
        (os.path.normpath(destination),),
    ).fetchone()
    stream = row and _stream(store.db, row["desired_revision"])
    if not stream:
        return None
    return planner.Published(planner.Track(stream["source"], stream["position"]),
                             planner.Stages(*_parse(row["desired_revision"])[2]),
                             row["installed_digest"], row["generation"])


def _hold(reason):
    return planner.Decision("hold", reason, "unknown", "none")


def _wanted(db, item, recording, action, after=0):
    """What a lane was last asked for, if one of its jobs is newer than ``after``."""
    return db.execute(
        "SELECT desired_revision FROM job_lane l WHERE item = ? AND recording = ? AND action = ? "
        "AND EXISTS (SELECT 1 FROM job j WHERE j.item = l.item AND j.recording = l.recording "
        "AND j.action = l.action AND j.id > ?)",
        (item, recording, action, after),
    ).fetchone()


def moved(store, destination, item, digest=None):
    """Deliveries that were renamed to ``destination`` together with their video, newest first.

    The text is gone from its old place (``publish.gone_elsewhere``) and so is the video. While the video is
    still there, a file with our text under another name is somebody's copy."""
    keys = [(one, store.db.execute(
        "SELECT j.desired_revision, p.item, p.recording FROM delivery d JOIN publication p ON p.id = d.publication "
        "JOIN job j ON j.id = p.job WHERE d.id = ?", (one,)).fetchone())
        for one in publish.gone_elsewhere(store.db, destination, item, digest)]
    return [one for one, key in keys if not current(store.db, *key)]


def _delivered(store, destination, key):
    """The verified delivery that speaks for ``destination``: the last one there, or one that was renamed to it."""
    db = store.db

    def read(where, value):
        return db.execute(
            "SELECT d.id, d.destination, d.installed_digest, d.intended_digest, p.item, p.recording, p.job, "
            "j.desired_revision, j.action FROM delivery d JOIN publication p ON p.id = d.publication "
            f"JOIN job j ON j.id = p.job WHERE {where} AND d.state = 'verified' ORDER BY d.id DESC LIMIT 1",
            (value,),
        ).fetchone()

    here, stream = read("d.destination = ?", destination), _stream(db, key)
    if not stream:
        return here, here
    item = db.execute("SELECT item FROM recording WHERE id = ?", (stream["recording"],)).fetchone()[0]
    found = [read("d.id = ?", one) for one in moved(store, destination, item)] + ([here] if here else [])
    fitting = [row for row in found if compatible(store, row["desired_revision"], key)]
    return here, max(fitting or found, key=lambda row: row["id"], default=None)


def _check(store, destination, key):
    db = store.db
    here, row = _delivered(store, destination, key)
    # A later verification settles earlier conflicts without deleting their evidence.
    conflicts = db.execute(
        "SELECT d.state, d.prior_digest, d.intended_digest, j.desired_revision, j.action "
        "FROM delivery d JOIN publication p ON p.id = d.publication JOIN job j ON j.id = p.job "
        "WHERE ((d.destination = ? AND d.id > ?) OR (d.destination = ? AND d.id > ?)) AND d.state IN "
        "('pending','staged','swapped','unresolved')",
        (destination, here["id"] if here else 0,
         row["destination"] if row else destination, row["id"] if row else 0),
    ).fetchall()
    if any(
        entry["state"] != "unresolved" or not row or entry["prior_digest"] is not None
        or entry["intended_digest"] != row["installed_digest"]
        or not compatible(store, entry["desired_revision"], key) or entry["action"] != row["action"]
        for entry in conflicts
    ):
        return _hold("pending_or_unresolved"), None
    if not row or row["installed_digest"] != row["intended_digest"]:
        return _hold("origin_unknown"), None
    stream = _stream(db, key)
    if (not stream or not current(db, key, row["item"], stream["recording"])
            or not compatible(store, row["desired_revision"], key)):
        return _hold("revision_changed"), None
    lane = _wanted(db, row["item"], row["recording"], row["action"])
    # Another mix of the same dub has a lane of its own. A reset there counts if it came after this delivery.
    other = None if stream["recording"] == row["recording"] else _wanted(
        db, row["item"], stream["recording"], row["action"], after=row["job"])
    if not lane or not all(compatible(store, wanted[0], key) for wanted in (lane, other) if wanted):
        return _hold("superseded"), None
    try:
        try:
            mode = os.lstat(destination).st_mode
        except FileNotFoundError:
            if not os.path.isdir(os.path.dirname(destination)):
                return _hold("unverifiable"), None
        else:
            if conflicts:
                return _hold("pending_or_unresolved"), None
            if not stat.S_ISREG(mode):
                return _hold("not_regular"), None
            if publish.digest_file(destination) != row["installed_digest"]:
                return _hold("changed_outside" if row["destination"] == destination else "origin_unknown"), None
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
    """Use a fresh job for the current stream, with the original action and its own publication reservation."""
    destination = os.path.normpath(destination)
    with store.reading():
        request = jobs.get(store, job)
        decision, candidate = _check(store, destination, request["desired_revision"])
        if candidate is None:
            raise publish.Refused(decision.reason)
        row, data = candidate
        stream = _stream(store.db, request["desired_revision"])
        if (any(row[field] != request[field] for field in ("item", "action"))
                or request["recording"] != stream["recording"]):
            raise publish.Refused("wrong export lane")
    return publish.publish(store, job=job, worker=worker, attempt=attempt,
                           destination=destination, data=data, now=now, restore_from=row["id"])
