"""The least work one episode needs for a request, and why. It only reads: nothing is started, written or spent.

:func:`plan` is the decision table of ``docs/PLANNER.md``, over frozen values. :func:`explain` fills in what the store
knows about the video, so that callers pass tracks and never compare cuts or performances themselves.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass

from .store import Store


@dataclass(frozen=True)
class Revision:
    cut: str
    performance: str
    recognition: str
    transcript: str
    correction: str
    render: str

    def __post_init__(self):
        if not all(
            (
                self.cut,
                self.performance,
                self.recognition,
                self.transcript,
                self.correction,
                self.render,
            )
        ):
            raise ValueError("incomplete revision")

    @property
    def source(self):
        return self.cut, self.performance


@dataclass(frozen=True)
class Delivery:
    revision: Revision
    digest: str
    generation: int

    def __post_init__(self):
        if not self.digest or self.generation < 1:
            raise ValueError("incomplete delivery")


@dataclass(frozen=True)
class Request:
    locator: str
    desired: Revision | None
    published: Delivery | None
    installed: str | None
    generation: int
    saved_render: str | None
    words_available: bool
    corrections_available: bool
    intent: str = "ensure"
    readable: bool = True
    owned: bool = True
    pending: bool = False
    source_state: str = "complete"
    ready: str = "nothing"  # finished and verified for ``desired``, not delivered: "nothing", "words" or "text"


@dataclass(frozen=True)
class Decision:
    work: str
    reason: str
    visible: str
    cost: str
    score_eligible: bool = False
    notes: tuple[str, ...] = ()


def deliverable(revision: Revision) -> tuple[str, ...]:
    """The revision stages that change the subtitle. Recognition identity alone does not."""
    return (
        revision.cut,
        revision.performance,
        revision.transcript,
        revision.correction,
        revision.render,
    )


def visibility(req: Request) -> str:
    """What is verified at the destination now, independent of a future action."""
    if not req.readable or not req.owned:
        return "unknown"
    previous = req.published
    if previous and previous.generation != req.generation:
        return "unknown"
    if req.installed is None:
        return "nothing"
    if not previous or req.installed != previous.digest:
        return "unknown"
    if req.desired is None:
        return "unknown"
    if previous.revision.source != req.desired.source:
        return "incompatible"
    if req.pending or deliverable(previous.revision) != deliverable(req.desired):
        return "previous"
    return "current"


def _unfinished(req: Request, reason: str, visible: str, notes: tuple[str, ...] = ()) -> Decision:
    """The first step that is not done yet towards a revision that was never delivered."""
    if req.ready == "nothing" or req.intent == "fresh":
        return Decision("decode", reason, visible, "unknown")
    if req.ready == "words" or req.intent == "rebuild":
        return Decision("correct", reason, visible, "unknown", notes=notes)
    return Decision("render", reason, visible, "local", notes=notes)


def plan(req: Request) -> Decision:
    """Return only the next necessary step. Re-evaluate before any eventual publication."""
    if req.intent not in ("ensure", "rebuild", "fresh"):
        raise ValueError("unknown intent")
    if req.generation < 0:
        raise ValueError("invalid generation")
    if req.source_state not in ("complete", "incomplete_video", "no_english_audio", "no_audio"):
        raise ValueError("unknown source state")
    if req.ready not in ("nothing", "words", "text"):
        raise ValueError("unknown finished work")
    visible = visibility(req)
    old, want = req.published, req.desired

    # Recovery means inspect the existing attempt, never permission to finish a write,
    # even when ownership or readability is uncertain.
    if req.pending:
        return Decision("recover", "interrupted", visible, "local")
    if req.source_state == "incomplete_video":
        return Decision("wait", "incomplete_video", visible, "none")
    if req.source_state == "no_english_audio":
        return Decision("hold", "no_english_audio", visible, "none")
    if req.source_state == "no_audio":
        return Decision("hold", "no_audio", visible, "none")
    if want is None:
        return Decision("verify", "source_unknown", visible, "none")
    if old and old.generation != req.generation:
        return Decision("verify", "superseded", visible, "none")
    if not req.readable:
        return Decision("verify", "unverifiable", visible, "none")
    if not req.owned:
        return Decision("hold", "not_owned", visible, "none")
    if old is None:
        if req.installed is not None:
            return Decision("hold", "origin_unknown", visible, "none")
        if req.generation != 0:
            return Decision("verify", "history_missing", visible, "none")
        return _unfinished(req, "new", visible)
    if req.installed is not None and req.installed != old.digest:
        return Decision("hold", "changed_outside", visible, "none")

    have = old.revision
    if have.source != want.source:
        return _unfinished(req, "source_changed", visible)
    if req.intent == "fresh":
        return Decision("decode", "fresh_requested", visible, "unknown")

    # What is finished for the wanted revision is available too, so a caller need not keep the fields in step.
    words = req.words_available or req.ready != "nothing"
    corrections = req.corrections_available or req.ready == "text"
    notes = []
    if have.recognition != want.recognition:
        notes.append("recognition_update_available")
    if not words:
        notes.append("words_cache_missing")
    notes = tuple(notes)

    if (
        req.intent == "ensure"
        and deliverable(have) == deliverable(want)
        and req.installed is None
        and req.saved_render == old.digest
    ):
        return Decision("restore", "missing", visible, "local", notes=notes)
    if have.transcript != want.transcript:
        return _unfinished(req, "words_missing" if req.ready == "nothing" else "words_changed", visible, notes)
    if req.intent == "rebuild" or have.correction != want.correction:
        if req.ready == "text" and req.intent != "rebuild":
            return Decision("render", "text_changed", visible, "local", notes=notes)
        if not words:
            return Decision("decode", "words_missing", visible, "unknown")
        reason = "rebuild" if req.intent == "rebuild" else "text_changed"
        return Decision("correct", reason, visible, "unknown", notes=notes)
    if have.render != want.render or req.installed is None:
        if not corrections:
            if not words:
                return Decision("decode", "words_missing", visible, "unknown")
            return Decision("correct", "corrections_missing", visible, "unknown", notes=notes)
        reason = "layout_changed" if have.render != want.render else "render_unavailable"
        return Decision("render", reason, visible, "local", notes=notes)
    return Decision("skip", "current", visible, "none", notes=notes)


@dataclass(frozen=True)
class Track:
    """One audio stream of one source, as the store numbers them."""

    source: int
    position: int


@dataclass(frozen=True)
class Stages:
    """What a subtitle was made with after the source, or should be."""

    recognition: str
    transcript: str
    correction: str
    render: str


@dataclass(frozen=True)
class Published:
    track: Track
    stages: Stages
    digest: str
    generation: int


def explain(
    store: Store, track: Track | None, wanted: Stages, published: Published | None = None, **observed
) -> Decision:
    """:func:`plan` for the audio stream ``track``, or for a video that is not identified if it is ``None``.

    ``observed`` holds the remaining fields of :class:`Request`. Adds one reason, ``performance_unknown``: whether this
    is the dub the subtitle was made from needs an answer first."""
    with store.reading():
        cut = {t: str(store.cut_of(t.source)) for t in (track, published and published.track) if t}
        match = (
            store.fits(*dataclasses.astuple(published.track), *dataclasses.astuple(track))
            if track and published
            else None
        )
    if match == "same":  # the picture may be encoded again, the sound and its times are not
        cut[track] = cut[published.track]

    def revision(of: Track, stages: Stages, performance: str) -> Revision:
        return Revision(cut[of], performance, *dataclasses.astuple(stages))

    old = None
    if published:
        old = Delivery(revision(published.track, published.stages, "published"), published.digest, published.generation)
    desired = None
    if track and match != "unknown":
        desired = revision(track, wanted, "published" if match == "same" else "another")
    decision = plan(Request(desired=desired, published=old, **observed))
    if match != "unknown" or decision.reason != "source_unknown":
        return decision
    if observed.get("intent") == "fresh":  # new speech is right whichever dub it turns out to be
        same = plan(Request(desired=revision(track, wanted, "published"), published=old, **observed))
        return dataclasses.replace(same, visible=decision.visible)
    return dataclasses.replace(decision, reason="performance_unknown")
