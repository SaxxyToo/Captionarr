"""One episode from import to playback, on a copy. The demonstration that ends M2, and not a way to run a library.

    python3 tools/demonstrate_episode.py VIDEO FOLDER --model SPEECH_MODEL [--video] [--signs]
                                         [--names NAMES | --glossary GLOSSARY [--others TRANSLATION ...]]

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
from collections import Counter
from contextlib import suppress
from dataclasses import asdict

if __package__ in (None, ""):
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from captionarr import captions, embed, exports, jobs, planner, publish, recognition, render, repair, sound, speech
from captionarr import glossary, names, second, signs, validation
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

    def __init__(self, store, video, recognizer, trace, layout, signs_too=False, named=None, terms=(), hearing=None,
                 others=()):  # fmt: skip
        self.store, self.video, self.recognizer, self.named = store, os.path.abspath(video), recognizer, named
        self.trace, self.signs_too, self.top = trace, signs_too, None
        self.terms, self.hearing, self.others = terms, hearing, others
        self.seen = observe(self.video)
        self.layout = layout or (render.Layout(fps=self.seen.fps) if self.seen.fps else render.Layout())
        found = store.record(self.video, self.seen)
        self.source, self.item = found.source, found.item
        self.duration = self.seen.picture.end - self.seen.picture.start
        trace("observe", source=self.source, audio=len(self.seen.audio), seconds=round(self.duration))

    def job(self, position, action, revision):
        return Job(self.store, self.item, self.store.recordings(self.source)[position], action, revision)

    def hear(self, position, spans=None, named=False):
        """The speech. What the store has of it is not heard again. ``named`` is the second hearing."""
        kind, recognizer = ("speech with names", self.named) if named else ("speech", self.recognizer)
        spoken = exports.revision(self.store, self.video, position, planner.Stages(kind, "-", "-", "-"))
        with self.job(position, "speech", spoken) as job:
            return speech.transcribe(
                self.store, self.source, position, self.video, self.seen, recognizer, spans=spans, go_on=job.renew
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
        if self.signs_too:
            self.signs(found.verdicts)
        if self.terms:
            self.names(found.verdicts)

    def names(self, verdicts):
        """Chooses the names for the second hearing by the translations. Without any there is no second hearing."""
        read = [signs.read(t, self.seen.picture.start) for t in captions.translated(self.video, verdicts).values()]
        found = names.hint(self.terms, [x.text for one in read for x in (*one.lines, *one.others)], self.others)
        self.named = self.hearing([n.text for n in found.names]) if found.names else None
        sources = Counter(source for n in found.names for source in {t.source for t in n.terms})
        self.trace("names", translations=len(read), terms=len(self.terms), chosen=len(found.names),
                   sources=sources, common=len(found.common), other_lines=len(self.others))  # fmt: skip

    def signs(self, verdicts):
        """Keeps the signs and lyrics of the translated track that has the most. Without any the file is as it was."""
        tracks = captions.translated(self.video, verdicts)
        stream, found = signs.choose(tracks, self.seen.picture.start) or (None, signs.Found((), {}))
        self.top = signs.keep(self.store, self.source, stream, found) if found.lines else None
        kinds = Counter(line.kind for line in found.lines)
        self.trace("signs", tracks=len(tracks), chosen=stream, signs=kinds["sign"], lyrics=kinds["lyric"],
                   not_taken=found.left, as_dialogue=found.dialogue,
                   read=signs.revision((*found.lines, *found.others)))  # fmt: skip

    def above(self):
        return () if self.top is None else signs.kept(self.store, self.top, self.source)

    def deliver(self, position, destination, action):
        """Does what the planner says for this output until nothing is left, and returns the last decision."""
        store, track = self.store, planner.Track(self.source, position)
        old = exports.published(store, destination)
        kept = old and store.fits(old.track.source, old.track.position, self.source, position) == "same"
        # An update of the recogniser is no reason to hear a finished episode again, so its words stay.
        transcript = int(old.stages.transcript) if kept else speech.known(
            store, self.source, position, self.seen, self.recognizer)  # fmt: skip
        correction, ready = old.stages.correction if kept else "new", "words" if transcript and not kept else "nothing"
        look = render.revision(self.layout, duration=self.duration) + signs.revision(self.above())
        for _ in range(STEPS):
            stages = planner.Stages(self.recognized(transcript), str(transcript or "new"), correction, look)
            plan = self.plan(track, stages, old, destination, ready, bool(kept))
            self.trace("plan", output=action, work=plan.work, reason=plan.reason, visible=plan.visible)
            if plan.work == "decode":
                transcript, ready = self.hear(position), "words"
                self.trace("speech", transcript=transcript, words=len(recognition.words_of(store, transcript)))
            elif plan.work == "correct":
                decisions = self.correct(position, transcript)
                correction, ready = ",".join(map(str, decisions)) or "as-heard", "text"
                self.trace("repair", decisions=len(decisions),
                           replaced=len(repair.readings(store, transcript, decisions)))  # fmt: skip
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

    def correct(self, position, transcript):
        """The decisions on doubtful words, of a second hearing with names and of a glossary."""
        words, heard = recognition.words_of(self.store, transcript), ()
        if self.named is not None:
            again = self.hear(position, named=True)
            asked = recognition.request_of(self.store, again)
            sent = asked.prompt.split(", ") if asked.settings.get("prompt_as") == "hotwords" else []
            heard = second.doubts(words, recognition.words_of(self.store, again), sent)
        decisions = repair.settle(self.store, transcript, heard, second.Names())
        if self.terms:
            found = names.select(self.terms, words)
            # Where both doubt a word, the one that listened again goes first. A known mishearing says only that a word
            # can be wrong, not that it is wrong here, so nobody chooses and it stays open for a person.
            known = [d for d in found.doubts if all(d.last < h.first or h.last < d.first for h in heard)]
            decisions += repair.settle(self.store, transcript, known, None)
            self.trace("glossary", heard=sum(bool(f.heard) for f in found.found), doubts=len(found.doubts),
                       listed=len(known), unknown=len(found.unknown))  # fmt: skip
        return decisions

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
        top, changes = signs.place(self.above(), cues, self.duration)
        if self.top is not None:
            self.trace("top", shown=len(top), **Counter(f"{c.what}_{c.reason}" for c in changes))
        data = signs.ass(cues, top)
        # Nothing assesses the speech yet, so only what the check finds by itself can stop this.
        checked = validation.check(
            self.store, track=track, transcript=transcript, plan=plan, data=data, duration=self.duration,
            findings=(), attempts=0, decisions=decisions, layout=self.layout, top=self.top,
        )  # fmt: skip
        self.trace("check", work=checked.work, reason=checked.reason, cues=len(cues), review=len(checked.review))
        if checked.work != "publish":
            raise Held(checked.reason)
        job.renew()
        if destination.endswith(".ass"):
            publish.publish(self.store, job=job.id, destination=destination, data=data, **job.claim)
            if self.top is not None:  # signs may never change the dialogue, so the file is compared with one without
                usual = [x for x in render.ass(cues).splitlines() if x.startswith(b"Dialogue:")]
                there = pathlib.Path(destination).read_bytes()
                same = usual == [x for x in there.splitlines() if x.startswith(b"Dialogue: 0,")]
                self.trace("dialogue", lines=len(usual), same=same, file=hashlib.sha256(there).hexdigest())
        else:
            embed.embed(self.store, job=job.id, source=self.video, track=track, destination=destination,
                        ass_data=data, workspace=os.path.dirname(destination), **job.claim)  # fmt: skip


def _frame(video, at, subtitle=None) -> str:
    """The digest of the picture at one moment, drawn with the text of a subtitle by the library that players use."""
    with tempfile.TemporaryDirectory() as folder:
        chain = f"setpts=PTS-STARTPTS,trim=start={at},"
        if subtitle:
            pathlib.Path(folder, "shown.ass").write_text(subtitle, "utf-8")  # a filter cannot take every path
            chain += "ass=shown.ass,"
        args = ["ffmpeg", "-v", "error", "-nostdin", "-i", f"file:{video}", "-map", "0:V:0"]
        args += ["-vf", chain + "format=yuv420p", "-frames:v", "1", "-f", "hash", "-"]
        done = subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL, check=False, cwd=folder)
    if done.returncode or not done.stdout.strip():
        raise Held("not_playable")
    return done.stdout.decode()


def playback(video, subtitle, trace) -> None:
    """Draws the installed file. The picture has to change while a cue is up, and to stay as it was before the first.

    Dialogue and signs are on two layers. Each is compared with the file without it, so neither can hide the other."""
    text, video, layers = pathlib.Path(subtitle).read_text("utf-8"), os.path.abspath(video), {}
    for line in text.splitlines():
        if line.startswith("Dialogue:"):
            layer, *times = line.removeprefix("Dialogue:").split(",", 3)[:3]
            layers.setdefault(layer.strip(), []).append([captions._seconds(t) for t in times])

    def drawn(layer):
        first, last = next((t for t in layers[layer] if t[1] - t[0] >= 0.5), layers[layer][0])
        rest = "".join(x for x in text.splitlines(True) if not x.startswith(f"Dialogue: {layer},"))
        return _frame(video, (first + last) / 2, rest) != _frame(video, (first + last) / 2, text)

    shown = {name: drawn(layer) for name, layer in (("drawn", "0"), ("signs_drawn", "1")) if layer in layers}
    early = min(t[0] for times in layers.values() for t in times) <= 0.2
    clean = None if early else _frame(video, 0.0) == _frame(video, 0.0, text)
    trace("playback", **shown, clean_before=clean)
    if not all(shown.values()) or clean is False:
        raise Held("not_shown")


def run(store, video, recognizer, trace, *, layout=None, videos=None, signs_too=False, named=None,
        terms=(), hearing=None, others=()) -> str:  # fmt: skip
    """Makes the subtitles of one video, beside it, and answers "done" or the reason why something is not there.

    An explicit layout overrides the average picture rate. Unknown rates use the default layout.
    ``signs_too`` also shows the signs and lyrics of a translated track. It is off until real episodes were measured.
    ``named`` is a recogniser with names, for a second hearing that may correct the first at a name. It is off too, and
    says nothing about a subtitle that is there already. Instead of it, ``terms`` are what ``glossary.resolve`` gave for
    this episode, and ``hearing`` makes such a recogniser from the names of them that a translation has. Their known
    mishearings are left open for review.
    ``others`` are the lines of the translations of the show's other episodes.
    ``videos`` is a folder for a second copy of the video with the subtitle inside. A failure leaves what was published
    before. Whether that still belongs to this video is in the trace and in the store, and never assumed."""
    video, result = os.path.abspath(video), "done"
    jobs.recover(store)
    publish.recover(store)
    try:
        episode = Episode(store, video, recognizer, trace, layout, signs_too, named, terms, hearing, others)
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


def _terms(store, path):
    """What the glossary in this file and the personal choices in the store give for the episode it names."""
    given = json.loads(pathlib.Path(path).read_text("utf-8"))
    spellings = [
        glossary.Spelling(**{
            **s, "scope": glossary.Scope(**s["scope"]), "accepted": tuple(s.get("accepted", ())),
            "misheard": tuple(s.get("misheard", ())), "episodes": frozenset(s.get("episodes", ())),
        })
        for s in given["spellings"]
    ]  # fmt: skip
    return glossary.resolve(spellings, glossary.choices(store), glossary.Scope(**given["episode"]))


def _others(paths):
    """The lines of these subtitle files. One that cannot be read is an error, not one without words."""
    lines = []
    for path in paths:
        text = captions._texts(path, [0]).get(0) if path.lower().endswith(captions.TEXT_FILES) else None
        found = signs.read(text or "")
        if not (found.lines or found.others):
            raise Held("other_translation_unreadable")
        lines += [x.text for x in (*found.lines, *found.others)]
    return lines


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("video")
    parser.add_argument("folder", help="new, or from an earlier run")
    parser.add_argument("--model", required=True, help="folder of a faster-whisper model")
    parser.add_argument("--video", dest="embed", action="store_true", help="also make a video with the subtitle inside")
    parser.add_argument("--signs", action="store_true", help="also show translated signs and lyrics at the top")
    again = parser.add_mutually_exclusive_group()
    again.add_argument("--names", help="JSON list of the names of this episode, to hear it once more with them")
    again.add_argument("--glossary", help='JSON with "episode", a scope, and "spellings". The translation chooses')
    parser.add_argument("--others", nargs="+", default=(), metavar="TRANSLATION",
                        help="subtitle files that translate the show's other episodes, never captions of the dub"
                        ". With --glossary, their ordinary words are not sent as names")  # fmt: skip
    a = parser.parse_args()
    if a.others and not a.glossary:
        parser.error("--others needs --glossary")
    began = time.monotonic()

    def trace(step, **found):
        print(json.dumps({"at": round(time.monotonic() - began, 1), "step": step, **found}), flush=True)

    from captionarr.whisper import Whisper

    try:
        sample = _copy(a.video, a.folder)
        with Store(os.path.join(a.folder, "state")) as store:
            videos = os.path.join(a.folder, "with-subtitles") if a.embed else None
            named, terms = None, _terms(store, a.glossary) if a.glossary else ()
            if a.names:
                named = Whisper(a.model, names=json.loads(pathlib.Path(a.names).read_text("utf-8")))
            result = run(store, sample, Whisper(a.model), trace, videos=videos, signs_too=a.signs, named=named,
                         terms=terms, others=_others(a.others),
                         hearing=lambda chosen: Whisper(a.model, names=chosen))  # fmt: skip
    except Exception as error:  # noqa: BLE001 - as above
        result = getattr(error, "reason", None) or type(error).__name__
    trace("result", result=result)
    return 0 if result == "done" else 1


if __name__ == "__main__":
    sys.exit(main())
