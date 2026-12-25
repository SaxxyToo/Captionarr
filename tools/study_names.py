"""Make the lists of names for the test in #187, and decide it.

    python3 tools/study_names.py terms TITLES.json --out NEW_DIR INPUT_DIR [INPUT_DIR ...]
    python3 tools/study_names.py eligible --cohort COHORT.json --episode INPUT_DIR WITHHELD_DIR NAMES.json [...]
    python3 tools/study_names.py compare BASE.ass CANDIDATE.ass --input DIR --withheld DIR --names NAMES.json > one.json
    python3 tools/study_names.py decide --cohort COHORT.json one.json two.json
    python3 tools/study_names.py decide-corrections --cohort COHORT.json one.json two.json

``terms`` takes one show: the titles of its character pages as a list, and the packaged inputs of its episodes. It never
opens a reference. Its folder holds names and is private. Everything that is printed holds counts and digests only.

The later test in #192 has its rule in :func:`corrections`, which has no command because its answer is subtitle text. Its
reports come from ``compare --times``, and ``decide-corrections`` applies its conditions to every show by itself.
"""

import argparse
import difflib
import json
import re
import sys
from collections import Counter
from fractions import Fraction
from pathlib import Path
from statistics import median

if __package__:
    from . import package_inputs
    from . import score_captions as scorer
else:
    import package_inputs
    import score_captions as scorer

InvalidInput = scorer.InvalidInput
QUALIFIER = re.compile(r"\s*\([^()]*\)\s*$")
LEAST_LETTERS = 3
LEAST_SHOWS = 8
FULL_EPISODES = 2  # with enough names, or one show can never be cleared
MAX_SHOW_NAME_LOSS = 2.0
MAX_POOLED, MAX_POOLED_END, MAX_SHOW = 0.2, 0.5, 1.0  # percentage points of word error
SMALL_PARTS = {"", "the", "of", "and", "a"}  # of a name, which do not make a stretch one about a name
MOST_REPLACED, MOST_LONGER = 4, 1  # words
CORRECTED_SHOWS, CORRECTED_EPISODES, CORRECTED_FULL = 2, 8, 4  # shows, and in each: episodes, and those with enough names
MAX_FEWER_NEAR = MAX_MORE_FAST = Fraction(1, 2)  # percentage points, exactly


# --- terms ------------------------------------------------------------------------------------------------------------


def words_of(texts):
    """The words of subtitle texts, read as the scorer reads them."""
    return scorer.read_words([scorer.Card(0, 0, "", shown) for t in texts if (shown := scorer.visible(t))])


def small_words(words):
    return {scorer.bare([w]).casefold() for w in words if w.raw[0].islower()}


def make_terms(titles, small):
    """``{key: spelling to send}`` by the four rules of the plan, and what was left out.

    A key is the scorer's own reading of a spelling, so ``Mira-Vale`` and ``Mira Vale`` are one term."""
    terms, dropped, count = {}, set(), Counter()

    def keep(key, spelling):
        # Any order of the titles gives the same spelling.
        terms[key] = min(terms.get(key, spelling), spelling)

    for title in titles:
        whole = " ".join(QUALIFIER.sub("", title.replace("_", " ")).split())
        words = words_of([whole])
        if re.search(r"[\d/:]", whole) or re.match(r"lists? of\b", whole, re.IGNORECASE) or not words:
            count["titles_left_out"] += 1
            continue
        count["titles_used"] += 1
        if len(words) > 1:
            keep(scorer.bare(words), whole)
        for word in words:
            key = scorer.bare([word])
            # The shortest names are kept where they are the whole title.
            if len(words) > 1 and (len(key) < LEAST_LETTERS or not key[0].isupper()):
                continue
            if key.casefold() in small:
                dropped.add(key)
            else:
                keep(key, whole if len(words) == 1 else key)
    return terms, {**count, "single_words_dropped": len(dropped), "terms": len(terms)}


