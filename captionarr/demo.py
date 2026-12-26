"""Fills an empty folder with a made-up library, through the same functions that a real one goes through.

Every title, name and line here is invented. It shows each state that the web interface has to tell apart, a title that
looks like a page, and an episode that nobody named yet.
"""

from __future__ import annotations

import pathlib

from . import exports, jobs, planner, publish, recognition, repair
from .observe import Audio, Observation, Stream
from .recognition import Word
from .repair import Candidate, Doubt
from .sharing import Share
from .store import Store, StoreError

WORKER = "made-up"
LEASE = 10 * 365 * 86400.0  # work that is shown as going on may not end by itself
SAID = "Tell Orange that the harbor is closed. Nobody leaves before morning."
SHOW, OTHER = "The Lanterns of Sable Harbor", "Clockwork <b>Orchard</b> & Sons"
EPISODES = (  # title, season, episode, and what happened to it
    (SHOW, 1, "1", "done"),
    (SHOW, 1, "2", "doubt"),
    (SHOW, 1, "3", "held"),
    (SHOW, 1, "4", "working"),
    (SHOW, 1, "5", "queued"),
    (OTHER, None, "Film", "paused"),
    (None, None, None, "new"),
)

SHARES = (  # nobody is behind these names, and nothing is ever sent
    Share("Made-up Speech", "speech", "speech.example", "The sound of the dub, cut into pieces."),
    Share("Made-up Catalogue", "names", "names.example", "A name that is in doubt, and the public number of the show."),
)


def _seen(n: int) -> Observation:
    """What :func:`captionarr.observe.observe` would say of a video with one English dub."""
    return Observation(
        Stream(f"made-up picture {n}", 0.0, 1440.0, (1_440_000,)),
        (Audio(f"made-up dub {n}", 0.0, 1440.0, (1_440_000,), 0, "eng", 2),),
    )


def _heard(store, source, slow: bool) -> int:
    words = [Word(" " + text, 60 + n * 0.5, 60.4 + n * 0.5, 0.9, None) for n, text in enumerate(SAID.split())]
    if slow:  # the last word takes far too long
        words[-1] = Word(words[-1].text, words[-1].start, words[-1].start + 9, 0.4, None)
    asked = recognition.Request("made-up 1", "made-up", "1", "en", "", {}, {})
    return recognition.finish(store, recognition.begin(store, source, 0, asked), words)


def _episode(store, folder, n, title, season, episode, fate):
    video = folder / f"{n}.mkv"  # there is no such file, and nothing reads it
    item = store.add_item(title, season, episode)
    source = store.record(video, _seen(n), item).source
    recording = store.recordings(source)[0]
    if fate == "new":
        return

    def job(action, transcript="new", correction="-"):
        stages = planner.Stages("made-up", str(transcript), correction, "-")
        wanted = exports.revision(store, video, 0, stages)
        return jobs.enqueue(store, item=item, recording=recording, action=action, desired_revision=wanted)["id"]

    def claim():
        got = jobs.claim(store, worker=WORKER, lease=LEASE)
        return {"job_id": got["id"], "worker": WORKER, "attempt": got["attempt"]}

    speech = job("speech")
    if fate == "queued":
        return
    if fate == "paused":
        jobs.pause(store, job_id=speech)
        return
    claimed = claim()
    if fate == "working":
        return
    jobs.complete(store, **claimed)
    transcript, decisions = _heard(store, source, fate == "doubt"), []
    if fate == "doubt":
        doubt = Doubt(1, 1, "a known mishearing", (Candidate("Orrin", "glossary"),))
        decisions = repair.settle(store, transcript, [doubt], None)
    job("subtitle", transcript, ",".join(map(str, decisions)) or "as-heard")
    claimed = claim()
    if fate == "held":
        jobs.fail(store, reason="unverified_delivery", **claimed)
        return
    destination = str(folder / f"{n}.en.dub.ass")
    jobs.request_publication(store, destination=destination, **claimed)
    publish.publish(store, job=claimed["job_id"], worker=WORKER, attempt=claimed["attempt"], destination=destination,
                    data=b"made up\n")  # fmt: skip
    jobs.complete(store, **claimed)


def fill(folder) -> None:
    folder = pathlib.Path(folder).resolve()
    if any(folder.iterdir()):
        raise StoreError("made-up data goes into an empty folder only")
    with Store(folder) as store:
        for n, one in enumerate(EPISODES, 1):
            _episode(store, folder, n, *one)
