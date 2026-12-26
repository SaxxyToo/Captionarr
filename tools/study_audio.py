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
        if not e["id"] or not e["video"] or not e["reference"] or e["show"] < 1 or e["stream"] < 0 or e["channels"] < 1:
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


def reference_track(data: bytes):
    """The fixed reference ASS file as a :class:`captions.Track` (words only, never printed)."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise InvalidInput("reference_unreadable") from error
    return captions.Track("inside", 0, captions._shown(text, 0.0))


def candidate_ass(words, fps, duration):
    """The default layout of one arm's words as ASS bytes."""
    return render.ass(render.cues(render.shown(words), render.Layout(fps=fps), duration=duration))


def score_words(words, reference_bytes, styles, fps, duration):
    """Counts from score_captions and the set of reference-word numbers matched exactly by this arm."""
    candidate = candidate_ass(words, fps, duration)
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
    """Small counts-only totals for one arm over a list of episode records that hold it."""
    rows = [r for r in records if arm in r]
    if not rows:
        return None
    words = {k: sum(r[arm]["words"][k] for r in rows) for k in ("reference", "wrong", "missing", "extra")}
    errors = words["wrong"] + words["missing"] + words["extra"]
    timed = [r for r in rows if not r.get("offset")]
    agree = {k: sum(r[arm]["agreement"][k] for r in timed) for k in ("starts", "starts_near", "ends", "ends_near")}
    cards = sum(r[arm]["layout"]["cards"] for r in rows)
    fast = sum(r[arm]["layout"]["over_20_per_second"] for r in rows)

    def share(a, b):
        return None if not b else round(100 * a / b, 3)

    return {
        "episodes": len(rows),
        "words": words,
        "wer": share(errors, words["reference"]),
        "starts_near": share(agree["starts_near"], agree["starts"]),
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
    return words, round(time.monotonic() - started, 2)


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
        track = reference_track(reference)
        words, seconds = hear(store, ep, position, seen, recognizer, None, go_on)
        verdict = captions.compare(words, track, captions.windows(duration))
        out = {"id": ep["id"], "show": ep["show"], "offset": ep["offset"], "reference_sha256": ref_digest,
               "reference_result": verdict.result, "reference_share": None if verdict.share is None else round(verdict.share, 3)}
        if verdict.result != "same":
            out["excluded"] = "no_same_reference"
            return out
        if check_only:
            out["t_seconds"] = seconds
            return out
        counts, correct = score_words(words, reference, ep["styles"], ep["fps"], duration)
        out.update({"t": counts, "t_seconds": seconds, "t_correct": len(correct)})
        if ep["id"] in d_ids:
            words_d, sec_d = hear(store, ep, position, seen, recognizer, speech.Treatment(channel="all"), go_on)
            counts_d, correct_d = score_words(words_d, reference, ep["styles"], ep["fps"], duration)
            out.update({"d": counts_d, "d_seconds": sec_d, "d_fixed": len(correct_d - correct),
                        "d_broken": len(correct - correct_d)})
        words_n, sec_n = hear(store, ep, position, seen, recognizer, speech.Treatment(loudness=LOUDNESS), go_on)
        counts_n, correct_n = score_words(words_n, reference, ep["styles"], ep["fps"], duration)
        out.update({"n": counts_n, "n_seconds": sec_n, "n_fixed": len(correct_n - correct),
                    "n_broken": len(correct - correct_n)})
        return out
    finally:
        store.close()
        folder.cleanup()


def parts_path(out, ep_id):
    return pathlib.Path(out).with_name(pathlib.Path(out).name + ".parts") / (ep_id + ".json")


def run(manifest_path, model_folder, out_path, *, check_only=False, device="cuda", recognizer=None, go_on=lambda: None):
    """The whole run; per-episode counts are kept beside OUT so an interruption resumes at the next episode."""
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
            record = json.loads(path.read_text(encoding="utf-8"))
        else:
            try:
                record = run_episode(ep, set(d_ids), recognizer, check_only=check_only, go_on=go_on)
            except InvalidInput as error:
                raise InvalidInput(f"{ep['id']}:{error}") from None
            except Unusable as error:
                raise InvalidInput(f"{ep['id']}:{getattr(error, 'reason', 'unusable')}") from None
            except Exception:
                raise InvalidInput(f"{ep['id']}:failed") from None
            path.write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
        records.append(record)
    kept = [r for r in records if r.get("reference_result") == "same"]
    result = {
        "seed": SEED, "draw": {"n": len(n_ids), "d": len(d_ids)},
        "requested": len(records), "kept": len(kept),
        "excluded": len(records) - len(kept),
        "references": {r["id"]: r["reference_result"] for r in records},
    }
    if not check_only:
        kept_d = [r for r in kept if "d" in r]
        kept_n = [r for r in kept if "n" in r]
        pairs_d = [(r["show"], *delta_parts(r["d"], r["t"])) for r in kept_d]
        pairs_n = [(r["show"], *delta_parts(r["n"], r["t"])) for r in kept_n]
        arms = {"t": summarize(kept, "t"), "t_d": summarize(kept_d, "t"), "d": summarize(kept_d, "d"), "n": summarize(kept_n, "n")}
        result["arms"] = {k: v for k, v in arms.items() if v}
        result["comparisons"] = {
            "d_vs_t": {
                "episodes": len(kept_d),
                "wer_delta_points": None if not arms["d"] else round(arms["d"]["wer"] - arms["t_d"]["wer"], 3),
                "wer_ci95": bootstrap_wer(pairs_d) if pairs_d else None,
                "fixed": sum(r["d_fixed"] for r in kept_d),
                "broken": sum(r["d_broken"] for r in kept_d),
                "seconds": round(sum(r.get("d_seconds", 0) for r in kept_d), 1),
            },
            "n_vs_t": {
                "episodes": len(kept_n),
                "wer_delta_points": None if not arms["n"] else round(arms["n"]["wer"] - arms["t"]["wer"], 3),
                "wer_ci95": bootstrap_wer(pairs_n) if pairs_n else None,
                "fixed": sum(r["n_fixed"] for r in kept_n),
                "broken": sum(r["n_broken"] for r in kept_n),
                "seconds": round(sum(r.get("n_seconds", 0) for r in kept_n), 1),
            },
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
            by_show[str(show)] = entry
        result["by_show"] = by_show
        result["timing"] = {
            "t_seconds": round(sum(r.get("t_seconds", 0) for r in kept), 1),
            "d_seconds": round(sum(r.get("d_seconds", 0) for r in kept), 1),
            "n_seconds": round(sum(r.get("n_seconds", 0) for r in kept), 1),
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
        n_ids, d_ids = draw(load_manifest(args.manifest))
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
