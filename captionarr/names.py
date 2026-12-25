"""Which names of a glossary are in a transcript, where one may have been misheard, and which names nobody knows yet.

It only reads: no word changes here. A known mishearing becomes a ``Doubt`` for ``repair``, where a chooser decides, and
an unknown name is listed for a person. Everything it needs is given to it, so the same words and terms always give the
same answer, without a network.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from .glossary import NEVER_PROPOSED, Term
from .recognition import Word, joined
from .repair import Candidate, Doubt, _ends

REASON = "these words are a known mishearing of a name"
APOSTROPHES = "'’"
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
            out[-1] = _Token(out[-1].first, n, out[-1].text + word.text.strip())
        elif word.text.strip():
            out.append(_Token(n, n, word.text.strip()))
    return out


def _bare(text: str) -> str:
    """Without the marks around it. ``repair`` puts them back."""
    inner = [n for n, c in enumerate(text) if c.isalnum()]
    return text[inner[0] : inner[-1] + 1] if inner else ""


def _key(text: str) -> str:
    return unicodedata.normalize("NFC", _bare(text)).replace("’", "'").casefold()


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

    def look(self, heard: str) -> tuple[list[int], dict[int, str]]:
        """The terms that are spelled right here, or else what it could be instead.

        A small letter does not match a form with a capital: an orange is a fruit, also if "Orange" is a mishearing."""
        forms = _forms(_bare(heard))
        right = [n for form, _ in forms for n, own in self.right.get(_key(form), ()) if _fits(form, own)]
        if any(n in self.sure for n in right):
            return right, {}
        for form, ending in forms:
            wrong = [n for n, own in self.wrong.get(_key(form), ()) if _fits(form, own)]
            if ending == "s":
                wrong = [n for n in wrong if not self.texts[n].casefold().endswith(HISSING)]
            if wrong:
                return [], {n: self.texts[n] + ending for n in wrong}
        return right, {}


def select(terms: Iterable[Term], words: Sequence[Word]) -> Selection:
    """Looks for the terms that ``glossary.resolve`` gave for this episode in the words that were heard.

    The longest match counts, so a part of a longer name is not taken for another one. What is spelled right for any
    name is left alone, also if it is a known mishearing of another. Capitals alone never make a doubt."""
    terms, tokens = list(terms), _tokens(words)
    glossary = _Glossary(terms)
    heard: dict[int, list[Place]] = {}
    doubted: dict[int, list[Place]] = {}
    doubts, rest, at = [], [], 0
    while at < len(tokens):
        for size in range(min(glossary.longest, len(tokens) - at), 0, -1):
            part = tokens[at : at + size]
            right, instead = glossary.look(" ".join(t.text for t in part))
            if right or instead:
                break
        else:
            rest.append(at)
            at += 1
            continue
        place = part[0].first, part[-1].last
        for n in dict.fromkeys(right):
            heard.setdefault(n, []).append(place)
        for n in instead:
            doubted.setdefault(n, []).append(place)
        if instead:
            options = tuple(Candidate(text, "glossary") for text in dict.fromkeys(instead.values()))
            doubts.append(Doubt(*place, REASON, options))
        at += size
    found = [
        Found(t, tuple(heard.get(n, ())), tuple(doubted.get(n, ())))
        for n, t in enumerate(terms) if n in heard or n in doubted
    ]  # fmt: skip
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
        before = tokens[at - 1].text
        if runs and runs[-1][-1] == at - 1 and before[-1:].isalnum() and tokens[at].text[:1].isalnum():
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
