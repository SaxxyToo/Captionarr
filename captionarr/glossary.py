"""Which spelling of a name holds for an episode, where it comes from, and what a person should look at.

Several sources can spell one name. The class of the source decides first, and within a class the narrower scope. The
order is the one of PRODUCT.md. A personal choice stands above everything and is never mixed into the other spellings,
so taking it away shows what lies below it.

Only the personal choices are stored, with ``choose`` and ``reset``. They are private and never leave the database.
Nothing here changes dialogue: a known mishearing becomes a candidate for ``repair``, where it has to be chosen. Which
spellings are about the same name is for the caller to say.
"""

from __future__ import annotations

import time
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace

from .repair import Candidate, _storable
from .store import Store, _writing

CLASSES = (
    "personal", "approved_community", "official_dub_captions", "wiki_metadata", "official_localization",
    "translation_evidence", "suggestion",
)  # fmt: skip
SETTLED = CLASSES[:2]  # a person has decided, so what other sources say is no open question
# A suggestion waits for a person. A translation says what was meant and not what this dub says.
NEVER_PROPOSED = CLASSES[-2:]
AGREEING_EPISODES = 2  # of dub captions. A single mention is often a typing mistake
LONGEST = 120


@dataclass(frozen=True)
class Scope:
    """Where a spelling holds, or which episode is asked about. An episode names all that is known about it."""

    franchise: str | None = None
    series: str | None = None
    season: int | None = None
    community_slug: str | None = None

    def covers(self, episode: Scope) -> bool:
        mine = (self.franchise, self.series, self.season, self.community_slug)
        its = (episode.franchise, episode.series, episode.season, episode.community_slug)
        return all(a is None or a == b for a, b in zip(mine, its, strict=True))

    @property
    def narrowness(self) -> tuple[bool, bool]:
        """One show is narrower than a franchise, and a season is narrower than the same without one."""
        return self.series is not None or self.community_slug is not None, self.season is not None


@dataclass(frozen=True)
class Spelling:
    """What one source says about one name. ``name`` is the same for all spellings of it, and is never printed."""

    name: str = field(repr=False)
    text: str = field(repr=False)
    source: str  # one of CLASSES, but not "personal"
    scope: Scope
    accepted: tuple[str, ...] = field(default=(), repr=False)  # other right forms, left as they are
    misheard: tuple[str, ...] = field(default=(), repr=False)  # wrong forms, only ever proposed for repair
    episodes: frozenset[str] = field(default=frozenset(), repr=False)  # whose dub captions spell it so


@dataclass(frozen=True)
class Choice:
    """A personal spelling. It belongs to a ``name``, or to a ``term`` in the same scope that has no name yet."""

    text: str = field(repr=False)
    scope: Scope
    name: str | None = field(default=None, repr=False)
    term: str | None = field(default=None, repr=False)
    order: int = 0  # of two that are equally narrow, the higher one is newer and holds


@dataclass(frozen=True)
class Term:
    """The spelling of one name for one episode.

    ``flags`` say why a person should look: "conflict" (equal sources differ), "sources_differ" (a lower class differs),
    "unverified" (nothing but suggestions) and "entry_gone" (a personal choice whose name no source has any more)."""

    name: str | None = field(repr=False)
    text: str = field(repr=False)
    source: str
    scope: Scope
    inherited: str | None = field(repr=False)  # without the personal choices
    inherited_flags: tuple[str, ...]  # what a person should look at before taking them back
    choices: tuple[Choice, ...]  # the personal ones that hold here, the strongest first. ``reset`` takes them back
    others: tuple[Spelling, ...]  # every other spelling that holds here, the strongest first
    accepted: tuple[str, ...] = field(repr=False)
    misheard: tuple[str, ...] = field(repr=False)
    flags: tuple[str, ...]


def _plain(text) -> bool:
    return isinstance(text, str) and 0 < len(text) <= LONGEST and text == " ".join(text.split()) and _storable(text)


