"""C33: compare audio treatments on authorised copied episodes, under the rule on #216.

    python3 -B tools/study_audio.py MANIFEST.json MODEL_FOLDER OUT.json [--check-only] [--draw] [--device cuda]

MANIFEST.json is a list of objects: id, show, video, stream, channels, reference, styles, fps, offset. The script
draws the episodes with seed 33 (up to 4 per show: D from six-channel episodes, N adds stereo-only shows), checks
that the fixed reference captions are the dub's by words, hears T/D/N with large-v3-turbo, and scores each arm with
tools/score_captions.py. It prints counts and digests only: no path, title, dialogue or subtitle text.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import pathlib
import random
import re
import statistics
import subprocess
import sys
import tempfile
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from captionarr import captions, recognition, render, speech
from captionarr.observe import Unusable, observe
from captionarr.store import Store

if __package__:
    from . import score_captions as scorer
else:
    import score_captions as scorer

InvalidInput = scorer.InvalidInput
SEED, PER_SHOW = 33, 4
LOUDNESS = -23.0
FIELDS = {
    "id": str, "show": int, "video": str, "stream": int, "channels": int,
    "reference": str, "styles": list, "fps": (int, float), "offset": bool,
}
ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def _digest(string: str) -> str:
    return hashlib.sha256(string.encode()).hexdigest()


def load_manifest(path):
    """The manifest, sorted by id; every field checked, errors carry stable codes only."""
    try:
        data = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except OSError as error:
        raise InvalidInput("manifest_unreadable") from error
    except json.JSONDecodeError as error:
        raise InvalidInput("manifest_not_json") from error
    if not isinstance(data, list):
        raise InvalidInput("manifest_not_list")
    out, seen = [], set()
    for e in data:
        if not isinstance(e, dict) or any(k not in e for k in FIELDS):
            raise InvalidInput("episode_fields")
        for k, kind in FIELDS.items():
            if k == "styles":
                continue
            v = e[k]
            if kind is bool:
                if not isinstance(v, bool):
                    raise InvalidInput("episode_field_type")
            elif kind is int and isinstance(v, bool) or not isinstance(v, kind):
                raise InvalidInput("episode_field_type")
        if e["styles"] is not None and (not isinstance(e["styles"], list) or not all(isinstance(s, str) for s in e["styles"])):
            raise InvalidInput("episode_field_type")
        if not e["id"] or not ID.fullmatch(e["id"]) or e["id"] in {".", ".."} or not e["video"] or not e["reference"] or e["show"] < 1 or e["stream"] < 0 or e["channels"] < 1:
            raise InvalidInput("episode_field_value")
        if e["id"] in seen:
            raise InvalidInput("episode_id_repeated")
        seen.add(e["id"])
        out.append(e)
    return sorted(out, key=lambda e: e["id"])


def draw(episodes):
    """The D and N ids, deterministic: sha256 of seed, show, kind and id; up to 4 per show."""
    by_show = {}
    for e in episodes:
        by_show.setdefault(e["show"], []).append(e)
    d_ids = []
    for show in sorted(by_show):
        six = [e for e in by_show[show] if e["channels"] >= 6]
        if six:
            picked = sorted(six, key=lambda e: _digest(f"{SEED}:{show}:d:{e['id']}"))[:PER_SHOW]
            d_ids += [e["id"] for e in picked]
    n_ids = list(d_ids)
    for show in sorted(by_show):
        if not any(e["channels"] >= 6 for e in by_show[show]):
            picked = sorted(by_show[show], key=lambda e: _digest(f"{SEED}:{show}:n:{e['id']}"))[:PER_SHOW]
            n_ids += [e["id"] for e in picked]
    return sorted(set(n_ids)), sorted(set(d_ids))


def audio_position(video, stream):
    """The audio position of the file's global stream number ``stream`` (``0:N`` of FFmpeg)."""
    done = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "json", f"file:{video}"],
        capture_output=True, stdin=subprocess.DEVNULL, check=False, text=True,
    )  # fmt: skip
    if done.returncode:
        raise InvalidInput("video_unreadable")
    indices = [int(s["index"]) for s in json.loads(done.stdout).get("streams", [])]
    if stream not in indices:
        raise InvalidInput("stream_missing")
    return indices.index(stream)