def order_terms(terms, episodes):
    """The show's order, and the same order with only the names of each episode. Neither is cut to any length."""
    spellings = {key: key for key in terms}
    heard = {name: Counter(found for *_, found in scorer.find_names(ws, spellings)) for name, ws in episodes.items()}
    everywhere = sum(heard.values(), Counter())
    order = sorted(everywhere, key=lambda key: (-everywhere[key], terms[key]))
    return [terms[k] for k in order], {n: [terms[k] for k in order if k in found] for n, found in heard.items()}


def translation(folder):
    """The digest of an input and the words of the one translation in it."""
    manifest = scorer.load(Path(folder) / "manifest.json")
    video = Path(folder) / "episode.mkv"
    try:
        given = [n for n, s in enumerate(manifest["streams"]) if s["kind"] == "subtitle"]
        if len(given) != 1:
            raise InvalidInput("no_translation")
        texts = [line.text for line in package_inputs.lines(video, given[0])]
    except (KeyError, TypeError, package_inputs.Refused):
        raise InvalidInput("not_an_input") from None
    return package_inputs.digest(video), words_of(texts)


def terms_of_show(args):
    read = Path(args.titles).read_bytes()
    try:
        titles = json.loads(read)
    except ValueError:
        raise InvalidInput("invalid_json") from None
    if not isinstance(titles, list) or not all(isinstance(t, str) for t in titles):
        raise InvalidInput("invalid_titles")
    episodes = dict(translation(folder) for folder in args.inputs)
    if len(episodes) != len(args.inputs):
        raise InvalidInput("episode_repeated")
    small = set().union(*map(small_words, episodes.values()))
    terms, report = make_terms(titles, small)
    scoring = {spelling: [] for spelling in sorted(terms.values())}
    if len(scorer.check_names(scoring)) != len(terms):
        raise InvalidInput("invalid_names")
    show, each = order_terms(terms, episodes)
    out = Path(args.out)
    out.mkdir()
    sent = (json.dumps({"show": show, "episodes": each}, indent=1, ensure_ascii=False) + "\n").encode()
    (out / "sent.json").write_bytes(sent)
    (out / "names.json").write_text(json.dumps(scoring, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return {
        "schema": "captionarr-name-terms-v1",
        "titles_sha256": scorer.digest(read),
        # As the reports of the scorer count it, so that they can be compared.
        "names_sha256": scorer.digest(json.dumps(scoring, sort_keys=True).encode()),
        "sent_sha256": scorer.digest(sent),
        "counts": {**report, "terms_in_translations": len(show)},
        "episodes": {name: len(names) for name, names in each.items()},
    }


# --- before listening -------------------------------------------------------------------------------------------------


def eligible_shows(episodes):
    """``episodes`` are ``(place, names in the reference)``. Two dubs of one source are one episode here."""
    shows = {}
    for place, names in episodes:
        full = shows.setdefault(place["show"], (place["franchise"], set()))[1]
        if names >= scorer.FEW_NAMES:
            full.add(place["source"])
    kept = {show: franchise for show, (franchise, full) in shows.items() if len(full) >= FULL_EPISODES}
    rows = [{"full_episodes": len(shows[s][1]), "in": s in kept} for s in sorted(shows)]
    return {
        "shows": [{"show": n + 1, **row} for n, row in enumerate(rows)],  # numbered as pool-names does it
        "shows_in": len(kept),
        "franchises_in": len(set(kept.values())),
        "starts": len(kept) >= LEAST_SHOWS,
    }


def eligible(args):
    cohort = scorer.check_cohort(scorer.load(args.cohort))
    episodes, seen = [], []
    for args.input, args.withheld, names in args.episode:
        reference, _, given, _ = scorer.episode(args)
        words = scorer.read_words(scorer.read_cards(reference, args.reference_style)[0])
        if given not in cohort:
            raise InvalidInput("episode_not_in_cohort")
        seen.append(given)
        episodes.append((cohort[given], len(scorer.find_names(words, scorer.check_names(scorer.load(names))))))
    if sorted(seen) != sorted(cohort):
        raise InvalidInput("episodes_and_cohort_differ")
    return {"schema": "captionarr-name-eligible-v1", "episodes": len(episodes), **eligible_shows(episodes)}


# --- errors in other words --------------------------------------------------------------------------------------------


def count_errors(ref, arm, spellings):
    """All errors of one arm, and those that are not in a listed name of the reference."""
    pairs = scorer.align([w.text for w in ref], [w.text for w in arm])
    heard = scorer.heard_names(ref, arm, pairs, spellings)
    listed = {i + k for i, size, _ in scorer.find_names(ref, spellings) for k in range(size)}
    inside = {j for _, span, _ in heard for j in span}
    inserted = [range(i, i + size) for i, size in scorer.inserted_places(arm, heard, spellings)]
    exempt = inside.union(*inserted)
    count = Counter()
    for i, j in pairs:
        if i is None:
            kind = "extra"
            other = j not in exempt
        else:
            kind = "missing" if j is None else "wrong" if ref[i].text != arm[j].text else None
            other = i not in listed  # a wrong word stays an error, even where a listed name took its place
        if kind:
            count[kind] += 1
            count[f"other_{kind}"] += other
    kinds = ("wrong", "missing", "extra")
    return {
        **{k: count[k] for k in (*kinds, *(f"other_{k}" for k in kinds))},
        # Part of a name that is there may count as inserted, for example "Mira" for "Mira Vale".
        "inserted_at_a_name": sum(any(j in inside for j in places) for places in inserted),
    }


def compare(args):
    # Every file is read once, so names and other words are counted with the same list on the same text.
    given, names = scorer.episode(args), scorer.load(args.names)
    data = {name: Path(getattr(args, name)).read_bytes() for name in ("baseline", "candidate")}
    report = scorer.report_names(given, *data.values(), names, args.style, args.reference_style)
    spellings = scorer.check_names(names)
    ref = scorer.read_words(scorer.read_cards(given[0], args.reference_style)[0])
    arms = {
        name: count_errors(ref, scorer.read_words(scorer.read_cards(arm, args.style)[0]), spellings)
        for name, arm in data.items()
    }
    in_names = sum(size for _, size, _ in scorer.find_names(ref, spellings))
    # ``pool-names`` reads the same report, and leaves this part alone.
    report["errors"] = {"words": len(ref), "other_words": len(ref) - in_names, **arms}
    if getattr(args, "times", False):
        report["times"] = compare_times(given[0], *data.values(), args.style, args.reference_style)
    return report


def check_errors(errors):
    kinds = ("wrong", "missing", "extra")
    keys = {*kinds, *(f"other_{k}" for k in kinds), "inserted_at_a_name"}
    whole = lambda v: type(v) is int and v >= 0
    if not isinstance(errors, dict) or errors.keys() != {"words", "other_words", "baseline", "candidate"}:
        raise InvalidInput("not_a_word_comparison")
    if not whole(errors["words"]) or not whole(errors["other_words"]) or errors["other_words"] > errors["words"]:
        raise InvalidInput("not_a_word_comparison")
    for arm in (errors["baseline"], errors["candidate"]):
        if not isinstance(arm, dict) or arm.keys() != keys or not all(map(whole, arm.values())):
            raise InvalidInput("not_a_word_comparison")
        if any(arm[f"other_{k}"] > arm[k] for k in kinds):
            raise InvalidInput("not_a_word_comparison")
        if arm["wrong"] + arm["missing"] > errors["words"]:
            raise InvalidInput("not_a_word_comparison")
        if arm["other_wrong"] + arm["other_missing"] > errors["other_words"]:
            raise InvalidInput("not_a_word_comparison")
    return errors


def rise(episodes, prefix, unit):
    """How much worse the candidate is in points, exactly and with its interval over whole units."""
    kinds = [f"{prefix}{k}" for k in ("wrong", "missing", "extra")]
    more = lambda e: sum(e["candidate"][k] - e["baseline"][k] for k in kinds)
    rows = [(place, {"occurrences": e[f"{prefix}words"], "net": more(e)}) for place, e in episodes]
    points = lambda n, net: 100 * net / n if n else None
    clusters = scorer.by_cluster(rows, unit)
    return points(*map(sum, zip(*clusters, strict=True))), scorer.interval(clusters, points)


def judge(names, episodes):
    """The six conditions of the plan. ``names`` is the answer of ``pool-names``. What is not known does not hold."""
    shown = lambda v: [shown(x) for x in v] if isinstance(v, list) else None if v is None else round(v, 2) + 0.0
    pooled = names["pooled"]
    within = lambda value, ends: value is not None and bool(ends) and value <= MAX_POOLED and ends[1] <= MAX_POOLED_END
    every, other = rise(episodes, "", "franchise"), rise(episodes, "other_", "franchise")
    shows = []
    for show in sorted({place["show"] for place, _ in episodes}):
        part = [e for e in episodes if e[0]["show"] == show]
        shows.append((rise(part, "", "source"), rise(part, "other_", "source")))
    more_inserted = max(0, pooled["inserted_candidate"] - pooled["inserted_baseline"])
    conditions = {
        "names_improve": bool(pooled["net_95"] and pooled["net_95"][0] > 0),
        "no_show_loses_names": all(s["decision"] == "clear" for s in names["shows"]),
        "word_error": within(*every),
        "errors_in_other_words": within(*other),
        "no_show_worse_on_words": all(s[0][0] is not None and s[0][0] <= MAX_SHOW for s in shows),
        "inserted_names": 2 * more_inserted <= pooled["net"],
    }
    row = lambda pair: {"rise_pp": shown(pair[0]), "rise_95": shown(pair[1])}
    total = lambda arm: scorer.total([e[arm] for _, e in episodes])
    return {
        "conditions": conditions,
        "enough_shows": len(shows) >= LEAST_SHOWS,
        "complete": not names["episodes_missing"],
        "passes": all(conditions.values()) and len(shows) >= LEAST_SHOWS and not names["episodes_missing"],
        "word_error": row(every),
        "errors_in_other_words": row(other),
        "shows": [
            {"show": n + 1, "word_error": row(a), "errors_in_other_words": row(b)} for n, (a, b) in enumerate(shows)
        ],
        "errors": {arm: total(arm) for arm in ("baseline", "candidate")},
        "names": names,
    }


def decide(args):
    cohort, reports = scorer.load(args.cohort), [scorer.load(p) for p in args.reports]
    names = scorer.pool_reports(cohort, reports, MAX_SHOW_NAME_LOSS)
    episodes = [(cohort[r["input_sha256"]], check_errors(r.get("errors"))) for r in reports]
    return {"schema": "captionarr-name-study-v1", **judge(names, episodes)}


# --- corrections from a second hearing (#192) ----------------------------------------------------------------------------


def plain(word):
    """A word for comparing two hearings: small letters and digits, without a possessive ending.

    Frozen as it was run after #187, with two faults: letters with accents are dropped, and so is an apostrophe with an
    s anywhere. "José" is read as "jos" and "O'Shea" as "ohea". Correct this before anything outside a test uses it."""
    return re.sub(r"[^a-z0-9]", "", word.lower().replace("'s", "").replace("’s", ""))


def corrections(first, second, sent):
    """``(first word, last word, text)`` for every stretch of the first hearing that the second corrects at a name.

    ``first`` and ``second`` are the heard words of an episode without and with the names ``sent``. A stretch counts if
    the second hearing has other words in its place, one of them part of a sent name. Nothing is ever added where the
    first heard nothing, and nothing is taken away. The three parts are those of a ``repair.Reading``."""
    parts = {plain(word) for name in sent for word in name.split()} - SMALL_PARTS
    a, b = [plain(w) for w in first], [plain(w) for w in second]
    out = []
    for kind, i, i_end, j, j_end in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        heard, other = i_end - i, j_end - j
        if kind == "replace" and heard <= MOST_REPLACED and other <= heard + MOST_LONGER and parts & set(b[j:j_end]):
            out.append((i, i_end - 1, " ".join(second[j:j_end])))
    return out


def boundaries(ref, ref_cards, arm, arm_cards):
    """How far the first and last word of each reference card are from it, where they also open or close one in the arm.

    The key is the place of the word in the reference, so two arms can be compared at the same boundary."""
    starts, ends = {}, {}
    opens = lambda words, i: i == 0 or words[i - 1].card != words[i].card
    closes = lambda words, i: i == len(words) - 1 or words[i + 1].card != words[i].card
    for i, j in scorer.align([w.text for w in ref], [w.text for w in arm]):
        if i is None or j is None or ref[i].text != arm[j].text:
            continue
        if opens(ref, i) and opens(arm, j):
            starts[i] = arm_cards[arm[j].card].start - ref_cards[ref[i].card].start
        if closes(ref, i) and closes(arm, j):
            ends[i] = arm_cards[arm[j].card].end - ref_cards[ref[i].card].end
    return starts, ends


def compare_times(reference, baseline, candidate, style=None, reference_style=None):
    """Starts and ends at the boundaries of the baseline, with its offset for both arms. One that is lost is a miss.

    So a word that is only spelled better changes nothing here, and neither arm gets an offset of its own."""
    ref_cards = scorer.read_cards(reference, reference_style)[0]
    ref = scorer.read_words(ref_cards)
    cards = [scorer.read_cards(data, style)[0] for data in (baseline, candidate)]
    found = [boundaries(ref, ref_cards, scorer.read_words(c), c) for c in cards]
    offset = median(found[0][0].values()) if found[0][0] else 0
    offset = offset if abs(offset) > scorer.OFFSET_MS else 0
    near = lambda value: abs(round(value - offset)) <= scorer.NEAR_MS
    out = {"offset_ms": offset}
    for kind, before, after in zip(("starts", "ends"), *found, strict=True):
        out[kind] = {
            "boundaries": len(before),
            "near_baseline": sum(map(near, before.values())),
            "near_candidate": sum(near(after[i]) for i in before if i in after),
            "lost": len(before.keys() - after.keys()),
            "new": len(after.keys() - before.keys()),
            "new_near": sum(near(after[i]) for i in after if i not in before),
        }
    for name, part in zip(("baseline", "candidate"), cards, strict=True):
        layout = scorer.score_layout(part, None)
        out[name] = {"cards": layout["cards"], "fast": layout["over_20_per_second"]}
    return out


def check_times(times):
    whole = lambda part, keys: (
        isinstance(part, dict) and part.keys() == keys and all(type(v) is int and v >= 0 for v in part.values())
    )
    kinds = {"boundaries", "near_baseline", "near_candidate", "lost", "new", "new_near"}
    if not isinstance(times, dict) or times.keys() != {"offset_ms", "starts", "ends", "baseline", "candidate"}:
        raise InvalidInput("not_a_time_comparison")
    if not all(whole(times[k], kinds) for k in ("starts", "ends")):
        raise InvalidInput("not_a_time_comparison")
    if not all(whole(times[k], {"cards", "fast"}) for k in ("baseline", "candidate")):
        raise InvalidInput("not_a_time_comparison")
    for one in (times["starts"], times["ends"]):
        kept = one["boundaries"] - one["lost"]
        if one["near_baseline"] > one["boundaries"] or one["near_candidate"] > kept or one["new_near"] > one["new"]:
            raise InvalidInput("not_a_time_comparison")
    if any(times[k]["fast"] > times[k]["cards"] for k in ("baseline", "candidate")):
        raise InvalidInput("not_a_time_comparison")
    return times


def judge_corrections(names, episodes):
    """The seven conditions of #192 for every show. ``episodes`` holds ``(place, name counts, errors, times)``."""
    shown = lambda v: [shown(x) for x in v] if isinstance(v, list) else None if v is None else round(float(v), 2) + 0.0
    points = lambda part, all_of: Fraction(100 * part, all_of) if all_of else None
    within = lambda value, ends: value is not None and bool(ends) and value <= MAX_POOLED and ends[1] <= MAX_POOLED_END
    at_most = lambda value, limit: value is not None and value <= limit
    shows = []
    order = sorted({place["show"] for place, *_ in episodes})
    for show, pooled in zip(order, names["shows"], strict=True):
        part = [e for e in episodes if e[0]["show"] == show]
        net = scorer.interval(scorer.by_cluster([(e[0], e[1]) for e in part], "source"), lambda _, net: net)
        every, other = (rise([(e[0], e[2]) for e in part], prefix, "source") for prefix in ("", "other_"))
        times = scorer.total([{k: e[3][k] for k in ("starts", "ends", "baseline", "candidate")} for e in part])
        fewer = {
            k: points(times[k]["near_baseline"] - times[k]["near_candidate"], times[k]["boundaries"])
            for k in ("starts", "ends")
        }
        rates = [points(times[k]["fast"], times[k]["cards"]) for k in ("baseline", "candidate")]
        faster = None if None in rates else rates[1] - rates[0]
        added = max(0, pooled["inserted_candidate"] - pooled["inserted_baseline"])
        conditions = {
            "names_improve": bool(net) and net[0] > 0,
            "no_names_lost": pooled["decision"] == "clear",
            "word_error": within(*every),
            "errors_in_other_words": within(*other),
            "inserted_names": 2 * added <= pooled["net"],
            "starts": at_most(fewer["starts"], MAX_FEWER_NEAR),
            "ends": at_most(fewer["ends"], MAX_FEWER_NEAR),
            "fast_cards": at_most(faster, MAX_MORE_FAST),
        }
        full = sum(e[1]["occurrences"] >= scorer.FEW_NAMES for e in part)
        enough = len(part) >= CORRECTED_EPISODES and full >= CORRECTED_FULL
        shows.append(
            {
                "show": len(shows) + 1,
                "passes": enough and all(conditions.values()),
                "enough": enough,
                "episodes": len(part),
                "full_episodes": full,
                "conditions": conditions,
                "net_names": pooled["net"],
                "net_95": shown(net),
                "word_error": {"rise_pp": shown(every[0]), "rise_95": shown(every[1])},
                "errors_in_other_words": {"rise_pp": shown(other[0]), "rise_95": shown(other[1])},
                "fewer_near_pp": {k: shown(v) for k, v in fewer.items()},
                "more_fast_pp": shown(faster),
                "times": times,
            }
        )
    complete = not names["episodes_missing"]
    return {
        "passes": complete and len(shows) == CORRECTED_SHOWS and all(s["passes"] for s in shows),
        "complete": complete,
        "enough_shows": len(shows) == CORRECTED_SHOWS,
        "shows": shows,
        "names": names,
    }


def decide_corrections(args):
    cohort, reports = scorer.load(args.cohort), [scorer.load(p) for p in args.reports]
    names = scorer.pool_reports(cohort, reports, MAX_SHOW_NAME_LOSS)
    episodes = [
        (cohort[r["input_sha256"]], r["counts"], check_errors(r.get("errors")), check_times(r.get("times")))
        for r in reports
    ]
    return {"schema": "captionarr-corrections-study-v1", **judge_corrections(names, episodes)}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    t = commands.add_parser("terms", help="make the names of one show from page titles and screened translations")
    t.add_argument("titles", help="JSON file, a list of page titles")
    t.add_argument("inputs", nargs="+", help="folders the tested system is given, one for each episode")
    t.add_argument("--out", required=True, help="new private folder for names.json and sent.json")
    e = commands.add_parser("eligible", help="before listening: which shows have enough names to be decided")
    e.add_argument("--cohort", required=True)
    e.add_argument("--episode", nargs=3, action="append", required=True, metavar=("INPUT", "WITHHELD", "NAMES"))
    e.add_argument("--reference-style", action="append")
    c = commands.add_parser("compare", help="names and other words of a candidate against a baseline, for one episode")
    c.add_argument("baseline")
    c.add_argument("candidate")
    c.add_argument("--input", required=True)
    c.add_argument("--withheld", required=True)
    c.add_argument("--names", required=True, help="names.json of the show")
    c.add_argument("--style", action="append")
    c.add_argument("--reference-style", action="append")
    c.add_argument("--times", action="store_true", help="also starts, ends and fast cards, for decide-corrections")
    d = commands.add_parser("decide", help="apply the six conditions of the plan")
    d.add_argument("reports", nargs="+")
    d.add_argument("--cohort", required=True)
    x = commands.add_parser("decide-corrections", help="apply the conditions of #192 to every show by itself")
    x.add_argument("reports", nargs="+")
    x.add_argument("--cohort", required=True)
    args = parser.parse_args()
    run = {"terms": terms_of_show, "eligible": eligible, "compare": compare, "decide": decide}
    run["decide-corrections"] = decide_corrections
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