def _check(spellings: Iterable[Spelling], choices: Iterable[Choice]) -> None:
    """Never names the text, because a personal choice is private."""
    for s in spellings:
        if s.source not in CLASSES[1:]:
            raise ValueError("a spelling has an unknown source, or claims to be a personal choice")
        if (s.source == "official_dub_captions") != bool(s.episodes):
            raise ValueError("dub captions need the episodes that spell it so, and nothing else has them")
        if not s.name or not all(map(_plain, (s.text, *s.accepted, *s.misheard))):
            raise ValueError("a spelling has no name, or is not one short plain line")
    for c in choices:
        if (c.name is None) == (c.term is None) or not _plain(c.text) or not _plain(c.name or c.term):
            raise ValueError("a personal choice needs a name or a term, and one short plain line")
    for x in (*spellings, *choices):
        shows = [n for n in (x.scope.franchise, x.scope.series, x.scope.community_slug) if n is not None]
        if not shows or not all(map(_plain, shows)):
            raise ValueError("a scope needs a franchise or a show, as one short plain line")
        if x.scope.season is not None and (type(x.scope.season) is not int or not 0 <= x.scope.season < 10_000):
            raise ValueError("a season is a whole number")


def _today(name: str, successors: Mapping[str, str]) -> str:
    """The name that has taken the place of this one, however often it was replaced."""
    seen = {name}
    while name in successors:
        name = successors[name]
        if name in seen:
            raise ValueError("names replace each other in a circle")
        seen.add(name)
    return name


def _strength(s: Spelling) -> tuple:
    """Smaller is stronger. The text only makes the order the same every time, and says nothing about who is right."""
    show, season = s.scope.narrowness
    return CLASSES.index(s.source), not show, not season, -len(s.episodes), s.text


def _place(s: Spelling) -> tuple:
    return s.source, s.scope.narrowness


def resolve(
    spellings: Iterable[Spelling],
    choices: Iterable[Choice],
    episode: Scope,
    *,
    successors: Mapping[str, str] | None = None,
    withheld: Collection[str] = (),
) -> tuple[Term, ...]:
    """Every name that has a spelling for this episode.

    ``successors`` maps a replaced name to the one that replaced it, so a personal choice follows its name into a new
    release. ``withheld`` are episodes that will be scored: their captions count for nothing here."""
    spellings, choices, successors = list(spellings), list(choices), successors or {}
    _check(spellings, choices)
    held = [replace(s, name=_today(s.name, successors), episodes=s.episodes - set(withheld)) for s in spellings]
    held = [s for s, was in zip(held, spellings, strict=True) if s.episodes or not was.episodes]
    held = [replace(s, source="suggestion") if 0 < len(s.episodes) < AGREEING_EPISODES else s for s in held]
    known: dict[str | None, list[Spelling]] = {}
    for s in held:
        known.setdefault(s.name, []).append(s)
    own: dict[tuple, list[Choice]] = {}
    for c in choices:
        if not c.scope.covers(episode):
            continue
        if c.name is not None:
            key = (_today(c.name, successors), None)
        else:
            same = {s.name for s in held if s.text == c.term and s.scope == c.scope}
            # Two names spelled alike cannot be told apart by the term, so the choice stands for itself.
            key = (same.pop(), None) if len(same) == 1 else (None, (c.scope, c.term))
        own.setdefault(key, []).append(c)
    out = []
    for key in {**{(name, None): None for name in known}, **dict.fromkeys(own)}:
        here = sorted((s for s in known.get(key[0], ()) if s.scope.covers(episode)), key=_strength)
        mine = sorted(own.get(key, ()), key=lambda c: (*(not n for n in c.scope.narrowness), -c.order, c.text))
        if mine or here:
            out.append(_term(key[0], mine, here, gone=key[0] is not None and key[0] not in known))
    return tuple(sorted(out, key=lambda t: (t.name is None, t.name or "", t.text)))