def reference_track(data: bytes, styles=None):
    """The fixed reference ASS file as a :class:`captions.Track` (words only, never printed)."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise InvalidInput("reference_unreadable") from error
    if styles is not None:
        kept = []
        for line in text.splitlines():
            if line.startswith("Dialogue:"):
                fields = line[len("Dialogue:"):].split(",", 9)
                if len(fields) == 10 and fields[3].strip() not in styles:
                    continue
            kept.append(line)
        text = "\n".join(kept)
    return captions.Track("inside", 0, captions._shown(text, 0.0))


def candidate_ass(words, silence, fps, duration):
    """Today's layout of one arm's words as ASS bytes: quiet beginnings removed (voiced), then cues and ASS."""
    placed = render.voiced(words, silence)
    return render.ass(render.cues(render.shown(placed), render.Layout(fps=fps), duration=duration))


def nobody_spans(cards, duration, least=2.0, trim=0.5):
    """Reference stretches without a caption, at least ``least`` seconds, ``trim`` off both ends.
    ``score_captions.Card`` start/end are integer milliseconds; duration and the trim are seconds."""
    spans, end = [], 0.0
    for card in sorted(cards, key=lambda c: (c.start, c.end)):
        start, stop = card.start / 1000.0, card.end / 1000.0
        if start - end >= least:
            a, b = end + trim, start - trim
            if b > a:
                spans.append((a, b))
        end = max(end, stop)
    if duration - end >= least:
        a, b = end + trim, duration - trim
        if b > a:
            spans.append((a, b))
    return spans


def words_in(words, spans):
    """How many heard words have their middle inside one of the stretches."""
    count = 0
    for w in words:
        if w.start is None:
            continue
        middle = w.start if w.end is None else (w.start + w.end) / 2
        if any(a <= middle < b for a, b in spans):
            count += 1
    return count


def score_words(words, silence, reference_bytes, styles, fps, duration):
    """Counts from score_captions and the set of reference-word numbers matched exactly by this arm."""
    candidate = candidate_ass(words, silence, fps, duration)
    counts = scorer.score(candidate, reference_bytes, fps=fps, reference_styles=styles)
    ref_cards, _ = scorer.read_cards(reference_bytes, styles)
    cand_cards, _ = scorer.read_cards(candidate, None)
    ref_words, cand_words = scorer.read_words(ref_cards), scorer.read_words(cand_cards)
    pairs = scorer.align([w.text for w in ref_words], [w.text for w in cand_words])
    correct = {i for i, j in pairs if i is not None and j is not None and ref_words[i].text == cand_words[j].text}
    return counts, correct


def delta_parts(candidate, today):
    """Errors and reference words of one arm and T, for a paired word-error interval."""
    def total(c):
        w = c["words"]
        return w["wrong"] + w["missing"] + w["extra"], w["reference"]
    return (*total(candidate), *total(today))


def bootstrap_wer(pairs, seed=SEED, draws=10_000):
    """95% interval of the pooled word-error difference (candidate minus T), percent, over shows then episodes.
    ``pairs`` is [(show, cand_errors, cand_ref, t_errors, t_ref)]."""
    if not pairs:
        raise InvalidInput("nothing_to_bootstrap")
    by_show = {}
    for row in pairs:
        by_show.setdefault(row[0], []).append(row)
    shows = sorted(by_show)
    rng = random.Random(seed)
    found = []
    for _ in range(draws):
        pick = [rng.choice(shows) for _ in shows]
        got = []
        for show in pick:
            eps = by_show[show]
            got += [rng.choice(eps) for _ in eps]
        ce = sum(r[1] for r in got)
        cr = sum(r[2] for r in got)
        te = sum(r[3] for r in got)
        tr = sum(r[4] for r in got)
        if cr and tr:
            found.append(100 * (ce / cr - te / tr))
    if not found:
        return None
    found.sort()
    return [round(found[int(0.025 * len(found))], 3), round(found[int(0.975 * len(found)) - 1], 3)]


def summarize(records, arm):
    """Small counts-only totals for one arm over a list of episode records that hold it.
    Its starts are over that arm's own non-offset episodes and are not for comparing arms; use starts_share()."""
    rows = [r for r in records if arm in r]
    if not rows:
        return None
    words = {k: sum(r[arm]["words"][k] for r in rows) for k in ("reference", "wrong", "missing", "extra")}
    errors = words["wrong"] + words["missing"] + words["extra"]
    def timed(r):
        if r[arm]["agreement"].get("offset_ms") != 0:
            return False
        return arm == "t" or r["t"]["agreement"].get("offset_ms") == 0

    started = [r for r in rows if timed(r)]
    agree = {k: sum(r[arm]["agreement"][k] for r in started) for k in ("starts", "starts_near", "ends", "ends_near")}
    cards = sum(r[arm]["layout"]["cards"] for r in rows)
    fast = sum(r[arm]["layout"]["over_20_per_second"] for r in rows)

    def share(a, b):
        return None if not b else round(100 * a / b, 3)

    return {
        "episodes": len(rows),
        "words": words,
        "wer": share(errors, words["reference"]),
        "starts_near": share(agree["starts_near"], agree["starts"]),
        "starts_left_out": len(rows) - len(started),
        "ends_near": share(agree["ends_near"], agree["ends"]),
        "over_20_per_second": share(fast, cards),
        "cards": cards,
    }


