"""Score one finished subtitle against its hidden reference, or pool several scores.

    python3 tools/score_captions.py score CANDIDATE.ass --input DIR --withheld DIR > one.json
    python3 tools/score_captions.py pool one.json two.json
    python3 tools/score_captions.py names BASE.ass CANDIDATE.ass --input DIR --withheld DIR --names NAMES.json
    python3 tools/score_captions.py pool-names --cohort COHORT.json --max-show-loss 1 one.json two.json

Implements ``word-cues-v1``, ``caption-agreement-v1`` and ``name-lens-v1``. Reports hold counts and times, never
subtitle text or paths.
"""

import argparse
import hashlib
import json
import random
import re
import sys
import unicodedata
from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from statistics import median

if __package__:
    from .package_inputs import Refused, reference_for
else:
    from package_inputs import Refused, reference_for

SCHEMA = "captionarr-score-v1"
SCORER = "word-cues-v1"
NAMES_SCHEMA = "captionarr-names-v1"
LENS = "name-lens-v1"
WORD = re.compile(r"[^\W_]+(?:'[^\W_]+)*")
ASIDE = re.compile(r"\[[^\]]*\]|\([^)]*\)")
DRAWN = re.compile(r"\\p(\d+)")
LABEL = re.compile(r"^(\s*(?:[-‐-―]\s*)?)[A-Z][A-Z0-9 .'&\-]{0,30}:\s+")
DASH = re.compile(r"\s*[-‐-―]\s*\S")
SUNG = re.compile(r"^.*[♩-♬].*$")
CLOCK = re.compile(r"(\d+):([0-5]\d):([0-5]\d)\.(\d\d)")
ENDS = ("...", "?!", "?", "!", ".")

NEAR_MS = 250
SHORT_MS = 1000
OFFSET_MS = 500
DRIFT_MS = 300
DRIFT_STARTS = 50
FEW_NAMES = 20
DRAWS = 10_000


class InvalidInput(ValueError):
    """Only stable codes, so an error never repeats subtitle text or a path."""


@dataclass(frozen=True)
class Word:
    text: str  # normalized, for matching
    raw: str  # as written, for case and names
    card: int
    turn: int  # rises with every card and every dashed line inside one
    mark: str  # the comma or sentence end behind it, or nothing
    opens: bool  # the first word of a sentence


@dataclass(frozen=True)
class Card:
    start: int
    end: int
    speaker: str
    lines: tuple[str, ...]


# --- reading ----------------------------------------------------------------------------------------------------------


def milliseconds(clock):
    found = CLOCK.fullmatch(clock.strip())
    if not found:
        raise InvalidInput("invalid_time")
    h, m, s, cs = map(int, found.groups())
    return ((h * 60 + m) * 60 + s) * 1000 + cs * 10


def written(text):
    """The letters of one event. Tags go, and so do shapes, which are drawn from ``\\p1`` up to ``\\p0``."""
    out, drawing = [], False
    for part in re.split(r"(\{[^}]*\})", text):
        if part.startswith("{") and part.endswith("}"):
            for scale in DRAWN.findall(part):
                drawing = int(scale) > 0
        elif not drawing:
            out.append(part)
    return "".join(out)


def visible(text, hidden=None):
    """The dialogue lines of one event. Adds the words that do not count to ``hidden``, by reason."""
    hidden = Counter() if hidden is None else hidden

    def leave_out(reason, keep=""):
        def replace(found):
            hidden[reason] += len(WORD.findall(found[0]))
            return found.expand(keep)

        return replace

    text = unicodedata.normalize("NFKC", written(text))
    text = re.sub("[\u2018\u2019]", "'", text)
    # A description may run over a line break.
    text = ASIDE.sub(leave_out("description", " "), re.sub(r"\\N", "\n", re.sub(r"\\[nh]", " ", text)))
    lines = (SUNG.sub(leave_out("song"), line) for line in text.split("\n"))
    lines = (LABEL.sub(leave_out("label", r"\1"), line) for line in lines)
    return tuple(" ".join(line.split()) for line in lines if WORD.search(line))


