"""Where a second hearing, which was given names, has other words at one of them. Each such place is a doubt for ``repair``.

The first hearing is the subtitle. The second one also writes names that nobody says, so nothing is taken from it but
what stands at a sent name *in place of* words that the first one heard. Nothing is added where the first heard nothing.
"""

from __future__ import annotations

import difflib
import unicodedata
from collections.abc import Iterable, Sequence

from .names import _bare, _tokens
from .recognition import Word
from .repair import CLOSERS, ENDS, Answer, Candidate, Doubt, Question, Unavailable

REASON = "a second hearing that was given names has a name here"
SMALL = frozenset(("the", "of", "and", "a"))  # parts of names that say nothing alone
REPLACED = 4  # words of the first hearing at most
LONGER = 1  # words more than it replaces at most


def _key(text: str) -> str:
    """A word for comparing two hearings: letters and digits, without case, accents or a possessive ending."""
    text = unicodedata.normalize("NFKC", _bare(text)).replace("’", "'").casefold().removesuffix("'s")
    return "".join(c for c in unicodedata.normalize("NFKD", text) if c.isalnum())


def _pieces(texts: Iterable[str]) -> set[str]:
    """The keys of the words, also of those behind a hyphen: a stammer or an ending can stand before or after a name."""
    return {_key(piece) for text in texts for piece in (text, *text.split("-"))}


def doubts(first: Sequence[Word], second: Sequence[Word], names: Iterable[str]) -> tuple[Doubt, ...]:
    """The doubts about the words of the ``first`` hearing. ``names`` are those that the second one was given.

    This is the rule of docs/benchmarks/2026-12-25-name-corrections.md. The words come without the marks around them,
    because ``repair`` keeps the marks of the first hearing."""
    parts = _pieces(part for name in names for part in name.split()) - SMALL - {""}
    a, b = _tokens(first), _tokens(second)
    out = []
    matcher = difflib.SequenceMatcher(None, [_key(t.text) for t in a], [_key(t.text) for t in b], autojunk=False)
    for kind, i, i_end, j, j_end in matcher.get_opcodes():
        heard, other = i_end - i, j_end - j
        if kind != "replace" or heard > REPLACED or other > heard + LONGER:
            continue
        # A name that the first one has too is right already. "O-Orrin" is a stammer and stays.
        if parts.isdisjoint(_pieces(t.text for t in b[j:j_end]) - _pieces(t.text for t in a[i:i_end])):
            continue
        if not any(_bare(t.text) for t in a[i:i_end]):  # only a mark, so a word would be added
            continue
        text = _bare(" ".join(t.text for t in b[j:j_end]))
        out.append(Doubt(a[i].first, a[i_end - 1].last, REASON, (Candidate(text, "hearing"),)))
    return tuple(out)


def _crosses(text: str) -> bool:
    """Whether a sentence ends before the last word."""
    return any(word.rstrip(CLOSERS).endswith(ENDS) for word in text.split()[:-1])


class Names:
    """A ``repair.Chooser`` without a model, for the doubts above.

    It takes the name if that adds no word and no sentence ends inside. Everything else stays open for a person, since
    a name says nothing about the words beside it."""

    name = "names of a second hearing 1"

    def choose(self, question: Question) -> Answer:
        options = question.candidates
        if len(options) != 1 or options[0].source != "hearing":
            raise Unavailable
        text = options[0].text
        if len(text.split()) > len(question.heard.split()) or _crosses(question.heard) or _crosses(text):
            raise Unavailable
        return Answer(0, "a sent name stands here, no word is added and no sentence ends inside")
