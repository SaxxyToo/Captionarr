"""C24. Decide whether to offer one candidate to the publisher. Never write or retry here."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Mapping

from . import formats, planner, recognition, render, repair, signs, speech
from .store import Store, StoreError


@dataclass(frozen=True)
class Decision:
    work: str
    reason: str
    action: str
    visible: str
    review: tuple[int, ...] = ()  # transcript word numbers, never text


REPAIR = {
    "coverage": "Listen to the missing span and restore supported words.",
    "repetition": "Compare the repeated span with speech before removing any words.",
    "hallucination": "Check unsupported words against speech.",
    "sync": "Check speech times against the picture and realign the affected span.",
}

OUTSIDE = 50  # more than one word in so many wholly outside the picture means that they do not belong to it

NEXT = {
    "recover": "Reconcile the interrupted write before replacing anything.",
    "restore": "Restore the verified compatible export through the publisher.",
    "verify": "Verify the source, ownership and delivery history.",
    "hold": "Resolve the source or destination conflict and replan.",
    "wait": "Wait for the source to finish.",
    "decode": "Finish recognition and replan.",
    "correct": "Finish correction and replan.",
    "skip": "Keep the current export.",
}


def check(
    store: Store, *, track: planner.Track | None, transcript: int, plan: planner.Decision,
    data: bytes, duration: float, findings: tuple[str, ...], attempts: int,
    decisions: tuple[int, ...] = (), layout: render.Layout = render.Layout(),
    voices: Mapping[int, object] | None = None, format: str = "ass", top: int | None = None,
) -> Decision:
    """Use the fresh render plan for this track and revision, after processing.

    Supply significant findings from the completed speech assessment (empty if clear)
    and the number of recoveries already used for this job, including before restart.
    ``top`` is the number that ``signs.keep`` gave to the signs and lyrics in this file.
    """
    def hold(reason, action):
        return Decision("hold", reason, action, plan.visible)

    def recover(reason):
        if attempts:
            return hold(reason, "Repair manually and resubmit. " + REPAIR[reason])
        return Decision("recover", reason, REPAIR[reason], plan.visible)

    if plan.work != "render":
        return hold(plan.reason, NEXT.get(plan.work, "Replan before publication."))
    if plan.visible not in ("previous", "nothing", "incompatible"):
        return hold("unverified_delivery", "Compare the destination with the last verified delivery.")
    if format not in ("ass", "srt"):
        return hold("invalid_format", "Choose ASS or SRT output.")
    if format == "srt" and top is not None:
        return hold("invalid_format", "SRT has no place for signs. Render it without them.")
    if (type(attempts) is not int or attempts < 0 or not isinstance(findings, tuple)
            or any(not isinstance(f, str) or f not in REPAIR for f in findings)):
        return hold("incomplete_assessment", "Verify the speech assessment and recovery history.")
    if (not isinstance(track, planner.Track) or type(duration) not in (int, float)
            or not math.isfinite(duration) or duration <= 0 or not math.isfinite(duration * 100)
            or type(transcript) is not int or not isinstance(decisions, tuple)
            or any(type(n) is not int for n in decisions) or type(top) not in (int, type(None))):
        return hold("missing_input", "Verify the selected track, transcript and ASS picture duration.")
    if type(data) is not bytes or not data:
        return hold("invalid_output", "Render a complete ASS file.")
    try:
        with store.reading():
            run = recognition._run_of(store, transcript)
            match = store.fits(run["source"], run["position"], track.source, track.position)
            if match != "same":
                reason = "wrong_stream" if match == "other" else "unverified_stream"
                return hold(reason, "Confirm the performance and timing or transcribe the selected stream.")
            # The transcript came from this recording, even when another mix is compatible.
            audio = store._track(run["source"], run["position"])
            audio_start = run["offset"]
            audio_end = audio_start + json.loads(audio["marks"])[-1] / 1000
            words = recognition.words_of(store, transcript)
            silence = speech.silence_of(store, transcript)
            readings = repair.readings(store, transcript, decisions)
            lines = () if top is None else signs.kept(store, top, track.source)
            doubts = [store._one("SELECT first, last, result FROM decision WHERE id = ?", n) for n in decisions]
    except StoreError:
        return hold("missing_input", "Verify the track, transcript and correction records together.")

    if not words:
        return recover("coverage")
    timed = [w for w in words if w.start is not None]
    # Decoding can differ from packet duration by speech.GAP. No amount of
    # in-picture dialogue makes a word beyond the decoded sound plausible.
    if any(w.start < audio_start or w.end > audio_end + speech.GAP for w in timed):
        return recover("sync")
    # Sound often starts a little before the picture and can go on for seconds after it. The renderer handles both.
    outside = sum(w.end <= 0 or w.start >= duration for w in timed)
    if not timed or outside * OUTSIDE > len(timed):
        return recover("sync")
    if (not isinstance(layout, render.Layout) or type(layout.width) is not int or layout.width <= 0
            or type(layout.single) is not int or layout.single < 0
            or type(layout.skip_silence) is not bool or type(layout.fps) not in (int, float) or not math.isfinite(layout.fps) or layout.fps <= 0):
        return hold("invalid_output", "Check the layout and frame rate.")
    try:
        placed = render.voiced(words, silence) if layout.skip_silence else words
        cues = render.cues(render.shown(placed, voices, readings), layout, duration)
    except (render.RenderError, OverflowError):
        return hold("invalid_output", "Repair the cue timing and render again.")
    if [n for cue in cues for n in cue.words] != list(range(len(words))):
        return hold("invalid_output", "Rebuild the cue map from all transcript words in order.")
    limit = render.picture_end(duration)
    if any(not 0 <= c.start < c.end <= limit or (i and cues[i - 1].end > c.start)
           for i, c in enumerate(cues)):
        return hold("invalid_output", "Correct overlapping or out-of-bounds cues.")
    above, _ = signs.place(lines, cues, duration)
    if any(c.end >= 3600000 for c in (*cues, *above)):  # ASS has one digit for hours
        return hold("invalid_output", "Choose an output format that can represent these times.")
    expected = signs.ass(cues, above) if format == "ass" else formats.srt(cues)
    if data != expected or any(b < 32 and b != 10 for b in data):
        return hold("invalid_output", "Render again from the selected words, corrections, signs and layout.")
    if findings:
        return recover(findings[0])

    # What a chooser replaced or kept is answered. The rest is still open.
    review = {n for r in doubts if r["result"] not in ("replaced", "kept") for n in range(r["first"], r["last"] + 1)}
    review.update(i for i, w in enumerate(words)
                  if w.start is not None and (w.end - w.start) * 100 > render.LONGEST)
    if review:
        return Decision("publish", "minor_doubt", "Review the marked words if desired.", plan.visible,
                        tuple(sorted(review)))
    return Decision("publish", "verified", "Submit to the publisher for final checks.", plan.visible)
