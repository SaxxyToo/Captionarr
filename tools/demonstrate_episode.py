"""One episode from import to playback, on a copy. The demonstration that ends M2, and not a way to run a library.

    python3 tools/demonstrate_episode.py VIDEO FOLDER --model SPEECH_MODEL [--video]

VIDEO is only read. Its copy, the database and every output are in FOLDER, which has to be new or from an earlier run.
Running it again shows what is not done twice, and running it with another VIDEO shows what a new cut does.

It prints one line of JSON for every step, with numbers of the database in place of titles, paths and text. What the
planner says is done and nothing else, so a step that is missing in the trace did not happen.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import suppress
from dataclasses import asdict

if __package__ in (None, ""):
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from captionarr import captions, embed, exports, jobs, planner, publish, recognition, render, repair, sound, speech
from captionarr import validation
from captionarr.observe import Unusable, observe
from captionarr.store import Store

WORKER = "demonstration"
LEASE = 900.0  # seconds. It is renewed before every piece of speech
OURS = {"state", "sample", "with-subtitles"}  # what a folder of this tool holds
UNFINISHED = ("pending", "staged", "swapped", "unresolved")
STEPS = 6  # decode, correct, render and skip, with room for a restore. More would mean that it goes round in circles


class Held(Exception):
    """This output is not made now. ``reason`` is a fixed word and nothing private."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class Job:
    """A claim for one step. It fails with the step, so that the same can be asked again."""

    def __init__(self, store, item, recording, action, revision):
        self.store = store
        self.id = jobs.enqueue(store, item=item, recording=recording, action=action, desired_revision=revision)["id"]
        claimed = jobs.claim(store, worker=WORKER, lease=LEASE)
        while claimed and claimed["id"] != self.id:  # left by a run that was killed before it could claim it
            jobs.fail(store, job_id=claimed["id"], worker=WORKER, attempt=claimed["attempt"], reason="left_over")
            claimed = jobs.claim(store, worker=WORKER, lease=LEASE)
        if not claimed:
            raise Held("another_worker")
        self.claim = {"worker": WORKER, "attempt": claimed["attempt"]}

    def renew(self):
        jobs.renew(self.store, job_id=self.id, lease=LEASE, **self.claim)

    def reserve(self, destination):
        jobs.request_publication(self.store, job_id=self.id, destination=destination, **self.claim)

    def __enter__(self):
        return self

    def __exit__(self, kind, error, _):
        if kind is None:
            jobs.complete(self.store, job_id=self.id, **self.claim)
        elif issubclass(kind, Exception):  # a killed or interrupted worker leaves its claim, as it would anywhere
            with suppress(jobs.Refused):  # the claim may be what was lost
                jobs.fail(self.store, job_id=self.id, reason=getattr(error, "reason", kind.__name__), **self.claim)


