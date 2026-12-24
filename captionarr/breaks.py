"""Where one subtitle ends and the next begins, and where a subtitle breaks into two lines.

Every place between two words gets a score. Above zero, official dub captions mostly start a new subtitle at such a
place; below zero, they mostly go on. :func:`choose` takes the breaks with the best total among all that fit.

Ported from DubTitlerr commit 68154488 (GPL-3.0, same owner): ``breaks.py`` and its fitted weights, and the line
breaking of ``reflow.py``, shortened. The weights were fitted on official dub captions of 11 development shows, so a
score on those shows is a development result. They hold no words from any caption, only how much each fact counts.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

ENDS = ".!?…"
STUB = 2  # a subtitle of so few words that stops in mid-sentence ...
STUB_COST = 3.0  # ... costs this much, because captions show 1 in 1,000

_CLOSERS = "\"'”’)]}*"
_EDGE = ".,!?…;:\"'“”‘’()[]{}—–-"
_TITLES = frozenset("mr mrs ms dr prof sir lady lord miss".split())
_JOINING = frozenset(
    "and but or nor so because if when while although though since unless until whereas whether".split()
)
_QUESTION = frozenset("that who which what where how why".split())
_PRONOUNS = frozenset("i you he she it we they".split())
_PREPOSITIONS = frozenset(
    "in on at to for from with of by about into over under after before than as like through without between".split()
)
_DETERMINERS = frozenset(
    "a an the this that these those my your his her its our their some any no every each both all".split()
)
_AUXILIARIES = frozenset(
    "am is are was were be been being have has had do does did will would shall should can could may might must".split()
)
_BOUND = _DETERMINERS | _AUXILIARIES | _PRONOUNS | _PREPOSITIONS | _JOINING | _TITLES | {"not", "never"}

# Fitted by tools/gold/fit_breaks.py of DubTitlerr on 128,008 places; do not edit by hand.
WEIGHTS = {
    "always": -7.142,
    "after a determiner": -1.488,
    "after a joining word": -2.252,
    "after a preposition": -1.683,
    "after a pronoun": -0.759,
    "before a joining word": 1.396,
    "before a preposition": 1.094,
    "before a pronoun": 0.412,
    "before a question word": 1.287,
    "comma": -0.905,
    "comma: pause to 0.3": 1.472,
    "comma: pause to 0.8": 0.536,
    "comma: pause to 2": -0.775,
    "comma: shorter side to 12": 2.549,
    "comma: shorter side to 40": 3.072,
    "comma: together over 84": -0.972,
    "comma: together to 160": -0.69,
    "comma: together to 42": 2.212,
    "comma: together to 84": 1.476,
    "inside": -3.527,
    "inside: dash or colon": 0.895,
    "inside: pause to 0.3": 1.714,
    "inside: pause to 0.8": 3.042,
    "inside: pause to 2": -0.036,
    "inside: shorter side to 12": 2.689,
    "inside: shorter side to 40": 2.231,
    "inside: together over 84": -0.799,
    "inside: together to 160": -0.328,
    "inside: together to 42": 2.614,
    "inside: together to 84": 1.518,
    "sentence end": 4.432,
    "sentence end: !": 1.49,
    "sentence end: .": 1.015,
    "sentence end: ?": 1.691,
    "sentence end: one word after": 0.78,
    "sentence end: one word before": -1.08,
    "sentence end: pause to 0.3": -0.045,
    "sentence end: pause to 0.8": 1.215,
    "sentence end: pause to 2": 2.521,
    "sentence end: shorter side to 12": -0.032,
    "sentence end: shorter side to 40": 2.025,
    "sentence end: together over 84": -0.747,
    "sentence end: together to 160": 0.382,
    "sentence end: together to 42": 2.194,
    "sentence end: together to 84": 1.549,
    "sentence end: …": 0.237,
}


def _bare(word: str) -> str:
    return word.strip(_EDGE).lower()


def ends_sentence(word: str) -> bool:
    """A final mark closes a sentence, but the period of "Mr." does not."""
    return word.rstrip(_CLOSERS)[-1:] in tuple(ENDS) and _bare(word) not in _TITLES


def _ramp(x: float, low: float, high: float) -> float:
    return min(1.0, max(0.0, (x - low) / (high - low)))


def _facts(before, after, pause, left, right, words_left, words_right) -> dict[str, float]:
    """``left`` and ``right`` are the lengths of the two sentences, or of the two parts of one sentence."""
    end = ends_sentence(before)
    last = before.rstrip(_CLOSERS)[-1:]
    mark = "" if last.isalnum() else last
    both, short = left + 1 + right, min(left, right)
    kind = "sentence end" if end else "comma" if mark == "," else "inside"
    shape = {
        "pause to 0.3": _ramp(pause, 0, 0.3),
        "pause to 0.8": _ramp(pause, 0.3, 0.8),
        "pause to 2": _ramp(pause, 0.8, 2),
        "together to 42": _ramp(both, 0, 42),
        "together to 84": _ramp(both, 42, 84),
        "together over 84": float(both > 84),
        "together to 160": _ramp(both, 84, 160),
        "shorter side to 12": _ramp(short, 0, 12),
        "shorter side to 40": _ramp(short, 12, 40),
    }
    facts = {kind: 1.0, **{f"{kind}: {name}": value for name, value in shape.items()}}
    if end:
        facts[f"sentence end: {mark}"] = 1.0
        facts["sentence end: one word before"] = float(words_left == 1)
        facts["sentence end: one word after"] = float(words_right == 1)
        return facts
    a, b = _bare(before), _bare(after)
    facts["inside: dash or colon"] = float(mark != "" and mark in "—–-:;")
    for name, group in (("joining word", _JOINING), ("preposition", _PREPOSITIONS), ("pronoun", _PRONOUNS)):
        facts[f"after a {name}"], facts[f"before a {name}"] = float(a in group), float(b in group)
    facts["after a determiner"], facts["before a question word"] = float(a in _DETERMINERS), float(b in _QUESTION)
    return facts


def scores(words: Sequence[str], times: Sequence[tuple[float, float]]) -> list[float]:
    """The score of starting a new subtitle at each word; the first has none, so it is 0."""
    count = len(words)
    offset = [0]
    for word in words:
        offset.append(offset[-1] + len(word) + 1)
    first, last = [0] * count, [count - 1] * count  # of the sentence each word is in
    for i in range(1, count):
        first[i] = i if ends_sentence(words[i - 1]) else first[i - 1]
    for i in range(count - 2, -1, -1):
        last[i] = i if ends_sentence(words[i]) else last[i + 1]
    out = [0.0] * min(count, 1)
    for i in range(1, count):
        a, z = first[i - 1], last[i]
        facts = _facts(
            words[i - 1], words[i], max(times[i][0] - times[i - 1][1], 0.0),
            offset[i] - offset[a] - 1, offset[z + 1] - offset[i] - 1, i - a, z - i + 1,
        )  # fmt: skip
        out.append(WEIGHTS["always"] + sum(WEIGHTS.get(name, 0.0) * value for name, value in facts.items()))
    return out


def choose(
    words: Sequence[str],
    times: Sequence[tuple[float, float]],
    longest: int,
    fits: Callable[[int, int], bool],
) -> list[tuple[int, int]]:
    """The subtitles as ``(first, last + 1)`` places in ``words``.

    ``fits(i, j)`` says whether words ``i`` to ``j - 1`` may share one of at most ``longest`` characters. A single
    word always may."""
    count = len(words)
    score = scores(words, times)
    best, start = [0.0] + [float("-inf")] * count, [0] * (count + 1)
    for j in range(1, count + 1):
        size = -1
        stops = j == count or ends_sentence(words[j - 1])
        for i in range(j - 1, -1, -1):
            size += len(words[i]) + 1
            if i < j - 1 and size > longest:
                break
            if i < j - 1 and not fits(i, j):
                continue
            total = best[i] + (score[i] if i else 0.0) - (0.0 if stops or j - i > STUB else STUB_COST)
            if total > best[j]:
                best[j], start[j] = total, i
    cards, j = [], count
    while j:
        cards.append((start[j], j))
        j = start[j]
    return cards[::-1]


def _line_score(left: Sequence[str], right: Sequence[str]) -> float:
    a, b = _bare(left[-1]), _bare(right[0])
    sizes = len(" ".join(left)), len(" ".join(right))
    mark = left[-1].rstrip(_CLOSERS)[-1:]
    score = 120.0 if ends_sentence(left[-1]) else 90.0 if mark and mark in ",;:—–" else 0.0
    score += 30.0 if b in _JOINING else 20.0 if b in _PREPOSITIONS - {"to", "of"} else -80.0 if b == "of" else 0.0
    if a in _BOUND and not score >= 90.0:
        score -= 400.0  # "the / house", "did / not"
    elif left[-1][:1].isupper() and right[0][:1].isupper() and score < 90.0 and len(left) > 1:
        score -= 300.0  # probably a first and a last name
    if len(left) == 1:
        score -= 120.0
    return score - abs(sizes[0] - sizes[1]) * 0.25 - (10.0 if sizes[0] > sizes[1] else 0.0)


def lines(words: Sequence[str], width: int, single: int) -> tuple[str, ...] | None:
    """One line, or two of at most ``width`` characters, or ``None`` if they do not fit.

    Text of up to ``single`` characters stays on one line. Longer text that would fit on one is broken only where that
    reads well."""
    text = " ".join(words)
    if len(text) <= single or len(words) == 1:
        return (text,) if len(text) <= width else None
    options = []
    for i in range(1, len(words)):
        pair = " ".join(words[:i]), " ".join(words[i:])
        if max(map(len, pair)) <= width:
            options.append((_line_score(words[:i], words[i:]), -i, pair))
    if options and (len(text) > width or max(options)[0] >= -100.0):
        return max(options)[2]
    return (text,) if len(text) <= width else None
