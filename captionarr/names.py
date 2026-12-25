"""Which names of a glossary are in a transcript, where one may have been misheard, and which names nobody knows yet.
And, from a translation, which names a second hearing is given.

It only reads: no word changes here. A known mishearing becomes a ``Doubt`` for ``repair``, where a chooser decides, and
an unknown name is listed for a person. Everything it needs is given to it, so the same words and terms always give the
same answer, without a network.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from functools import partial

from .glossary import NEVER_PROPOSED, Term
from .recognition import Word, joined
from .repair import Candidate, Doubt, _ends, _inside

REASON = "these words are a known mishearing of a name"
APOSTROPHES = "'’"
SMALL = frozenset(("the", "of", "and", "a"))  # parts of names that say nothing alone
LEAST_LETTERS = 3  # of a part of a name that is sent alone
HISSING = ("s", "x", "z", "ch", "sh")  # the plural of such a name is not made with a bare s
Place = tuple[int, int]  # the first and the last word, both included


@dataclass(frozen=True)
class Found:
    """A term of this episode, with its source and its flags, and where it is."""

    term: Term
    heard: tuple[Place, ...]  # spelled right, or in another accepted form
    doubted: tuple[Place, ...]  # where it is a candidate


@dataclass(frozen=True)
class Unknown:
    """What looks like a name and is in no source. It stays as heard until a person has looked."""

    text: str = field(repr=False)
    places: tuple[Place, ...]


@dataclass(frozen=True)
class Selection:
    found: tuple[Found, ...]  # in the order of the given terms. Those that are not in the words are left out
    doubts: tuple[Doubt, ...]  # for ``repair.settle``
    unknown: tuple[Unknown, ...]  # the most frequent first


@dataclass(frozen=True)
class _Token:
    """What is shown as one word. The recogniser may have given it in pieces."""

    first: int
    last: int
    text: str = field(repr=False)


def _tokens(words: Sequence[Word]) -> list[_Token]:
    out: list[_Token] = []
    for n, (word, joins) in enumerate(zip(words, joined(words), strict=True)):
        if joins:
            out[-1] = _Token(out[-1].first, n, out[-1].text + _one(word.text.strip()))
        elif word.text.strip():
            out.append(_Token(n, n, _one(word.text.strip())))
    return out


def _one(text: str) -> str:
    """A letter and its accent as one sign where there is one, so that both ways of writing it are the same."""
    return unicodedata.normalize("NFC", text)


def _bare(text: str) -> str:
    """Without the marks around it. ``repair`` puts them back."""
    return _inside(text)[1]


def _key(text: str) -> str:
    return _bare(_one(text)).replace("’", "'").casefold()


def _forms(text: str) -> list[tuple[str, str]]:
    """The heard words as they are, and without the ending of a possessive or a plural. With the ending."""
    out = [(text, "")]
    if text[-1:] in "sS" and text[-2:-1] and text[-2] in APOSTROPHES:
        out.append((text[:-2], text[-2:]))
    elif text.endswith("s") and text[:1].isupper() and not text[:-1].casefold().endswith(HISSING):
        out.append((text[:-1], "s"))
    return out


def _capital(text: str) -> bool:
    return text[:1].isupper()


def _fits(heard: str, form: str) -> bool:
    return _capital(heard) or not _capital(_bare(form))


class _Glossary:
    def __init__(self, terms: Sequence[Term]):
        self.right: dict[str, list[tuple[int, str]]] = {}  # the place of the term, and the form as it is spelled
        self.wrong: dict[str, list[tuple[int, str]]] = {}
        self.texts = [t.text for t in terms]
        self.sure = {n for n, t in enumerate(terms) if t.source not in NEVER_PROPOSED}
        for n, t in enumerate(terms):
            for form in (t.text, *t.accepted):
                if _key(form):
                    self.right.setdefault(_key(form), []).append((n, form))
            for form in t.misheard if n in self.sure else ():
                if _key(form):
                    self.wrong.setdefault(_key(form), []).append((n, form))
        self.longest = max((len(k.split()) for k in (*self.right, *self.wrong)), default=0)

    def spelled(self, heard: str, *, sure: bool) -> list[int]:
        """The terms that are spelled right here, either the sure ones or the suggestions.

        A small letter does not match a form with a capital, here and below: an orange is a fruit, also if "Orange" is
        a mishearing."""
        for form, _ in _forms(heard):  # the words as they are go before the plural of another name
            found = [n for n, own in self.right.get(_key(form), ()) if _fits(form, own) and (n in self.sure) == sure]
            if found:
                return list(dict.fromkeys(found))
        return []

    def instead(self, heard: str) -> dict[int, str]:
        """What these words could be instead, by term."""
        for form, ending in _forms(heard):
            wrong = [n for n, own in self.wrong.get(_key(form), ()) if _fits(form, own)]
            if ending == "s":
                wrong = [n for n in wrong if not self.texts[n].casefold().endswith(HISSING)]
            if wrong:
                return {n: self.texts[n] + ending for n in wrong}
        return {}


def _matches(tokens: list[_Token], free: list[bool], longest: int, look: Callable):
    """What ``look`` finds in the free tokens, the longest first at each place. They are not free any more."""
    solid = [bool(_bare(t.text)) for t in tokens]  # a mark that stands alone never begins or ends a name
    at = 0
    while at < len(tokens):
        for size in range(min(longest, len(tokens) - at), 0, -1):
            end = at + size
            if not (solid[at] and solid[end - 1] and all(free[at:end])):
                continue
            if answer := look(_bare(" ".join(t.text for t in tokens[at:end]))):
                free[at:end] = [False] * size
                yield (tokens[at].first, tokens[end - 1].last), answer
                break
        else:
            size = 1
        at += size


def select(terms: Iterable[Term], words: Sequence[Word]) -> Selection:
    """Looks for the terms that ``glossary.resolve`` gave for this episode in the words that were heard.

    First come the names that are spelled right. They are left alone, so no doubt can hold a part of one, also not a
    longer known mishearing. Then come the doubts, and last the suggestions. The longest match counts each time.
    Capitals alone never make a doubt."""
    terms, tokens = list(terms), _tokens(words)
    glossary, free = _Glossary(terms), [True] * len(tokens)
    heard: dict[int, list[Place]] = {}
    doubted: dict[int, list[Place]] = {}
    doubts = []
    for place, right in _matches(tokens, free, glossary.longest, partial(glossary.spelled, sure=True)):
        for n in right:
            heard.setdefault(n, []).append(place)
    for place, instead in _matches(tokens, free, glossary.longest, glossary.instead):
        for n in instead:
            doubted.setdefault(n, []).append(place)
        options = tuple(Candidate(text, "glossary") for text in dict.fromkeys(instead.values()))
        doubts.append(Doubt(*place, REASON, options))
    for place, right in _matches(tokens, free, glossary.longest, partial(glossary.spelled, sure=False)):
        for n in right:
            heard.setdefault(n, []).append(place)
    found = [
        Found(t, tuple(heard.get(n, ())), tuple(doubted.get(n, ())))
        for n, t in enumerate(terms) if n in heard or n in doubted
    ]  # fmt: skip
    rest = [n for n, still in enumerate(free) if still]
    return Selection(tuple(found), tuple(doubts), _unknown(words, tokens, rest))


def _unknown(words: Sequence[Word], tokens: list[_Token], rest: list[int]) -> tuple[Unknown, ...]:
    """Words with a capital inside a sentence that are never written small. Neighbours belong together."""
    small = {_key(_forms(_bare(t.text))[-1][0]) for t in tokens if not _capital(_bare(t.text))}
    runs: list[list[int]] = []
    for at in rest:
        text = _bare(tokens[at].text)
        starts = at == 0 or _ends(words[tokens[at - 1].last])
        if starts or not _capital(text) or text == "I" or text[:2] in ("I'", "I’"):
            continue
        if _key(_forms(text)[-1][0]) in small or _key(text) in small:
            continue
        after, before = _inside(tokens[at - 1].text)[2], _inside(tokens[at].text)[0]
        if runs and runs[-1][-1] == at - 1 and not after and not before:
            runs[-1].append(at)
        else:
            runs.append([at])
    out: dict[str, tuple[str, list[Place]]] = {}
    for run in runs:
        text = _bare(" ".join(tokens[n].text for n in run))
        if text[-1:] in "sS" and text[-2:-1] and text[-2] in APOSTROPHES:
            text = text[:-2]
        out.setdefault(_key(text), (text, []))[1].append((tokens[run[0]].first, tokens[run[-1]].last))
    listed = [Unknown(text, tuple(places)) for text, places in out.values()]
    return tuple(sorted(listed, key=lambda u: (-len(u.places), u.places)))


# --- the names that a second hearing is given -------------------------------------------------------------------------


@dataclass(frozen=True)
class Sent:
    """A spelling for ``Whisper(names=...)``, the terms it comes from with their sources, and how often it is meant."""

    text: str = field(repr=False)
    terms: tuple[Term, ...]
    times: int


@dataclass(frozen=True)
class Hint:
    names: tuple[Sent, ...]  # the most frequent of the show first, because a long list is cut at its end
    common: tuple[str, ...] = field(repr=False)  # not sent, because a translation has the word written small too


def _apart(text: str) -> str:
    """With hyphens and dashes as spaces, so that a name is found before a form of address."""
    return " ".join(re.sub("[-\u2010-\u2015]", " ", _one(text)).split())


def hint(terms: Iterable[Term], lines: Iterable[str], others: Iterable[str] = ()) -> Hint:
    """The names that occur in an episode, as its translation tells, in the spelling that holds for the dub.

    ``terms`` are from ``glossary.resolve`` and ``lines`` are what a viewer of the translation reads. It says who is in
    the episode and never how a name is spelled: a name that rests on a translation or a suggestion alone is not sent.
    A part of a name that stands alone, such as a first name, is sent alone. Without a translation nothing is sent.

    ``others`` are the lines of translations of the show's other episodes, and never captions of the dub. They bring no
    name into this episode. They tell which words are ordinary ones too, and which names are frequent in the show."""
    terms = [t for t in terms if t.source not in NEVER_PROPOSED]
    known: dict[str, list[tuple[int, str, str, int]]] = {}  # by what a line can have: rank, form, what to send, term

    def know(rank: int, form: str, send: str, n: int) -> None:
        if key := _key(_apart(form)):
            known.setdefault(key, []).append((rank, _bare(_apart(form)), send, n))

    for n, t in enumerate(terms):
        for form in (t.text, *t.accepted):
            know(0, form, form, n)
            parts = [_bare(part) for part in _apart(form).split()]
            for part in parts if len(parts) > 1 else ():
                if len(part) >= LEAST_LETTERS and _capital(part) and _key(part) not in SMALL:
                    know(2, part, part, n)
        for other in t.others:  # another source spells it so, perhaps also this translation
            if other.source != "suggestion":
                know(1, other.text, t.text, n)

    here, elsewhere = (
        [[_Token(n, n, w) for n, w in enumerate(_apart(line).split())] for line in given] for given in (lines, others)
    )
    bare = [_bare(t.text) for row in (*here, *elsewhere) for t in row]
    small = {_key(form) for text in bare if text and not _capital(text) for form, _ in _forms(text)}
    longest = max((len(key.split()) for key in known), default=0)

    def look(heard: str) -> tuple[str, dict[str, set[int]]] | None:
        for form, _ in _forms(heard):
            # Every word needs its capital: "Hope reed" is not "Hope Reed".
            fits = [x for x in known.get(_key(form), ()) if all(map(_fits, form.split(), x[1].split()))]
            if fits:
                best, sent = min(fits)[0], {}
                for rank, _, text, n in fits:
                    if rank == best:  # a whole name goes before another source's form, and that before a part
                        sent.setdefault(text, set()).add(n)
                return _key(form), sent
        return None

    times: Counter[str] = Counter()
    show: Counter[str] = Counter()
    whose: dict[str, set[int]] = {}
    common = set()
    for rows, count in ((here, times), (elsewhere, show)):
        for row in rows:
            for _, (key, sent) in _matches(row, [True] * len(row), longest, look):
                for text, of in sent.items():
                    if key not in small and _key(text) not in small:
                        count[text] += 1
                        if count is times:
                            whose.setdefault(text, set()).update(of)
                    elif count is times:
                        common.add(text)
    show += times
    order = sorted(times, key=lambda text: (-show[text], text))
    names = tuple(Sent(text, tuple(terms[n] for n in sorted(whose[text])), times[text]) for text in order)
    return Hint(names, tuple(sorted(common)))