class Episode:
    """What is known about the video at one path while its outputs are made."""

    def __init__(self, store, video, recognizer, trace, layout):
        self.store, self.video, self.recognizer = store, os.path.abspath(video), recognizer
        self.trace = trace
        self.seen = observe(self.video)
        self.layout = layout or (render.Layout(fps=self.seen.fps) if self.seen.fps else render.Layout())
        found = store.record(self.video, self.seen)
        self.source, self.item = found.source, found.item
        self.duration = self.seen.picture.end - self.seen.picture.start
        trace("observe", source=self.source, audio=len(self.seen.audio), seconds=round(self.duration))

    def job(self, position, action, revision):
        return Job(self.store, self.item, self.store.recordings(self.source)[position], action, revision)

    def hear(self, position, spans=None):
        """The speech. What the store has of it is not heard again."""
        spoken = exports.revision(self.store, self.video, position, planner.Stages("speech", "-", "-", "-"))
        with self.job(position, "speech", spoken) as job:
            return speech.transcribe(
                self.store, self.source, position, self.video, self.seen, self.recognizer, spans=spans, go_on=job.renew
            )

    def captions(self, position):
        """Whether somebody already wrote captions for this dub. Without any English text there is nothing to compare."""
        tracks = captions.inside(self.video, self.seen.picture.start) + captions.beside(self.store, self.video)
        spans, heard = captions.windows(self.duration), None
        if any(t.words and not t.generated for t in tracks):
            heard = recognition.words_of(self.store, self.hear(position, spans))
        found = captions.judge(heard, tracks, spans)
        self.trace("captions", verdicts=[v.result for v in found.verdicts], result=found.action, reason=found.reason)
        if found.action != "process":
            raise Held(found.reason)

    def deliver(self, position, destination, action):
        """Does what the planner says for this output until nothing is left, and returns the last decision."""
        store, track = self.store, planner.Track(self.source, position)
        old = exports.published(store, destination)
        kept = old and store.fits(old.track.source, old.track.position, self.source, position) == "same"
        # An update of the recogniser is no reason to hear a finished episode again, so its words stay.
        transcript = int(old.stages.transcript) if kept else speech.known(
            store, self.source, position, self.seen, self.recognizer)  # fmt: skip
        correction, ready = old.stages.correction if kept else "new", "words" if transcript and not kept else "nothing"
        for _ in range(STEPS):
            stages = planner.Stages(self.recognized(transcript), str(transcript or "new"), correction, render.revision(self.layout))
            plan = self.plan(track, stages, old, destination, ready, bool(kept))
            self.trace("plan", output=action, work=plan.work, reason=plan.reason, visible=plan.visible)
            if plan.work == "decode":
                transcript, ready = self.hear(position), "words"
                self.trace("speech", transcript=transcript, words=len(recognition.words_of(store, transcript)))
            elif plan.work == "correct":
                # Nothing in the project finds doubtful words yet, so there is no question for a chooser.
                decisions = repair.settle(store, transcript, [], None)
                correction, ready = ",".join(map(str, decisions)) or "as-heard", "text"
                self.trace("repair", decisions=len(decisions))
            elif plan.work in ("render", "restore"):
                key = exports.revision(store, self.video, position, stages)
                with self.job(position, action, key) as job:
                    job.reserve(destination)
                    if plan.work == "restore":
                        exports.restore(store, job=job.id, destination=destination, **job.claim)
                    else:
                        self.render(job, track, transcript, correction, plan, destination)
                self.trace("publish", output=action, restored=plan.work == "restore")
                old, kept, ready = exports.published(store, destination), True, "nothing"
            elif plan.work == "skip":
                return plan
            else:
                raise Held(plan.reason)
        raise Held("no_progress")

    def recognized(self, transcript):
        """The recognition stage names what the words were heard with, also when the recogniser is another one now."""
        if not transcript:
            return "new"
        asked = json.dumps(asdict(recognition.request_of(self.store, transcript)), sort_keys=True)
        return hashlib.sha256(asked.encode()).hexdigest()[:16]

    def plan(self, track, stages, old, destination, ready, kept):
        installed, readable = None, True
        try:
            installed = publish.digest_file(destination)
        except OSError:
            readable = False
        pending = False  # an unfinished write counts until a later one is verified, also one that nobody could settle
        for row in publish.delivery(self.store, destination=destination):
            pending = row["state"] != "verified" and (pending or row["state"] in UNFINISHED)
        saved = old and self.store.db.execute("SELECT 1 FROM export_copy WHERE digest = ?", (old.digest,)).fetchone()
        return planner.explain(
            self.store, track, stages, old, locator=str(self.source), installed=installed, readable=readable,
            generation=old.generation if old else 0, saved_render=old.digest if saved else None,
            words_available=kept, corrections_available=kept, ready=ready, pending=pending,
        )  # fmt: skip

    def render(self, job, track, transcript, correction, plan, destination):
        decisions = () if correction == "as-heard" else tuple(map(int, correction.split(",")))
        words = recognition.words_of(self.store, transcript)
        if self.layout.skip_silence:
            words = render.voiced(words, speech.silence_of(self.store, transcript))
        shown = render.shown(words, readings=repair.readings(self.store, transcript, decisions)) if words else []
        cues = render.cues(shown, self.layout, self.duration)
        data = render.ass(cues)
        # Nothing assesses the speech yet, so only what the check finds by itself can stop this.
        checked = validation.check(
            self.store, track=track, transcript=transcript, plan=plan, data=data, duration=self.duration,
            findings=(), attempts=0, decisions=decisions, layout=self.layout,
        )  # fmt: skip
        self.trace("check", work=checked.work, reason=checked.reason, cues=len(cues), review=len(checked.review))
        if checked.work != "publish":
            raise Held(checked.reason)
        job.renew()
        if destination.endswith(".ass"):
            publish.publish(self.store, job=job.id, destination=destination, data=data, **job.claim)
        else:
            embed.embed(self.store, job=job.id, source=self.video, track=track, destination=destination,
                        ass_data=data, workspace=os.path.dirname(destination), **job.claim)  # fmt: skip


def _frame(video, at, subtitle=None) -> str:
    """The digest of the picture at one moment, drawn with the subtitle by the library that players use."""
    with tempfile.TemporaryDirectory() as folder:
        chain = f"setpts=PTS-STARTPTS,trim=start={at},"
        if subtitle:
            shutil.copyfile(subtitle, os.path.join(folder, "shown.ass"))  # a filter cannot take every path
            chain += "ass=shown.ass,"
        args = ["ffmpeg", "-v", "error", "-nostdin", "-i", f"file:{video}", "-map", "0:V:0"]
        args += ["-vf", chain + "format=yuv420p", "-frames:v", "1", "-f", "hash", "-"]
        done = subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL, check=False, cwd=folder)
    if done.returncode or not done.stdout.strip():
        raise Held("not_playable")
    return done.stdout.decode()