def read_cards(data, styles=None):
    """Dialogue cards in playback order, and what was left out: events, and words by reason."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise InvalidInput("not_utf8") from None
    if "[Events]" not in text:
        raise InvalidInput("not_ass")
    events = []
    for line in text.splitlines():
        if line.startswith("Dialogue:"):
            fields = line[len("Dialogue:") :].split(",", 9)
            if len(fields) != 10:
                raise InvalidInput("invalid_event")
            _, start, end, style, speaker, *_, shown = fields
            events.append((milliseconds(start), milliseconds(end), style.strip(), speaker.strip(), shown))
    used = {e[2] for e in events}
    if styles is None and len(used) > 1:
        # Guessing which style holds signs would silently change the score.
        raise InvalidInput("dialogue_styles_not_named")
    # A style can be defined and unused in one episode. One that the file never mentions is a typing mistake.
    defined = {line.partition(":")[2].split(",")[0].strip() for line in text.splitlines() if line.startswith("Style:")}
    if styles is not None and events and not set(styles) <= used | defined:
        raise InvalidInput("unknown_style")
    cards, hidden = [], Counter()
    for start, end, style, speaker, shown in sorted(events, key=lambda e: e[:2]):
        if styles is None or style in styles:
            lines = visible(shown, hidden)
            if lines:
                cards.append(Card(start, end, speaker, lines))
        else:
            other = Counter()
            hidden["style"] += sum(len(WORD.findall(line)) for line in visible(shown, other)) + other.total()
    words = {f"{reason}_words": hidden[reason] for reason in ("style", "song", "description", "label")}
    return cards, {"events": len(events) - len(cards), **words}


def ending(between, last):
    """The mark in the text behind a word. A point inside a number such as 3.5 is not one."""
    if not last and not re.search(r"\s", between):
        return "..." if "\u2026" in between or ".." in between else ""
    # An opening mark of the next word stands behind the space.
    between = between.split()[0] if between.split() and not between[0].isspace() else ""
    if "…" in between or ".." in between:
        return "..."
    if "?" in between and "!" in between:
        return "?!"
    return next((c for c in between if c in "?!.,"), "")


def read_words(cards):
    out, turn, opens = [], -1, True
    for n, card in enumerate(cards):
        for k, line in enumerate(card.lines):
            if k == 0 or DASH.match(line):
                turn += 1
            found = list(WORD.finditer(line))
            for i, m in enumerate(found):
                last = i == len(found) - 1
                mark = ending(line[m.end() :] if last else line[m.end() : found[i + 1].start()], last)
                out.append(Word(unicodedata.normalize("NFKC", m[0].casefold()), m[0], n, turn, mark, opens))
                opens = mark in ENDS
    return out


# --- matching ---------------------------------------------------------------------------------------------------------


def align(reference, candidate):
    """``(reference index, candidate index)`` pairs, one of them None for a missing or an extra word.

    Unit costs. Ties are taken backwards in the order match, substitution, deletion, insertion."""
    n, m = len(reference), len(candidate)
    above, steps = list(range(m + 1)), []
    for i in range(1, n + 1):
        word, row, step = reference[i - 1], [i], bytearray(m + 1)
        step[0] = 2
        left = i
        for j in range(1, m + 1):
            corner = above[j - 1]
            if word == candidate[j - 1]:
                left = corner
            else:
                up = above[j]
                if corner <= up and corner <= left:
                    left, step[j] = corner + 1, 1
                elif up <= left:
                    left, step[j] = up + 1, 2
                else:
                    left, step[j] = left + 1, 3
            row.append(left)
        above = row
        steps.append(step)
    pairs, i, j = [], n, m
    while i or j:
        step = steps[i - 1][j] if i else 3
        if step < 2:
            i, j = i - 1, j - 1
            pairs.append((i, j))
        elif step == 2:
            i -= 1
            pairs.append((i, None))
        else:
            j -= 1
            pairs.append((None, j))
    return pairs[::-1]


def hits(want, have):
    """True positives, false positives and false negatives of two marks at the same word."""
    return [int(bool(have) and have == want), int(bool(have) and have != want), int(bool(want) and have != want)]


def add(a, b):
    return [x + y for x, y in zip(a, b, strict=True)]


# --- word-cues-v1 -----------------------------------------------------------------------------------------------------


def bare(words):
    """A spelling as written, with single spaces and without a possessive ending."""
    return re.sub(r"'[sS]$", "", " ".join(w.raw for w in words))


def check_names(names):
    spellings = {}
    if not isinstance(names, dict):
        raise InvalidInput("invalid_names")
    for name, aliases in names.items():
        if not isinstance(aliases, list) or not all(isinstance(a, str) for a in aliases):
            raise InvalidInput("invalid_names")
        for spelling in {name, *aliases}:
            shown = visible(spelling)
            key = bare(read_words([Card(0, 0, "", shown)])) if shown else ""
            if not key or spellings.setdefault(key, name) != name:
                raise InvalidInput("invalid_names")
    return spellings


def find_names(words, spellings):
    """``(first word, words, name)`` for every listed name, the longest spelling first. A word is used once."""
    longest = max((len(s.split()) for s in spellings), default=0)
    found, i = [], 0
    while i < len(words):
        for size in range(min(longest, len(words) - i), 0, -1):
            name = spellings.get(bare(words[i : i + size]))
            if name:
                found.append((i, size, name))
                i += size
                break
        else:
            i += 1
    return found


def heard_names(ref, cand, pairs, spellings):
    """Per listed name in the reference: its name, the candidate words at that place, and whether they spell it."""
    where = {i: k for k, (i, _) in enumerate(pairs) if i is not None}
    out = []
    for i, size, name in find_names(ref, spellings):
        # Words the candidate adds inside the name belong to it.
        span = [j for _, j in pairs[where[i] : where[i + size - 1] + 1] if j is not None]
        out.append((name, span, bool(span) and spellings.get(bare([cand[j] for j in span])) == name))
    return out


def score_names(ref, cand, pairs, spellings):
    """Every listed name in the reference counts once, and only in an accepted spelling."""
    heard = heard_names(ref, cand, pairs, spellings)
    listed = {i + k for i, size, _ in find_names(ref, spellings) for k in range(size)}
    outside = sum(
        word.raw[0].isupper() and not word.opens and word.text.split("'")[0] != "i"
        for i, word in enumerate(ref)
        if i not in listed
    )
    return {
        "total": len(heard),
        "exact": sum(right for *_, right in heard),
        "missing": sum(not span for _, span, _ in heard),
        "outside_list": outside,
    }


def score_turns(ref, cand, matched, cards):
    """Speaker changes the reference shows, and dashes the candidate proposes."""
    ref_card = {w.turn: w.card for w in ref}
    cand_card = {w.turn: w.card for w in cand}

    def changes(turn):
        """Whether the speaker changes after this turn. None when the reference does not say."""
        a, b = ref_card[turn], ref_card[turn + 1]
        if a == b:
            return True
        names = [cards[x].speaker.casefold() for x in (a, b)]
        return names[0] != names[1] if all(names) else None

    first_ref, last_ref, first_cand, last_cand = {}, {}, {}, {}
    for i, j in matched:
        first_ref.setdefault(ref[i].turn, j)
        last_ref[ref[i].turn] = j
        first_cand.setdefault(cand[j].turn, i)
        last_cand[cand[j].turn] = i

    out = {"changes": 0, "both_sides": 0, "separated": 0, "missing_side": 0}
    for turn in range(len(ref_card) - 1):
        if changes(turn):
            out["changes"] += 1
            if turn in last_ref and turn + 1 in first_ref:
                out["both_sides"] += 1
                out["separated"] += cand[last_ref[turn]].turn != cand[first_ref[turn + 1]].turn
            else:
                out["missing_side"] += 1
    out |= {"dashes": 0, "dashes_judged": 0, "dashes_false": 0}
    for turn in range(len(cand_card) - 1):
        if cand_card[turn] != cand_card[turn + 1]:
            continue
        out["dashes"] += 1
        if turn in last_cand and turn + 1 in first_cand:
            said = [changes(t) for t in range(ref[last_cand[turn]].turn, ref[first_cand[turn + 1]].turn)]
            if any(said) or None not in said:
                out["dashes_judged"] += 1
                out["dashes_false"] += not any(said)
    return out


def score_speech(cand, cards, speech):
    """Display times against independently annotated ``[start_ms, end_ms, text]`` speech."""
    try:
        parts = [Card(int(a), int(b), "", visible(text)) for a, b, text in speech]
        if any(p.end <= p.start or not p.lines for p in parts):
            raise ValueError
    except (TypeError, ValueError):
        raise InvalidInput("invalid_speech") from None
    parts.sort(key=lambda p: (p.start, p.end))
    said = read_words(parts)
    matched = [
        (i, j)
        for i, j in align([w.text for w in said], [w.text for w in cand])
        if i is not None and j is not None and said[i].text == cand[j].text
    ]
    first, last = {}, {}
    for i, j in matched:
        first.setdefault(cand[j].card, i)
        last[cand[j].card] = i
    edge = lambda i, step: not 0 <= i + step < len(said) or said[i + step].card != said[i].card
    # Only the edges of an interval have a known time. A card that starts inside one cannot be measured.
    starts = [cards[c].start - parts[said[i].card].start for c, i in first.items() if edge(i, -1)]
    ends = [cards[c].end - parts[said[i].card].end for c, i in last.items() if edge(i, 1)]
    return {
        "intervals": len(parts),
        "intervals_unmatched": len(parts) - len({said[i].card for i, _ in matched}),
        "cards": len(cards),
        "start_ms": starts,
        "end_ms": ends,
    }


def score_breaks(ref, cand, matched, inside):
    """``word-cues-v1``: at most one break between two neighbouring matched words."""
    out = [0, 0, 0]
    for (i, j), (x, y) in zip(matched, matched[1:]):
        if inside(ref[i]) and inside(ref[x]):
            want, have = ref[i].card != ref[x].card, cand[j].card != cand[y].card
            out = add(out, [int(want and have), int(have and not want), int(want and not have)])
    return out


def score_layout(cards, fps):
    lengths = [c.end - c.start for c in cards]
    shown = [sum(map(len, c.lines)) for c in cards]
    out = {
        "cards": len(cards),
        "over_two_lines": sum(len(c.lines) > 2 for c in cards),
        "over_42_characters": sum(max(map(len, c.lines)) > 42 for c in cards),
        "over_seven_seconds": sum(x > 7000 for x in lengths),
        "invalid_times": sum(x <= 0 for x in lengths),
        "overlapping": sum(b.start < a.end for a, b in zip(cards, cards[1:])),
        "over_20_per_second": sum(n * 1000 > 20 * x for n, x in zip(shown, lengths, strict=True) if x > 0),
        "characters_per_second": [round(n * 1000 / x, 1) for n, x in zip(shown, lengths, strict=True) if x > 0],
        "under_20_frames": None,
        "gaps_under_two_frames": None,
    }
    if fps:
        # Times in the file are whole hundredths, so allow half of one.
        out["under_20_frames"] = sum(x + 5 < 20000 / fps for x in lengths)
        out["gaps_under_two_frames"] = sum(0 <= b.start - a.end < 2000 / fps - 5 for a, b in zip(cards, cards[1:]))
    return out


# --- caption-agreement-v1 ---------------------------------------------------------------------------------------------


def score_agreement(ref, cand, matched, ref_cards, cand_cards):
    first = lambda words, i: i == 0 or words[i - 1].card != words[i].card
    last = lambda words, i: i == len(words) - 1 or words[i + 1].card != words[i].card
    starts, ends = [], []
    for i, j in matched:
        if first(ref, i) and first(cand, j):
            starts.append(cand_cards[cand[j].card].start - ref_cards[ref[i].card].start)
        if last(ref, i) and last(cand, j):
            ends.append(cand_cards[cand[j].card].end - ref_cards[ref[i].card].end)
    offset = median(starts) if starts else 0
    offset = offset if abs(offset) > OFFSET_MS else 0
    near = lambda values: sum(abs(round(v - offset)) <= NEAR_MS for v in values)

    drift = None
    if len(starts) >= DRIFT_STARTS:
        groups = [starts[k * len(starts) // 10 : (k + 1) * len(starts) // 10] for k in range(10)]
        middles = [median(g) for g in groups]
        drift = max(middles) - min(middles)

    def gaps(words, known):
        return Counter(bisect_left(known, i) for i in range(1, len(words)) if first(words, i))

    want, have = gaps(ref, [i for i, _ in matched]), gaps(cand, [j for _, j in matched])
    both = sum((want & have).values())

    def cards(part):
        pieces = [sum(bool(WORD.search(p)) for line in c.lines for p in line.split()) for c in part]
        return {
            "cards": len(part),
            "one_word": pieces.count(1),
            "under_1s": sum(c.end - c.start < SHORT_MS for c in part),
        }

    return {
        "starts": len(starts),
        "starts_near": near(starts),
        "ends": len(ends),
        "ends_near": near(ends),
        "offset_ms": offset,
        "drift_ms": drift,
        "breaks": [both, sum(have.values()) - both, sum(want.values()) - both],
        "candidate": cards(cand_cards),
        "captions": cards(ref_cards),
    }


# --- one episode ------------------------------------------------------------------------------------------------------


def score(candidate, reference, *, names=None, speech=None, fps=None, styles=None, reference_styles=None):
    """Counts for one episode, from the bytes of two ASS files."""
    if fps is not None and not 1 <= fps <= 240:
        raise InvalidInput("invalid_fps")
    ref_cards, ref_out = read_cards(reference, reference_styles)
    cand_cards, cand_out = read_cards(candidate, styles)
    ref, cand = read_words(ref_cards), read_words(cand_cards)
    pairs = align([w.text for w in ref], [w.text for w in cand])
    both = [(i, j) for i, j in pairs if i is not None and j is not None]
    matched = [(i, j) for i, j in both if ref[i].text == cand[j].text]
    commas, sentences, case = [0, 0, 0], [0, 0, 0], 0
    for i, j in matched:
        a, b = ref[i], cand[j]
        commas = add(commas, hits(a.mark if a.mark == "," else "", b.mark if b.mark == "," else ""))
        sentences = add(sentences, hits(a.mark if a.mark in ENDS else "", b.mark if b.mark in ENDS else ""))
        case += a.raw == b.raw

    timing, inside = None, lambda word: True
    if speech is not None:
        timing = score_speech(cand, cand_cards, speech)
        spoken = {
            n for n, c in enumerate(ref_cards) if any(int(a) < c.end and int(b) > c.start for a, b, _ in speech)
        }
        inside = lambda word: word.card in spoken
    return {
        "words": {
            "reference": len(ref),
            "candidate": len(cand),
            "matched": len(matched),
            "wrong": len(both) - len(matched),
            "missing": len(ref) - len(both),
            "extra": len(cand) - len(both),
        },
        "left_out": {"reference": ref_out, "candidate": cand_out},
        "names": None if names is None else score_names(ref, cand, pairs, check_names(names)),
        "commas": commas,
        "sentence_ends": sentences,
        "same_case": case,
        "turns": score_turns(ref, cand, matched, ref_cards),
        "speech_timing": timing,
        "cue_breaks": score_breaks(ref, cand, matched, inside),
        "layout": score_layout(cand_cards, fps),
        "agreement": score_agreement(ref, cand, matched, ref_cards, cand_cards),
    }


# --- name-lens-v1 -----------------------------------------------------------------------------------------------------


def inserted_places(cand, heard, spellings):
    """``(first word, words)`` of listed names an arm writes where the reference has no such name left to match."""
    free, inserted = set(range(len(heard))), []
    at = {j: n for n, (_, span, _) in enumerate(heard) for j in span}
    for i, size, name in find_names(cand, spellings):
        n = next((at[j] for j in range(i, i + size) if at.get(j) in free and heard[at[j]][0] == name), None)
        if n is None:
            inserted.append((i, size))
        else:
            free.remove(n)
    return inserted


def compare_names(baseline, candidate, reference, names, *, styles=None, reference_styles=None):
    """What happened to each listed name of the reference between two arms, from the bytes of three ASS files."""
    spellings = check_names(names)
    ref = read_words(read_cards(reference, reference_styles)[0])
    right, inserted = [], []
    for data in (baseline, candidate):
        arm = read_words(read_cards(data, styles)[0])
        heard = heard_names(ref, arm, align([w.text for w in ref], [w.text for w in arm]), spellings)
        right.append([one for *_, one in heard])
        inserted.append(len(inserted_places(arm, heard, spellings)))
    states = Counter(zip(*right, strict=True))
    fixed, broken = states[False, True], states[True, False]
    return {
        "occurrences": len(right[0]),
        "fixed": fixed,
        "broken": broken,
        "kept_right": states[True, True],
        "kept_wrong": states[False, False],
        "net": fixed - broken,
        "inserted_baseline": inserted[0],
        "inserted_candidate": inserted[1],
    }


def interval(clusters, statistic):
    """The 95% interval of protocol v2: whole clusters drawn with replacement, nearest-rank percentiles.

    A cluster is ``[occurrences, net]``. None with fewer than two that hold a name, or if any draw has no answer."""
    if sum(n > 0 for n, _ in clusters) < 2:
        return None
    draw, values = random.Random(0), []
    for _ in range(DRAWS):
        value = statistic(*map(sum, zip(*draw.choices(clusters, k=len(clusters)), strict=True)))
        if value is None:
            return None
        values.append(value)
    values.sort()
    return [values[-(-25 * DRAWS // 1000) - 1], values[-(-975 * DRAWS // 1000) - 1]]


def by_cluster(episodes, key):
    """``[occurrences, net]`` of every cluster, in the order of its ID."""
    out = {}
    for place, counts in episodes:
        out[place[key]] = add(out.get(place[key], [0, 0]), [counts["occurrences"], counts["net"]])
    return [out[k] for k in sorted(out)]


def pool_names(episodes, max_show_loss):
    """``episodes`` are ``(place, counts)``. Decisions use the exact values, and only the report is rounded."""
    gain = lambda n, net: 100 * net / n if n else None
    loss = lambda n, net: -100 * net / n if n else None
    # Adding zero turns -0.0 into 0.0.
    shown = lambda v: [shown(x) for x in v] if isinstance(v, list) else None if v is None else round(v, 2) + 0.0

    def row(part):
        counts = total([c for _, c in part])
        few = sum(c["occurrences"] < FEW_NAMES for _, c in part)
        shares = [share(counts["kept_right"] + counts[k], counts["occurrences"]) for k in ("broken", "fixed")]
        return counts, {
            "episodes": len(part),
            "narrow_episodes": few,
            **counts,
            "baseline_share": shares[0],
            "candidate_share": shares[1],
        }

    def judge(part):
        """The loss of a show over these episodes, and what its interval says about the limit."""
        sources = by_cluster(part, "source")
        occurrences, net = map(sum, zip(*sources, strict=True)) if sources else (0, 0)
        ends = interval(sources, loss)
        decision = "inconclusive"
        if ends and ends[0] > max_show_loss:
            decision = "worse"
        elif ends and ends[1] <= max_show_loss:
            decision = "clear"
        return {
            "episodes": len(part),
            "occurrences": occurrences,
            "loss_pp": shown(loss(occurrences, net)),
            "loss_95": shown(ends),
            "decision": decision,
        }

    shows = []
    for show in sorted({place["show"] for place, _ in episodes}):
        part = [e for e in episodes if e[0]["show"] == show]
        # A few names can hide a loss elsewhere in the show, and a loss can hide in the episodes with few names.
        wide, every = judge([e for e in part if e[1]["occurrences"] >= FEW_NAMES]), judge(part)
        decision = "inconclusive"
        if wide["loss_95"] and "worse" in (wide["decision"], every["decision"]):
            decision = "worse"
        elif wide["decision"] == every["decision"] == "clear":
            decision = "clear"
        both = {"without_narrow": wide, "all_episodes": every}
        shows.append({"show": len(shows) + 1, **row(part)[1], **both, "decision": decision})
    counts, report = row(episodes)
    franchises = by_cluster(episodes, "franchise")
    net = interval(franchises, lambda n, net: net)
    return {
        "pooled": {
            **report,
            "franchises": len(franchises),
            "net_95": net,
            "gain_pp": shown(gain(counts["occurrences"], counts["net"])),
            "gain_95": shown(interval(franchises, gain)),
        },
        "shows": shows,
        "passes": bool(net and net[0] > 0 and all(s["decision"] == "clear" for s in shows)),
    }


# --- pooling ----------------------------------------------------------------------------------------------------------


def share(part, whole):
    return round(100 * part / whole, 2) if whole else None


def rates(counts):
    """Precision, recall and F1 in percent."""
    tp, fp, fn = counts
    return {"precision": share(tp, tp + fp), "recall": share(tp, tp + fn), "f1": share(2 * tp, 2 * tp + fp + fn)}


def p95(values):
    return sorted(values)[-(-95 * len(values) // 100) - 1] if values else None


def total(parts):
    """Adds counts and joins lists of measurements. One unknown makes the sum unknown."""
    if any(p is None for p in parts):
        return None
    if isinstance(parts[0], dict):
        return {k: total([p[k] for p in parts]) for k in parts[0]}
    return sum(parts)


def alike(model, found):
    """Whether a part of a report has every field of the model and no other. An integer in the model represents a nonnegative count.

    Any finite number may stand for a fraction in the model, and for null, which may also stay."""
    if isinstance(model, dict):
        return isinstance(found, dict) and found.keys() == model.keys() and all(alike(model[k], found[k]) for k in model)
    if isinstance(model, list):  # three counts, or measurements of any number
        one = model[0] if model else 0.0
        return isinstance(found, list) and len(found) == (len(model) or len(found)) and all(alike(one, x) for x in found)
    if type(model) is int:
        return type(found) is int and found >= 0
    return model is found is None or type(found) in (int, float) and isfinite(found)


def pool(counts):
    """Percentages over all episodes, from summed counts and never from averages of percentages."""
    if not counts:
        raise InvalidInput("nothing_to_pool")
    # A sum follows the fields of the first episode, so one that is missing there would vanish without a word.
    model = score(b"[Events]", b"[Events]", names={}, speech=[])
    model["agreement"]["offset_ms"] = 0.0  # a median, so it can be half of a millisecond
    for c in counts:
        unknown = {k: None for k in ("names", "speech_timing") if isinstance(c, dict) and k in c and c[k] is None}
        if not alike(model | unknown, c):
            raise InvalidInput("not_a_score")
        # With no fps the model has nulls here, but a measured value counts whole cues or gaps.
        for key in ("under_20_frames", "gaps_under_two_frames"):
            value = c["layout"][key]
            if value is not None and not alike(0, value):
                raise InvalidInput("not_a_score")
    whole = lambda key: total([c[key] for c in counts])
    listed = lambda values: None if values is None else [x for v in values for x in v]
    marks = lambda key: [sum(c[key][k] for c in counts) for k in range(3)]
    words, names, turns = whole("words"), whole("names"), whole("turns")

    def timing(key):
        if any(c["speech_timing"] is None for c in counts):
            return None
        values = listed([c["speech_timing"][key] for c in counts])
        size = [abs(v) for v in values]
        return {
            "measured": len(values),
            "median_ms": median(size) if size else None,
            "p95_ms": p95(size),
            "signed_median_ms": median(values) if values else None,
        }

    def near(part):
        add_up = lambda key: sum(a[key] for a in part)
        return {
            "episodes": len(part),
            "starts": share(add_up("starts_near"), add_up("starts")),
            "ends": share(add_up("ends_near"), add_up("ends")),
        }

    same = [c["agreement"] for c in counts]
    cards = {side: total([a[side] for a in same]) for side in ("candidate", "captions")}
    layout = total([{k: v for k, v in c["layout"].items() if k != "characters_per_second"} for c in counts])
    speed = listed([c["layout"]["characters_per_second"] for c in counts])
    return {
        "episodes": len(counts),
        "wer": share(words["wrong"] + words["missing"] + words["extra"], words["reference"]),
        "words": words,
        "left_out": whole("left_out"),
        "names": names and {**names, "exact_share": share(names["exact"], names["total"])},
        "commas": rates(marks("commas")),
        "sentence_ends": rates(marks("sentence_ends")),
        "same_case": share(whole("same_case"), words["matched"]),
        "turns": {
            **turns,
            "separated_share": share(turns["separated"], turns["both_sides"]),
            "false_dash_share": share(turns["dashes_false"], turns["dashes_judged"]),
        },
        "speech_start": timing("start_ms"),
        "speech_end": timing("end_ms"),
        "speech_unmatched": None
        if any(c["speech_timing"] is None for c in counts)
        else sum(c["speech_timing"]["intervals_unmatched"] for c in counts),
        "cue_breaks": rates(marks("cue_breaks")),
        "layout": {**layout, "median_cps": median(speed) if speed else None, "p95_cps": p95(speed)},
        "caption_agreement": {
            "all": near(same),
            "without_drifting": near([a for a in same if a["drift_ms"] is None or a["drift_ms"] <= DRIFT_MS]),
            # Both sides, so missing cards cannot hide behind good timing on a few.
            "starts_left_out": {side: c["cards"] - sum(a["starts"] for a in same) for side, c in cards.items()},
            "ends_left_out": {side: c["cards"] - sum(a["ends"] for a in same) for side, c in cards.items()},
            "moved_episodes": sum(bool(a["offset_ms"]) for a in same),
            "breaks_f1": rates([sum(a["breaks"][k] for a in same) for k in range(3)])["f1"],
            **{
                side: {
                    "cards": c["cards"],
                    "one_word": share(c["one_word"], c["cards"]),
                    "under_1s": share(c["under_1s"], c["cards"]),
                }
                for side, c in cards.items()
            },
        },
    }


# --- command line -----------------------------------------------------------------------------------------------------


def load(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except ValueError:
        raise InvalidInput("invalid_json") from None


def episode(args):
    """The hidden reference, checked against the folder the tested system was given, with both records."""
    try:
        reference = Path(reference_for(args.input, args.withheld)).read_bytes()
        manifest = load(Path(args.input) / "manifest.json")
        record = load(Path(args.withheld) / "record.json")
        return reference, manifest.get("condition"), record["input_sha256"], record["reference_sha256"]
    except (Refused, KeyError, TypeError, AttributeError):
        raise InvalidInput("reference_mismatch") from None


def digest(data):
    return hashlib.sha256(data).hexdigest()


def paired_names(args):
    baseline, candidate = (Path(p).read_bytes() for p in (args.baseline, args.candidate))
    return report_names(episode(args), baseline, candidate, load(args.names), args.style, args.reference_style)


def report_names(given, baseline, candidate, names, style=None, reference_style=None):
    """The report on one episode, from what was read once. ``given`` is the answer of ``episode``."""
    reference, condition, input_sha256, reference_sha256 = given
    styles = [sorted(set(s or [])) for s in (style, reference_style)]
    counts = compare_names(baseline, candidate, reference, names, styles=style, reference_styles=reference_style)
    return {
        "schema": NAMES_SCHEMA,
        "scorer": SCORER,
        "lens": LENS,
        "condition": condition,
        "input_sha256": input_sha256,
        "reference_sha256": reference_sha256,
        "baseline_sha256": digest(baseline),
        "candidate_sha256": digest(candidate),
        "settings_sha256": digest(json.dumps([names, *styles], sort_keys=True).encode()),
        "names_sha256": digest(json.dumps(names, sort_keys=True).encode()),
        "counts": counts,
        "baseline_share": share(counts["kept_right"] + counts["broken"], counts["occurrences"]),
        "candidate_share": share(counts["kept_right"] + counts["fixed"], counts["occurrences"]),
        "narrow": counts["occurrences"] < FEW_NAMES,
    }


def one(args):
    reference, condition, input_sha256, reference_sha256 = episode(args)
    candidate = Path(args.candidate).read_bytes()
    names = load(args.names) if args.names else None
    speech = load(args.speech) if args.speech else None
    styles = [sorted(set(s or [])) for s in (args.style, args.reference_style)]
    given = json.dumps([names, speech, args.fps, *styles], sort_keys=True)
    counts = score(
        candidate,
        reference,
        names=names,
        speech=speech,
        fps=args.fps,
        styles=args.style,
        reference_styles=args.reference_style,
    )
    return {
        "schema": SCHEMA,
        "scorer": SCORER,
        "condition": condition,
        "input_sha256": input_sha256,
        "reference_sha256": reference_sha256,
        "candidate_sha256": digest(candidate),
        # Names, speech and styles change the score, so two arms must share them. The candidate's style is among them.
        "settings_sha256": digest(given.encode()),
        "counts": counts,
        "scores": pool([counts]),
    }


def one_condition(reports, code):
    """Every episode once, and all of them given the same kind of help."""
    if not all(isinstance(r["input_sha256"], str) and isinstance(r["condition"], str) for r in reports):
        raise InvalidInput(code)
    if len({r["input_sha256"] for r in reports}) != len(reports):
        raise InvalidInput("episode_repeated")
    if len({r["condition"] for r in reports}) != 1:
        raise InvalidInput("mixed_conditions")


def check_cohort(cohort):
    """``{input_sha256: {"franchise": ID, "show": ID, "source": ID}}`` for every episode of the study."""
    keys, inside = {"franchise", "show", "source"}, {}
    if not isinstance(cohort, dict) or not cohort:
        raise InvalidInput("invalid_cohort")
    for place in cohort.values():
        if not isinstance(place, dict) or place.keys() != keys:
            raise InvalidInput("invalid_cohort")
        if not all(isinstance(v, str) and v for v in place.values()):
            raise InvalidInput("invalid_cohort")
        # A show in two franchises, or a source in two shows, would break up what has to be drawn together.
        for part, whole in (("show", "franchise"), ("source", "show")):
            if inside.setdefault((part, place[part]), place[whole]) != place[whole]:
                raise InvalidInput("invalid_cohort")
    return cohort


def check_counts(counts):
    """The counts of one ``names`` report, if they agree with each other."""
    states = ("fixed", "broken", "kept_right", "kept_wrong")
    keys = {"occurrences", *states, "net", "inserted_baseline", "inserted_candidate"}
    if not isinstance(counts, dict) or counts.keys() != keys or not all(type(v) is int for v in counts.values()):
        raise InvalidInput("not_a_name_comparison")
    if any(v < 0 for k, v in counts.items() if k != "net"):
        raise InvalidInput("not_a_name_comparison")
    if counts["occurrences"] != sum(counts[k] for k in states) or counts["net"] != counts["fixed"] - counts["broken"]:
        raise InvalidInput("not_a_name_comparison")
    return counts


def many_names(args):
    return pool_reports(load(args.cohort), [load(p) for p in args.reports], args.max_show_loss)


def pool_reports(cohort, reports, max_show_loss):
    """The answer of ``pool-names``, from what was read once."""
    if not 0 <= max_show_loss <= 100:
        raise InvalidInput("invalid_limit")
    check_cohort(cohort)
    digests = ("reference_sha256", "names_sha256")
    keys = {"scorer", "lens", "condition", "input_sha256", *digests, "counts"}
    if not all(isinstance(r, dict) and r.get("schema") == NAMES_SCHEMA and keys <= r.keys() for r in reports):
        raise InvalidInput("not_a_name_comparison")
    if any((r["scorer"], r["lens"]) != (SCORER, LENS) for r in reports):
        raise InvalidInput("another_scorer")
    one_condition(reports, "not_a_name_comparison")
    if not all(isinstance(r[k], str) and r[k] for r in reports for k in digests):
        raise InvalidInput("not_a_name_comparison")
    # A reference belongs to one dub of one video. The same input packed twice has two digests and is still one episode.
    if len({r["reference_sha256"] for r in reports}) != len(reports):
        raise InvalidInput("reference_repeated")
    if not {r["input_sha256"] for r in reports} <= cohort.keys():
        raise InvalidInput("episode_not_in_cohort")
    lists = {}
    for r in reports:
        if lists.setdefault(cohort[r["input_sha256"]]["show"], r["names_sha256"]) != r["names_sha256"]:
            raise InvalidInput("names_differ_in_show")
    result = pool_names([(cohort[r["input_sha256"]], check_counts(r["counts"])) for r in reports], max_show_loss)
    missing = len(cohort) - len(reports)
    return {
        "schema": "captionarr-names-pool-v1",
        "scorer": SCORER,
        "lens": LENS,
        "condition": reports[0]["condition"],
        "cohort_sha256": digest(json.dumps(cohort, sort_keys=True).encode()),
        "max_show_loss_pp": max_show_loss,
        "episodes_missing": missing,
        **result,
        # An episode left out could be the one that got worse.
        "passes": result["passes"] and not missing,
    }


def many(paths):
    reports = [load(p) for p in paths]
    keys = {"scorer", "condition", "input_sha256", "counts"}
    if not all(isinstance(r, dict) and r.get("schema") == SCHEMA and keys <= r.keys() for r in reports):
        raise InvalidInput("not_a_score")
    if any(r["scorer"] != SCORER for r in reports):
        raise InvalidInput("another_scorer")
    one_condition(reports, "not_a_score")
    try:
        scores = pool([r["counts"] for r in reports])
    except (KeyError, IndexError, TypeError, ValueError, AttributeError, OverflowError):
        raise InvalidInput("not_a_score") from None
    return {"schema": "captionarr-pool-v1", "scorer": SCORER, "condition": reports[0]["condition"], **scores}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    s = commands.add_parser("score", help="score one finished subtitle")
    s.add_argument("candidate")
    s.add_argument("--input", required=True, help="folder the tested system was given")
    s.add_argument("--withheld", required=True, help="folder with the hidden reference")
    s.add_argument("--names", help='JSON file, {"name": ["other accepted spelling"]}')
    s.add_argument("--speech", help="JSON file, [[start_ms, end_ms, text]] annotated by ear")
    s.add_argument("--fps", type=float, help="frame rate of the picture, for the frame limits")
    s.add_argument("--style", action="append", help="a dialogue style of the candidate")
    s.add_argument("--reference-style", action="append", help="a dialogue style of the reference")
    commands.add_parser("pool", help="pool the scores of several episodes").add_argument("reports", nargs="+")
    n = commands.add_parser("names", help="show which names a candidate fixes, breaks or inserts against a baseline")
    n.add_argument("baseline")
    n.add_argument("candidate")
    n.add_argument("--input", required=True, help="folder both systems were given")
    n.add_argument("--withheld", required=True, help="folder with the hidden reference")
    n.add_argument("--names", required=True, help='JSON file, {"name": ["other accepted spelling"]}')
    n.add_argument("--style", action="append", help="a dialogue style of both subtitles")
    n.add_argument("--reference-style", action="append", help="a dialogue style of the reference")
    p = commands.add_parser("pool-names", help="pool the name comparisons of a study, with intervals")
    p.add_argument("reports", nargs="+")
    p.add_argument(
        "--cohort",
        required=True,
        help='JSON file with every episode of the study, {"input_sha256": {"franchise": ID, "show": ID, "source": ID}}',
    )
    p.add_argument("--max-show-loss", type=float, required=True, help="registered max_show_names_loss_pp")
    args = parser.parse_args()
    run = {"score": one, "names": paired_names, "pool": lambda a: many(a.reports), "pool-names": many_names}
    try:
        report = run[args.command](args)
    except (InvalidInput, OSError) as problem:
        code = str(problem) if isinstance(problem, InvalidInput) else "unreadable_input"
        print(json.dumps({"error": code}), file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
