"""Disposable M1 demonstration: rename, same-path replacement, interrupted restore, stale worker."""
import os
import pathlib
import tempfile
from unittest import mock

from captionarr import exports, jobs, planner, publish
from captionarr.observe import Audio, Observation, Stream
from captionarr.store import Store

STAGES = planner.Stages("asr", "words", "edits", "layout")
root = pathlib.Path(tempfile.mkdtemp(prefix="m1-demo-"))
lib = root / "library"
lib.mkdir()


def observed(picture, sound):
    return Observation(
        Stream(picture, 0.0, 10.0, (10000,)),
        (Audio(sound, 0.0, 10.0, (10000,), position=0, language="eng", channels=2),),
    )


def new_store(name):
    folder = root / name
    store = Store(folder)
    return store


def reserve_publish(store, *, item, recording, key, destination, data, action="render",
                    worker="w-1", now=100.0):
    job = jobs.enqueue(store, item=item, recording=recording, action=action,
                       desired_revision=key, now=now)
    claimed = jobs.claim(store, worker=worker, now=now, lease=300.0)
    jobs.request_publication(store, job_id=job["id"], worker=worker,
                             attempt=claimed["attempt"], destination=str(destination), now=now)
    result = publish.publish(store, job=job["id"], worker=worker,
                             attempt=claimed["attempt"], destination=str(destination),
                             data=data, now=now)
    jobs.complete(store, job_id=job["id"], worker=worker, attempt=claimed["attempt"],
                  now=now + 0.5)
    return job, claimed, result


print("== 1. rename ==")
store = new_store("rename")
video = lib / "ep-1.mkv"
video.write_bytes(b"episode one bytes")
seen = store.record(str(video), observed("picture-1", "sound-1"))
recording = store.recordings(seen.source)[0]
key = exports.revision(store, str(video), 0, STAGES)
dest = lib / "ep-1.eng.ass"
job, claimed, result = reserve_publish(store, item=seen.item, recording=recording, key=key,
                                       destination=dest, data=b"title: one\n")
print("initial delivery:", result["state"], sorted(p.name for p in lib.iterdir()))
new_video = lib / "ep-1-renamed.mkv"
new_dest = lib / "ep-1-renamed.eng.ass"
os.rename(video, new_video)
os.rename(dest, new_dest)
store.gone(str(video))
seen2 = store.record(str(new_video), observed("picture-1", "sound-1"))
recording2 = store.recordings(seen2.source)[0]
print("renamed video keeps item:", seen2.item == seen.item,
      "recording:", recording2 == recording)
key2 = exports.revision(store, str(new_video), 0, STAGES)
decision = exports.inspect(store, str(new_dest), key2)
print("inspect renamed sidecar:", decision.work, decision.reason, decision.work)
job2, claimed2, result2 = reserve_publish(store, item=seen2.item, recording=recording2,
                                          key=key2, destination=new_dest,
                                          data=b"title: two\n", now=200.0)
print("replace after rename:", result2["state"], new_dest.read_bytes())

print("== 2. same-path replacement ==")
os.unlink(new_video)
new_video.write_bytes(b"replacement episode bytes")
store.gone(str(new_video))
seen3 = store.record(str(new_video), observed("picture-2", "sound-2"))
recording3 = store.recordings(seen3.source)[0]
key3 = exports.revision(store, str(new_video), 0, STAGES)
print("new sighting cut differs:", seen3.source != seen2.source, "key differs:", key3 != key2)
decision3 = exports.inspect(store, str(new_dest), key3)
print("inspect with new key:", decision3.work, decision3.reason, decision3.work)
decision_old = exports.inspect(store, str(new_dest), key2)
print("inspect old key against replacement:", decision_old.work, decision_old.reason)
job3 = jobs.enqueue(store, item=seen3.item, recording=recording3, action="render",
                    desired_revision=key3, now=300.0)
claimed3 = jobs.claim(store, worker="w-1", now=300.0, lease=300.0)
jobs.request_publication(store, job_id=job3["id"], worker="w-1",
                         attempt=claimed3["attempt"], destination=str(new_dest), now=300.0)
try:
    exports.restore(store, job=job3["id"], worker="w-1", attempt=claimed3["attempt"],
                    destination=str(new_dest), now=300.0)
    print("restore new key: succeeded")