def playback(video, subtitle, trace) -> None:
    """Draws the installed file. The picture has to change while a cue is up, and to stay as it was before the first."""
    lines = [x.split(",", 3)[1:3] for x in pathlib.Path(subtitle).read_text("utf-8").splitlines() if x[:9] == "Dialogue:"]
    times = [[captions._seconds(t) for t in line] for line in lines]
    first, last = next((t for t in times if t[1] - t[0] >= 0.5), times[0])
    middle, before = (first + last) / 2, 0.0 if times[0][0] > 0.2 else None
    video, subtitle = os.path.abspath(video), os.path.abspath(subtitle)
    shown = _frame(video, middle) != _frame(video, middle, subtitle)
    clean = None if before is None else _frame(video, before) == _frame(video, before, subtitle)
    trace("playback", drawn=shown, clean_before=clean)
    if not shown or clean is False:
        raise Held("not_shown")


def run(store, video, recognizer, trace, *, layout=None, videos=None) -> str:
    """Makes the subtitles of one video, beside it, and answers "done" or the reason why something is not there.

    An explicit layout overrides the average picture rate. Unknown rates use the default layout.
    ``videos`` is a folder for a second copy of the video with the subtitle inside. A failure leaves what was published
    before. Whether that still belongs to this video is in the trace and in the store, and never assumed."""
    video, result = os.path.abspath(video), "done"
    jobs.recover(store)
    publish.recover(store)
    try:
        episode = Episode(store, video, recognizer, trace, layout)
        found = sound.settle(store, episode.source, video, episode.seen)
        trace("select", kinds=[s.kind for s in found.streams], outputs=len(found.outputs), question=found.question)
        if found.question:
            raise Held(found.question)
    except (Held, Unusable) as error:
        trace("held", reason=error.reason)
        return error.reason
    stem = os.path.splitext(video)[0]
    for output in found.outputs:
        position, places = output.positions[0], {"subtitle": stem + output.suffix + ".ass"}
        if videos:
            places["video"] = os.path.join(os.path.abspath(videos), os.path.basename(stem) + output.suffix + ".mkv")
        try:
            episode.captions(position)
            for kind, destination in places.items():
                episode.deliver(position, destination, kind)
                if kind == "subtitle":
                    playback(video, destination, trace)
        except Exception as error:  # noqa: BLE001 - its message can hold a path or text, so only a fixed word is shown
            result = getattr(error, "reason", None) or type(error).__name__
            trace("held", reason=result)
        for kind, destination in places.items():
            old = exports.published(store, destination)
            # A second opinion, from the check that restoring uses: is this file right for the video that is there now?
            here = old and exports.inspect(store, destination, exports.revision(store, video, position, old.stages))
            reason = here.reason if here else "nothing"
            trace("installed", output=kind, current=bool(here) and here.work == "skip", reason=reason)
    return result


def _copy(source, folder) -> str:
    """The sample, replaced in one step. It always has one name, as when a better release takes the place of another."""
    source, folder = os.path.realpath(source), os.path.realpath(folder)
    if os.path.commonpath([source, folder]) == folder:
        raise Held("video_inside_folder")
    if os.path.isdir(folder) and not set(os.listdir(folder)) <= OURS:
        raise Held("folder_not_empty")
    for name in OURS:
        os.makedirs(os.path.join(folder, name), exist_ok=True)
    sample = os.path.join(folder, "sample", "episode.mkv")
    shutil.copyfile(source, sample + ".part")
    os.replace(sample + ".part", sample)
    return sample


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("video")
    parser.add_argument("folder", help="new, or from an earlier run")
    parser.add_argument("--model", required=True, help="folder of a faster-whisper model")
    parser.add_argument("--video", dest="embed", action="store_true", help="also make a video with the subtitle inside")
    a = parser.parse_args()
    began = time.monotonic()

    def trace(step, **found):
        print(json.dumps({"at": round(time.monotonic() - began, 1), "step": step, **found}), flush=True)

    from captionarr.whisper import Whisper

    try:
        sample = _copy(a.video, a.folder)
        with Store(os.path.join(a.folder, "state")) as store:
            videos = os.path.join(a.folder, "with-subtitles") if a.embed else None
            result = run(store, sample, Whisper(a.model), trace, videos=videos)
    except Exception as error:  # noqa: BLE001 - as above
        result = getattr(error, "reason", None) or type(error).__name__
    trace("result", result=result)
    return 0 if result == "done" else 1


if __name__ == "__main__":
    sys.exit(main())