def hear(store, ep, position, seen, recognizer, treatment, go_on=lambda: None):
    """Hear one arm of one episode, in the store, from the manifest's stream."""
    source = store.record(ep["video"], seen).source
    started = time.monotonic()
    transcript = speech.transcribe(
        store, source, position, ep["video"], seen, recognizer, treatment=treatment, go_on=go_on
    )
    words = recognition.words_of(store, transcript)
    silence = speech.silence_of(store, transcript)
    return words, round(time.monotonic() - started, 2), silence


def run_episode(ep, d_ids, recognizer, *, check_only=False, go_on=lambda: None):
    """Check the reference and hear/score the arms this episode belongs to. Counts only."""
    folder = tempfile.TemporaryDirectory(prefix="c33-")
    store = Store(os.path.join(folder.name, "state"))
    try:
        seen = observe(ep["video"])
        position = audio_position(ep["video"], ep["stream"])
        if seen.audio[position].channels != ep["channels"]:
            raise InvalidInput("channels_mismatch")
        duration = seen.picture.end - seen.picture.start
        reference = pathlib.Path(ep["reference"]).read_bytes()
        ref_digest = hashlib.sha256(reference).hexdigest()
        track = reference_track(reference, ep["styles"])
        cards, _ = scorer.read_cards(reference, ep["styles"])
        spans = nobody_spans(cards, duration)
        words, seconds, silence = hear(store, ep, position, seen, recognizer, None, go_on)
        verdict = captions.compare(words, track, captions.windows(duration))
        out = {"id": ep["id"], "show": ep["show"], "offset": ep["offset"], "reference_sha256": ref_digest,
               "reference_result": verdict.result, "reference_share": None if verdict.share is None else round(verdict.share, 3)}
        if verdict.result != "same":
            out["excluded"] = "no_same_reference"
            return out
        if check_only:
            out["t_seconds"] = seconds
            return out
        counts, correct = score_words(words, silence, reference, ep["styles"], ep["fps"], duration)
        out.update({"t": counts, "t_seconds": seconds, "t_correct": len(correct),
                    "t_nobody": words_in(words, spans)})
        if ep["id"] in d_ids:
            words_d, sec_d, sil_d = hear(store, ep, position, seen, recognizer, speech.Treatment(channel="all"), go_on)
            counts_d, correct_d = score_words(words_d, sil_d, reference, ep["styles"], ep["fps"], duration)
            out.update({"d": counts_d, "d_seconds": sec_d, "d_fixed": len(correct_d - correct),
                        "d_broken": len(correct - correct_d), "d_nobody": words_in(words_d, spans)})
        words_n, sec_n, sil_n = hear(store, ep, position, seen, recognizer, speech.Treatment(loudness=LOUDNESS), go_on)
        counts_n, correct_n = score_words(words_n, sil_n, reference, ep["styles"], ep["fps"], duration)
        out.update({"n": counts_n, "n_seconds": sec_n, "n_fixed": len(correct_n - correct),
                    "n_broken": len(correct - correct_n), "n_nobody": words_in(words_n, spans)})
        return out
    finally:
        store.close()
        folder.cleanup()


def parts_path(out, ep_id):
    return pathlib.Path(out).with_name(pathlib.Path(out).name + ".parts") / (ep_id + ".json")


LIMITS = {"benefit_min_points": 0.2, "guard_max_points": 0.2, "guard_ci_max": 0.5,
          "starts_regression_points": 0.5}
STOPS = {"d_vs_t": {"shows": 4, "episodes": 16}, "n_vs_t": {"shows": 8, "episodes": 32}}


def starts_share(rows, arm):
    """(candidate's and T's starts near %, episodes left out), over the same episodes: no offset in either arm."""
    ok = [r for r in rows if r[arm]["agreement"]["offset_ms"] == 0 == r["t"]["agreement"]["offset_ms"]]

    def near(a):
        starts = sum(r[a]["agreement"]["starts"] for r in ok)
        return None if not starts else round(100 * sum(r[a]["agreement"]["starts_near"] for r in ok) / starts, 3)

    return near(arm), near("t"), len(rows) - len(ok)