def _flags(ranked: list[Spelling]) -> list[str]:
    if not ranked:
        return []
    first, *others = ranked
    flags = []
    if any(_place(s) == _place(first) and s.text != first.text for s in others):
        flags.append("conflict")
    if first.source not in SETTLED and any(
        s.source not in (first.source, "suggestion") and s.text != first.text for s in others
    ):
        flags.append("sources_differ")
    if first.source == "suggestion":
        flags.append("unverified")
    return flags


def _term(name: str | None, mine: list[Choice], here: list[Spelling], *, gone: bool) -> Term:
    # An older choice says nothing any more where a newer one is as narrow. Without an order both still count.
    newest = {}
    for c in mine:
        newest.setdefault(c.scope.narrowness, c.order)
    personal = [
        Spelling(name or "", c.text, "personal", c.scope) for c in mine if c.order == newest[c.scope.narrowness]
    ]
    ranked = [*personal, *here]
    first, *others = ranked
    flags = _flags(ranked)
    if gone:
        flags.append("entry_gone")
    sure = [s for s in ranked if s.source not in NEVER_PROPOSED]
    accepted = dict.fromkeys(a for s in sure for a in s.accepted if a != first.text)
    wrong = dict.fromkeys(m for s in sure for m in (*s.misheard, s.text) if m != first.text and m not in accepted)
    inherited = here[0].text if here and here[0].source != "suggestion" else None
    return Term(
        name, first.text, first.source, first.scope, inherited, tuple(_flags(here)), tuple(mine), tuple(others),
        tuple(accepted), tuple(wrong), tuple(flags),
    )  # fmt: skip


def candidates(terms: Iterable[Term], heard: str) -> tuple[Candidate, ...]:
    """What these heard words could be instead, for ``repair`` to choose from. Nothing is replaced here.

    A right form of any name stays as it is, also if it is a known mishearing of another one."""
    usable = [t for t in terms if t.source not in NEVER_PROPOSED]
    if any(heard == t.text or heard in t.accepted for t in usable):
        return ()
    return tuple(dict.fromkeys(Candidate(t.text, "glossary") for t in usable if heard in t.misheard))


# --- personal choices -------------------------------------------------------------------------------------------------

KEY = "name, term, franchise, series, season, community_slug"


def _key(c: Choice) -> tuple:
    return c.name, c.term, c.scope.franchise, c.scope.series, c.scope.season, c.scope.community_slug


def choices(store: Store) -> list[Choice]:
    """All personal choices that count now, the oldest first."""
    rows = store._all(
        "SELECT * FROM spelling_choice WHERE text IS NOT NULL"
        f" AND id IN (SELECT max(id) FROM spelling_choice GROUP BY {KEY}) ORDER BY id"
    )
    scopes = [Scope(r["franchise"], r["series"], r["season"], r["community_slug"]) for r in rows]
    return [Choice(r["text"], s, r["name"], r["term"], r["id"]) for r, s in zip(rows, scopes, strict=True)]


def _record(store: Store, choice: Choice, text: str | None) -> None:
    store._add(
        f"INSERT INTO spelling_choice ({KEY}, text, created) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        *(*_key(choice), text, time.time()),
    )


def choose(store: Store, choice: Choice) -> None:
    """From now on this is the personal spelling of its name or term in its scope. Any older one there gives way."""
    _check((), (choice,))
    with _writing(store.db):
        _record(store, choice, choice.text)


def reset(store: Store, taken_back: Iterable[Choice]) -> int:
    """Takes these choices back, such as ``Term.choices``, and says how many there were. The inherited spelling
    holds again, not an older choice. One that was changed since it was read stays, because nobody has seen it."""
    taken_back = list(taken_back)
    with _writing(store.db):
        now = {(_key(c), c.order) for c in choices(store)}
        found = [c for c in dict.fromkeys(taken_back) if (_key(c), c.order) in now]
        for c in found:
            _record(store, c, None)
    return len(found)
