# Benchmark register

No registered Captionarr comparison has been run. One [descriptive record](2026-12-24-first-build.md) exists, without a verdict. A predecessor result or a test with mocks cannot establish speech quality. Review the [quality requirements](../QUALITY.md) and register the experiment before tuning.

## Registered protocols

- [23 December 2026 · v2](2026-12-23-v2.md) defines the comparison design and the [separate listening study](2026-12-23-v2.md#separate-listening-study).
- [Synthetic example v2](examples/synthetic-v2.json) · registration `synthetic-002` · SHA-256 `6cbae758233db417e284ddc98eaf276c355265ddd3575cd7f10f2cbfec6a355a`. This pins a preflight exercise only. No measured result or owner approval is implied.
- [Caption agreement v1](caption-agreement-v1.md) defines the timing and card targets. It adds no registration field.
- [Name lens v1](name-lens-v1.md) splits a paired name result into fixed, broken and kept reference occurrences with an insertion count per arm, and fixes the identity against the exact-name share. It adds no registration field.
- [Archived v1](2026-12-23-v1.md) · [synthetic example v1](examples/synthetic-v1.json) · registration `synthetic-001` · SHA-256 `061178da4041975736df2f5531c20412ad63b39aa82b0d4c3e0d300b5c1e74ec`.

## Prepare an episode without its hidden captions

```sh
ffprobe -v error -show_entries stream=index,codec_type:stream_tags=language,title -of csv=p=0 EPISODE
python3 tools/package_inputs.py EPISODE --audio 2 --translation 3 --reference 4 --input NEW_DIR --withheld OTHER_NEW_DIR
```

The first command lists the streams, the second makes the copy. Give the system under test the `--input` folder only. Leave `--translation` away for the audio-only condition. The scorer opens the other folder after the run, with `reference_for` in [the tool](../../tools/package_inputs.py), which refuses a reference of another episode.

Only the streams you name go in. The translation is written anew from its times, words, line breaks and positions. Notes, comments, effects and header are lost, and style names become `style-1`, `style-2` and so on, so the tested system cannot use a style called "Signs". Add `--speakers` to keep speaker names. The manifest says whether they were kept, so compare only runs made the same way.

**Do not trust a title:** dub captions are sometimes titled just "English". The tool compares the wording and refuses a translation that repeats the reference, wholly or slightly changed. It can still miss a few copied lines among many others, or lines of one or two words with a word added. The withheld `record.json` says how close each translation came. Captions inside the picture stream are refused too, but captions burned into the image are not noticed. Keep both folders private, as they hold real subtitle text.

## Score a finished subtitle

```sh
python3 tools/score_captions.py score FINISHED.ass --input DIR --withheld DIR --names NAMES.json --fps 23.976 > one.json
python3 tools/score_captions.py pool one.json two.json
python3 tools/score_captions.py names BASELINE.ass CANDIDATE.ass --input DIR --withheld DIR --names NAMES.json > names-one.json
python3 tools/score_captions.py pool-names --cohort COHORT.json --max-show-loss 1 names-one.json names-two.json
```

[The scorer](../../tools/score_captions.py) implements the [scorer contract](2026-12-23-v2.md#scorer-contract) and [caption agreement v1](caption-agreement-v1.md). It opens the hidden reference only if it belongs to that input and is unchanged. Reports hold counts, times and digests, and no subtitle text. `pool` adds counts, so call it once for each show and once for all. It gives no intervals and no verdict.

- **Styles.** If a file uses several styles, name the dialogue ones with `--style` for the subtitle and `--reference-style` for the reference. The scorer refuses to guess which style holds signs.
- **Left out.** The subtitle's own marks decide what is a song, a sound description or a speaker label, and none of those are scored. So `left_out` counts these words by reason, for both files. **If the candidate leaves out more words than the baseline, look at them before trusting a lower word error.**
- **Names.** `{"Orrin": ["Orin"]}` lists each name with its other accepted spellings. Without the list, names are unknown. `outside_list` counts other capitalized words in the middle of a sentence.
- **Names of two arms.** `names` counts what a candidate fixed, broke and invented against a baseline, by the rules of [name lens v1](name-lens-v1.md). It handles one episode and writes counts only. `pool-names` joins the episodes of a study, with intervals, a decision for each show against the registered limit, and `passes`. Its cohort file lists **every** episode of the study as `{"input_sha256": {"franchise": "f1", "show": "s1", "source": "e1"}}`; all dubs of one video share a source. All episodes of a show need the same list of names. Two reports on the same reference are refused. The report numbers the shows in the order of their IDs and prints none of the IDs.
- **Speech.** `--speech` takes `[[start_ms, end_ms, "text"]]`, written down by ear. Without it, timing against speech is unknown. Only the edges of an interval have a known time, so a card that begins inside one is not measured.
- **Punctuation and capitals** are compared at words that match, not at wrong ones.
- **Timing** always comes with `starts_left_out` and `ends_left_out` for both files. Read them together, because a short subtitle can be well timed and still miss most cards.
- **Speaker changes** come from the reference's dashes, or from speaker names on neighbouring cards. Where it has neither, a dash of the candidate is not judged.
- **Not measured here:** playback preference, interventions, runtime and spend.

### The test of names before listening

[`tools/study_names.py`](../../tools/study_names.py) belongs to the plan in [#187](https://github.com/saxlabdev/Captionarr/issues/187) and holds its limits. It decides nothing else. Its function `corrections` holds the rule that [#192](https://github.com/saxlabdev/Captionarr/issues/192) tests: which words of a first hearing a second one with names may correct. `compare --times` and `decide-corrections` hold its limits, and decide every show by itself.

- `terms` makes the names of one show from the titles of its character pages and the translations in its packaged inputs. It never opens a reference. The folder it writes holds names and is private: `names.json` for scoring, `sent.json` with the order of the show and of each episode, uncut.
- `eligible` counts, before any listening, which shows have enough names to be decided. It numbers the shows in the order of their IDs, as `pool-names` does.
- `compare` writes the report of `names` for one episode and adds the errors in other words. `inserted_at_a_name` tells how many inserted names lie where the reference has a name. These can be parts of a name that is there, so inserted names do not prove invented dialogue.
- `decide` applies the six conditions. What is missing or unknown does not pass.

### The test of signs and lyrics

[`tools/study_signs.py`](../../tools/study_signs.py) belongs to part 3 of [#195](https://github.com/saxlabdev/Captionarr/issues/195) and holds its limits. Everything it writes holds subtitle text and is private. What `score` prints does not.

- `draw` takes a video, and the subtitle and the trace of its run with `--signs`. It chooses the lines to judge, mixes them, and writes a sheet without the program's answer and a separate key. A trace of other lines or of another version of the reader is refused, and so is any other subtitle than the one that this run published: the trace holds the digest of that file.
- **An older folder cannot be scored.** `count` and `score` refuse one from before the second sheet and the comparison by eye.
- **The judges are named before any sheet is answered.** Nobody who judges opens a key. The second judge gets only `*.second.json`, and never the first answers.
- **Every episode counts once.** The key holds the fingerprint of the picture, which is not printed and not in the sheet. The same picture under a second name is refused by all three commands, and so is a key without one. The same episode encoded again has another fingerprint, so the list of episodes still has to be checked by hand.
- `count` tells how many shows, episodes and lines of each kind there are, and what was left out for which reason. It needs no answers, so it can be posted before judging.
- `score` weighs every judged line by how many lines of its kind the episode has. It checks all six limits, and needs every answer for that.
- **The second judge's lines are chosen by `draw`:** a tenth of every sheet, and at least one. All of them have to be answered, in any order, with their number, times and text unchanged. Agreement is reported separately and does not affect the verdict.
- **By eye:** `*.eyes.json` is answered last, because it tells what some lines were taken for.
  - It lists *every* lyric that was left out as already in the dialogue, with the dialogue around it. The answer is `held` if the dialogue has the words of that line, else `not held`.
  - It names up to three moments of the episode. The seed chooses them, first among the lines at the top that are up together with dialogue, at the middle of that time. Each is drawn 720 and 1080 lines high from the video itself. The answer is `not fine` if in either picture a letter with its outline is not whole inside the frame, or meets or covers a letter of the dialogue or its outline. Else it is `fine`.
- **The dialogue stays as it was:** after publishing, the demo compares the dialogue lines of the file with those of the same subtitle without signs, byte for byte. `count` tells for how many episodes they differ (`other_dialogue`), and one such episode fails the test.
- **The interval** shows how much shows differ. It does not hold the error from judging only some lines of an episode.
- **"Cannot tell"** is left out of the shares, and the lines that were told stand for all lines of their kind in that episode. So it assumes that the unclear lines are like the clear ones. Their number is printed. If nobody could tell any line of a kind, there is no pass.

## Run accounting

[Run accounting v1](run-v1.md) reconciles scheduled requests against reported build evidence. The [mixed synthetic run](examples/run-v1.json) deliberately includes incomplete work and exclusions. It is a test of the report format only.

## Predecessor replay

[Two DubTitlerr versions on the same made-up episodes](predecessor-replay.md) show a known failure and its safe result. It compares states only, no captions are scored.

## Descriptive records

These measure without comparing under a protocol. They give no verdict.

| Record | What | Episodes | Word error |
| --- | --- | --- | --- |
| [First complete build](2026-12-24-first-build.md) | Captionarr `a1c085b` beside stored DubTitlerr results | 60 requested from 11 tuned shows, 56 scored, 3 not packaged, 1 held | 9.44% and 6.10% |

## Development tests

These decide whether an idea is worth building. They use shows already used for tuning and prove nothing about new ones.

| Record | Question | Episodes | Outcome |
| --- | --- | --- | --- |
| [Start times](2026-12-24-start-times.md) | Can the sound, or a fixed shift, correct early starts? | 56 from 11 tuned shows | Neither passes. Starts 46.40%, 69.00% and 71.13%, but too many more fast cards |
| [Whole shift](2026-12-24-whole-shift.md) | Does it help to show every subtitle later, with its end? | 60 requested from 11 tuned shows, 56 scored, 3 not packaged, 1 held | Does not pass. Starts 46.40% to 65.56%, ends 53.27% to 51.26% |
| [Word aligner](2026-12-24-word-aligner.md) | Does a second model that matches the words to the sound help? | 60 requested from 11 tuned shows, 56 scored, 3 not packaged, 1 held | Does not pass. Starts 46.40% to 78.26%, ends 53.27% to 61.19%, but one show loses 20.40 points of ends |
| [Second listen](2026-12-25-second-listen.md) | Does hearing long gaps once more recover missed lines? | 60 requested from 11 tuned shows, 56 heard, 3 not packaged, 1 held; verdict on 54 with a translation | Does not pass. Word error 9.28% to 9.43% for all gaps and 9.27% for those with detected speech, and only 43% and 57% of the added words fit the captions |
| [Mark for review](2026-12-25-review-mark.md) | Can detected speech and a translated line point a person to missed speech? | 32 drawn from 8 used shows, 32 scored | Does not pass. 23 of 41 marks right (56%), but the interval from 24% to 89% goes below the limit of 35%, and one show had only wrong marks |
| [Longer stay](2026-12-25-longer-stay.md) | Should a subtitle stay 0.5 s after its last word instead of 0.3 s? | 93 episodes with stored words from 13 used shows, 93 scored | Does not pass. Ends 65.67% to 60.68%, 8 of 13 shows lose more than 2 points, and fast cards rise from 6.95% to 7.35%. The stay remains 0.3 s |
| [Scene ends](2026-12-26-scene-ends.md) | Should a subtitle end at a scene change when its last word is over? | 93 episodes from 13 used shows, 9 left out for an offset; 52 looked at, 32 tested | Does not pass. Captions of the first six shows end at a cut 6.5 times as often as by chance, but on six others the rule helps four and harms two (ends 59.90% to 60.66%), and fast cards rise from 6.01% to 6.74% |
| [Audio treatments](2026-12-26-audio-treatments.md) | Does the all-channel downmix or one loudness gain give better subtitles? | 51 drawn from 13 used shows, 44 kept, 7 doubtful; 26 for the downmix (7 shows), 44 for loudness (12 shows) | Both rejected. Downmix word error 8.34% to 11.11% (+2.765, 1.186 to 4.691) and starts 79.82% to 65.14%; loudness 8.74% to 9.28% (+0.538, −0.146 to 1.221), failing the guard |
| [Speaker changes](2026-12-26-speaker-changes.md) | Can the translation in the video tell where somebody else speaks? | 93 episodes from 13 used shows, 1 without a translation; 21 tell it often | No verdict, not scored: at most 46 subtitles would get two dashes, and 100 are needed. Today's layout already parts 96.7% of the told changes |
| [Names first](2026-12-25-names-first.md) | Does the recogniser do better when it is given names before it listens? | 60 requested from 11 tuned shows, 3 not packaged, 1 held, 2 without a translation; verdict on 54 | Does not pass. Names right 63.5% to 87.6% with a list for the show and 89.3% with one for the episode, but invented names rise from 125 to 884 and 1,190 |
| [Name corrections](2026-12-25-name-corrections.md) | Does it help to take only the corrections at names from a second hearing? | 38 requested from 2 used shows, 1 without a single track of dub captions; verdict on 37 | Passes in both shows. Names right 35.9% to 85.7% and 69.7% to 85.9%, invented names from 7 to 9 and 16 to 21. May be built, off by default |

## Tests on unused shows

| Record | Question | Episodes | Outcome |
| --- | --- | --- | --- |
| [Starts from the sound](2026-12-25-sound-starts.md) | Does skipping the quiet beginning of a word help on shows that had no part in it? | 8 drawn from 2 unused shows, 8 scored | Passes. Starts 46.39% to 78.27%, ends 66.73% to 74.24%, fast cards 4.76% to 6.02%. The default since 25 December 2026 by the owner's decision; the blind playback was stopped without a verdict |

## Reviewed comparisons

Append one dated row for each reviewed comparison.

| Run ID | Revision pair | Population and exclusions | Outcome | Record |
| --- | --- | --- | --- | --- |

Before planning a run, read [what DubTitlerr already tested](predecessor-results.md). Those results are leads and do not belong in this register.

## Record for each run

- Give the hypothesis, primary measure, approved tolerance and rejection rule fixed before comparison.
- Record paired commits, scorer, model, actual settings, glossary revision, device class and data split. Use synthetic show IDs. Keep raw inputs private.
- Reconcile requests, outcomes and score eligibility. Include reference-free checks separately.
- Report per-show deltas and denominators, uncertainty, blind playback preference, timing tails, false dashes, omissions, review burden, latency and cost.
- State failures, evidence limits, disposition, independent reviewer and rollback trigger. Link the issue and PR. Record disputed labels without deleting inconvenient results.