except Exception as error:  # noqa: BLE001
    print("restore new key refused:", type(error).__name__, str(error))
print("old sidecar still at renamed path:", new_dest.read_bytes())

print("== 3. interrupted restore, zero model calls ==")
store2 = new_store("restore")
video2 = lib / "ep-2.mkv"
video2.write_bytes(b"episode two bytes")
seen_b = store2.record(str(video2), observed("picture-b", "sound-b"))
rec_b = store2.recordings(seen_b.source)[0]
key_b = exports.revision(store2, str(video2), 0, STAGES)
dest_b = lib / "ep-2.eng.ass"
data_b = b"title: restored\n"
res_b = reserve_publish(store2, item=seen_b.item, recording=rec_b, key=key_b,
                        destination=dest_b, data=data_b)[2]
os.unlink(dest_b)
counts_before = {
    table: store2.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    for table in ("run", "transcript", "word", "job")
}
inspect_b = exports.inspect(store2, str(dest_b), key_b)
print("inspect after loss:", inspect_b.work, inspect_b.reason, inspect_b.work)
restore_job = jobs.enqueue(store2, item=seen_b.item, recording=rec_b, action="render",
                           desired_revision=key_b, now=400.0)
restore_claim = jobs.claim(store2, worker="w-1", now=400.0, lease=300.0)
jobs.request_publication(store2, job_id=restore_job["id"], worker="w-1",
                         attempt=restore_claim["attempt"], destination=str(dest_b), now=400.0)
with mock.patch("captionarr.publish._replace", side_effect=KeyboardInterrupt):
    try:
        exports.restore(store2, job=restore_job["id"], worker="w-1",
                        attempt=restore_claim["attempt"], destination=str(dest_b), now=400.0)
    except KeyboardInterrupt:
        print("restore interrupted before swap; destination exists:", dest_b.exists())
actions = publish.recover(store2, now=401.0)
print("recover:", actions, "restored bytes equal:", dest_b.read_bytes() == data_b)
counts_after = {
    table: store2.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    for table in ("run", "transcript", "word", "job")
}
print("model-table counts unchanged:", counts_before, counts_after)
print("job actions:", [row[0] for row in store2.db.execute("SELECT DISTINCT action FROM job")])

print("== 4. stale worker ==")
store3 = new_store("stale")
(lib / "ep-3.mkv").write_bytes(b"episode three bytes")
seen_c = store3.record(str(lib / "ep-3.mkv"), observed("picture-c", "sound-c"))
rec_c = store3.recordings(seen_c.source)[0]
key_c = exports.revision(store3, str(lib / "ep-3.mkv"), 0, STAGES)
dest_c = lib / "ep-3.eng.ass"
old_job = jobs.enqueue(store3, item=seen_c.item, recording=rec_c, action="render",
                       desired_revision=key_c, now=500.0)
old_claim = jobs.claim(store3, worker="w-old", now=500.0, lease=300.0)
jobs.request_publication(store3, job_id=old_job["id"], worker="w-old",
                         attempt=old_claim["attempt"], destination=str(dest_c), now=500.0)
new_job = jobs.enqueue(store3, item=seen_c.item, recording=rec_c, action="render",
                       desired_revision=exports.revision(store3, str(lib / "ep-3.mkv"), 0,
                                                         planner.Stages("asr", "words", "edits", "v2")),
                       now=501.0)
new_claim = jobs.claim(store3, worker="w-new", now=501.0, lease=300.0)
jobs.request_publication(store3, job_id=new_job["id"], worker="w-new",
                         attempt=new_claim["attempt"], destination=str(dest_c), now=501.0)
try:
    publish.publish(store3, job=old_job["id"], worker="w-old", attempt=old_claim["attempt"],
                    destination=str(dest_c), data=b"stale\n", now=502.0)
    print("stale worker published")
except Exception as error:  # noqa: BLE001
    print("stale worker refused:", type(error).__name__, str(error), "dest exists:", dest_c.exists())
res_new = publish.publish(store3, job=new_job["id"], worker="w-new",
                          attempt=new_claim["attempt"], destination=str(dest_c),
                          data=b"current\n", now=503.0)
print("current worker:", res_new["state"], dest_c.read_bytes())
print("demo root:", root)
