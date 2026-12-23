"""C05 reference decisions for synthetic snapshots only. No production planner or worker."""

from dataclasses import dataclass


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


@dataclass(frozen=True)
class Decision:
    work: str
    reason: str
    visible: str
    cost: str
    score_eligible: bool = False


def visibility(req: Request) -> str:
    """What is verified at the destination now, independent of a future action."""
    if not req.readable or not req.owned or req.desired is None:
        return "unknown"
    previous = req.published
    if previous and previous.generation != req.generation:
        return "unknown"
    if req.installed is None:
        return "nothing"
    if not previous or req.installed != previous.digest:
        return "unknown"
    if previous.revision.source != req.desired.source:
        return "incompatible"
    if req.pending or previous.revision != req.desired or not req.words_available:
        return "previous"
    return "current"


def plan(req: Request) -> Decision:
    """Return only the next necessary step. Re-evaluate before any eventual publication."""
    if req.intent not in ("ensure", "rebuild", "fresh"):
        raise ValueError("unknown intent")
    visible = visibility(req)
    old, want = req.published, req.desired

    # Recovery means inspect the existing attempt, never permission to finish a write.
    if req.pending:
        return Decision("recover", "interrupted", visible, "local")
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
        return Decision("decode", "new", visible, "unknown")
    if req.installed is not None and req.installed != old.digest:
        return Decision("hold", "changed_outside", visible, "none")

    have = old.revision
    if have.source != want.source:
        return Decision("decode", "source_changed", visible, "unknown")
    if req.intent == "fresh":
        return Decision("decode", "fresh_requested", visible, "unknown")
    if (
        req.intent == "ensure"
        and have == want
        and req.installed is None
        and req.saved_render == old.digest
    ):
        return Decision("restore", "missing", visible, "local")
    if have.recognition != want.recognition:
        return Decision("decode", "recognition_changed", visible, "unknown")
    if not req.words_available or have.transcript != want.transcript:
        return Decision("decode", "words_missing", visible, "unknown")
    if req.intent == "rebuild":
        return Decision("correct", "rebuild", visible, "unknown")
    if have.correction != want.correction:
        return Decision("correct", "text_changed", visible, "unknown")
    if have.render != want.render or req.installed is None:
        if not req.corrections_available:
            return Decision("correct", "corrections_missing", visible, "unknown")
        reason = "layout_changed" if have.render != want.render else "render_unavailable"
        return Decision("render", reason, visible, "local")
    return Decision("skip", "current", visible, "none")