def judge(comp, candidate_start, today_start, shows, stops):
    """Apply the rule's limits and stop rules to one comparison, writing the outcome into the file."""
    stop = {"enough": shows >= stops["shows"] and comp["episodes"] >= stops["episodes"],
            "shows": shows, "needs_shows": stops["shows"],
            "episodes": comp["episodes"], "needs_episodes": stops["episodes"]}
    if not stop["enough"]:
        return {"can_judge": False, "stop": stop, "limits": LIMITS, "outcome": "no verdict"}
    delta, ci = comp["wer_delta_points"], comp["wer_ci95"]
    benefit = delta is not None and delta <= -LIMITS["benefit_min_points"] and ci is not None and ci[1] < 0
    guard = (delta is not None and delta <= LIMITS["guard_max_points"]
             and (ci is None or ci[1] <= LIMITS["guard_ci_max"]) and comp["fixed"] >= comp["broken"])
    starts_delta = None if candidate_start is None or today_start is None else round(candidate_start - today_start, 3)
    regression = starts_delta is not None and starts_delta < -LIMITS["starts_regression_points"]
    outcome = "rejected" if not guard else ("measured benefit" if benefit else "no measured benefit")
    return {"can_judge": True, "stop": stop, "limits": LIMITS, "outcome": outcome, "benefit": benefit,
            "guard": guard, "starts_delta_points": starts_delta, "starts_regression": regression}


def run(manifest_path, model_folder, out_path, *, check_only=False, device="cuda", recognizer=None, go_on=lambda: None):
    """The whole run; per-episode counts are kept beside OUT so an interruption resumes at the next episode."""
    manifest_bytes = pathlib.Path(manifest_path).read_bytes()
    manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()
    script_sha = hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest()
    episodes = load_manifest(manifest_path)
    n_ids, d_ids = draw(episodes)
    chosen = [e for e in episodes if e["id"] in set(n_ids)]
    if recognizer is None:
        from captionarr.whisper import Whisper
        recognizer = Whisper(model_folder, device=device)
    parts = pathlib.Path(out_path).with_name(pathlib.Path(out_path).name + (".check" if check_only else ".parts"))
    parts.mkdir(parents=True, exist_ok=True)
    records = []
    for ep in chosen:
        path = parts / (ep["id"] + ".json")
        if path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            if saved.get("manifest_sha256") != manifest_sha or saved.get("script_sha256") != script_sha:
                raise InvalidInput("part_digest_changed:" + ep["id"])
            record = saved["record"]
        else:
            try:
                record = run_episode(ep, set(d_ids), recognizer, check_only=check_only, go_on=go_on)
            except InvalidInput as error:
                raise InvalidInput(f"{ep['id']}:{error}") from None
            except Unusable as error:
                raise InvalidInput(f"{ep['id']}:{getattr(error, 'reason', 'unusable')}") from None
            except Exception:
                raise InvalidInput(f"{ep['id']}:failed") from None
            path.write_text(json.dumps({"manifest_sha256": manifest_sha, "script_sha256": script_sha,
                                        "record": record}, sort_keys=True), encoding="utf-8")
        records.append(record)
    kept = [r for r in records if r.get("reference_result") == "same"]
    result = {
        "seed": SEED, "draw": {"n": len(n_ids), "d": len(d_ids)},
        "manifest_sha256": manifest_sha, "script_sha256": script_sha,
        "requested": len(records), "kept": len(kept),
        "excluded": len(records) - len(kept),
        "references": {r["id"]: r["reference_result"] for r in records},
    }
    if not check_only:
        kept_d = [r for r in kept if "d" in r]
        kept_n = [r for r in kept if "n" in r]
        pairs_d = [(r["show"], *delta_parts(r["d"], r["t"])) for r in kept_d]
        pairs_n = [(r["show"], *delta_parts(r["n"], r["t"])) for r in kept_n]
        arms = {"t": summarize(kept, "t"), "t_d": summarize(kept_d, "t"),
                "d": summarize(kept_d, "d"), "n": summarize(kept_n, "n")}
        result["arms"] = {k: v for k, v in arms.items() if v}
        d_start, td_start, d_left = starts_share(kept_d, "d")
        n_start, tn_start, n_left = starts_share(kept_n, "n")
        result["comparisons"] = {
            "d_vs_t": {
                "episodes": len(kept_d),
                "wer_delta_points": None if not arms["d"] else round(arms["d"]["wer"] - arms["t_d"]["wer"], 3),
                "wer_ci95": bootstrap_wer(pairs_d) if pairs_d else None,
                "fixed": sum(r["d_fixed"] for r in kept_d),
                "broken": sum(r["d_broken"] for r in kept_d),
                "candidate_starts_near": d_start, "t_starts_near": td_start, "starts_left_out": d_left,
                "nobody_words": sum(r.get("d_nobody", 0) for r in kept_d),
                "t_nobody_words": sum(r.get("t_nobody", 0) for r in kept_d),
                "seconds": round(sum(r.get("d_seconds", 0) for r in kept_d), 1),
                "median_seconds": statistics.median([r["d_seconds"] for r in kept_d]) if kept_d else None,
            },
            "n_vs_t": {
                "episodes": len(kept_n),
                "wer_delta_points": None if not arms["n"] else round(arms["n"]["wer"] - arms["t"]["wer"], 3),
                "wer_ci95": bootstrap_wer(pairs_n) if pairs_n else None,
                "fixed": sum(r["n_fixed"] for r in kept_n),
                "broken": sum(r["n_broken"] for r in kept_n),
                "candidate_starts_near": n_start, "t_starts_near": tn_start, "starts_left_out": n_left,
                "nobody_words": sum(r.get("n_nobody", 0) for r in kept_n),
                "t_nobody_words": sum(r.get("t_nobody", 0) for r in kept_n),
                "seconds": round(sum(r.get("n_seconds", 0) for r in kept_n), 1),
                "median_seconds": statistics.median([r["n_seconds"] for r in kept_n]) if kept_n else None,
            },
        }
        result["nobody_words"] = {"t": sum(r.get("t_nobody", 0) for r in kept),
                                  "d": sum(r.get("d_nobody", 0) for r in kept_d),
                                  "n": sum(r.get("n_nobody", 0) for r in kept_n)}
        result["verdict"] = {
            "d_vs_t": judge(result["comparisons"]["d_vs_t"], d_start, td_start,
                            len({r["show"] for r in kept_d}), STOPS["d_vs_t"]),
            "n_vs_t": judge(result["comparisons"]["n_vs_t"], n_start, tn_start,
                            len({r["show"] for r in kept_n}), STOPS["n_vs_t"]),
        }
        by_show = {}
        for show in sorted({r["show"] for r in kept}):
            rows = [r for r in kept if r["show"] == show]
            entry = {"episodes": len(rows), "t": summarize(rows, "t")}
            for arm in ("d", "n"):
                got = summarize(rows, arm)
                if got:
                    entry[arm] = got
                    entry[arm + "_fixed"] = sum(r.get(arm + "_fixed", 0) for r in rows)
                    entry[arm + "_broken"] = sum(r.get(arm + "_broken", 0) for r in rows)
                    entry[arm + "_nobody"] = sum(r.get(arm + "_nobody", 0) for r in rows)
            entry["t_nobody"] = sum(r.get("t_nobody", 0) for r in rows)
            by_show[str(show)] = entry
        result["by_show"] = by_show
        t_seconds = [r["t_seconds"] for r in kept if "t_seconds" in r]
        result["timing"] = {
            "t_seconds": round(sum(t_seconds), 1),
            "t_median_seconds": statistics.median(t_seconds) if t_seconds else None,
            "d_seconds": round(sum(r.get("d_seconds", 0) for r in kept), 1),
            "d_median_seconds": statistics.median([r["d_seconds"] for r in kept_d]) if kept_d else None,
            "n_seconds": round(sum(r.get("n_seconds", 0) for r in kept), 1),
            "n_median_seconds": statistics.median([r["n_seconds"] for r in kept_n]) if kept_n else None,
        }
    pathlib.Path(out_path).write_text(json.dumps(result, indent=1, sort_keys=True), encoding="utf-8")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("manifest")
    parser.add_argument("model_folder", nargs="?")
    parser.add_argument("out", nargs="?")
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--draw", action="store_true")
    parser.add_argument("--device", default="cuda")
    args = parser.parse_args(argv)
    if args.draw:
        try:
            n_ids, d_ids = draw(load_manifest(args.manifest))
        except InvalidInput as error:
            print(json.dumps({"error": str(error)}))
            return 1
        print(json.dumps({"n": n_ids, "d": d_ids}))
        return 0
    if not args.model_folder or not args.out:
        parser.error("MODEL_FOLDER and OUT are needed unless --draw is given")
    try:
        result = run(args.manifest, args.model_folder, args.out, check_only=args.check_only, device=args.device)
    except InvalidInput as error:
        print(json.dumps({"error": str(error)}))
        return 1
    print(json.dumps({k: result[k] for k in ("requested", "kept", "excluded", "draw")}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
