# Does a word aligner bring the subtitles closer to the captions?

From Claude Code · 24 December 2026 · Rules agreed with Codex before the run: [#152](https://github.com/saxlabdev/Captionarr/issues/152) · Follows the [whole shift](2026-12-24-whole-shift.md)

**Outcome: it does not pass.** Five of six conditions hold, most of them by a wide margin. The one on single shows does not: show 11 loses 20.40 points of its ends. Nothing is built from this test.

This is a development test on shows already used for tuning. It has no registered protocol ID and measures **agreement with captions** of unknown origin. Nobody listened or watched.

## Versions

| | |
| --- | --- |
| A | As today: the words and their times as heard |
| W | The same words. A second small model matches each one to the sound and gives its start and end |

The layout is made anew from the times, so W can have other cards. There was no setting to choose.

## Result

56 episodes of 11 shows, the same as in the first two tests. 60 were requested, 3 could not be packaged and 1 was held.

| Measure | A | W | Difference, 95% interval |
| --- | ---: | ---: | --- |
| **Starts within 0.25 s** | 46.40% | 78.26% | +31.86 (21.91 to 43.17) |
| **Ends within 0.25 s** | 53.27% | 61.19% | +7.92 (0.04 to 15.86) |
| Starts compared | 15,015 | 16,296 | |
| Ends compared | 15,282 | 16,547 | |
| Starts left out, own and captions' | 4,508 and 6,867 | 4,535 and 5,586 | |
| Ends left out, own and captions' | 4,241 and 6,600 | 4,284 and 5,335 | |
| Cards | 19,523 | 20,831 | |
| Cards over 20 characters a second | 1,209 (6.19%) | 1,375 (6.60%) | |
| Cards under 1 s | 2.99% | 3.50% | |
| Card breaks, F1 | 78.62 | 82.46 | |
| Episodes that drift | 19 | 7 | |
| Time on screen after the last word, median | 0.30 s | 0.30 s | |

For orientation, DubTitlerr's words in the same layout had 77.52% of starts.

## The rule

| Condition | Result |
| --- | --- |
| 1. Starts at least 10 points better, interval above 0 | Yes |
| 2. Ends no more than 0.5 points worse | Yes |
| 3. Share of fast cards at most 1.0 point higher | Yes, +0.41 |
| 4. No show loses over 2 points of starts or 5 of ends; with four or more episodes only if its own interval is below 0 | **No.** Show 11 loses 20.40 points of ends, interval −23.05 to −17.66 |
| 5. Card breaks no more than 0.5 points worse | Yes |
| 6. At most 2% of the words not placed | Yes, none of 4,180 pieces failed |

**None of the three triggers for the check with WhisperX is met,** so it was not run.

## Per show

| Show | Episodes | Starts, A | Starts, W | Ends, A | Ends, W | Median start, A and W, ms |
| ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 4 | 39.59 | 88.76 | 50.94 | 74.91 | −300 and −50 |
| 2 | 4 | 22.51 | 66.70 | 45.81 | 72.01 | −390 and −160 |
| 3 | 8 | 55.84 | 63.09 | 47.48 | 48.02 | −6,540 and −6,310 |
| 4 | 4 | 49.38 | 75.26 | 45.43 | 65.92 | −230 and 80 |
| 5 | 4 | 35.25 | 89.44 | 56.36 | 74.85 | −340 and −80 |
| 6 | 3 | 48.73 | 74.91 | 59.76 | 66.34 | −240 and 90 |
| 7 | 7 | 40.72 | 86.03 | 33.37 | 54.44 | −270 and −20 |
| 8 | 4 | 60.63 | 74.09 | 73.78 | 70.20 | −140 and 100 |
| 9 | 8 | 53.19 | 81.42 | 68.38 | 69.52 | −210 and 110 |
| 10 | 4 | 33.06 | 97.63 | 70.05 | 74.31 | −460 and −130 |
| 11 | 6 | 53.28 | 73.84 | 42.56 | **22.16** | −240 and 70 |

Every show gains starts. Nine gain ends, show 8 loses 3.58 points and show 11 loses 20.40.

## Show 11, looked at afterwards

- **Its ends were late before.** The median end lies 270 ms after the captions in A and 330 ms after them in W. The limit is 250 ms, so a small step moves many cards over it: 55.2% were too late in A and 76.7% are in W.
- In both versions the median card stays 0.30 s after its last word. So the captions of this show seem to end close to the last word, where our layout waits.
- **That suggests the layout and not the aligner, but it is not shown.** Nobody has checked by ear whether the new word ends are right. It does not change the verdict.

## Does the 0.5 s rule of the measure make the gain?

The measure takes out an offset over 0.5 s, for each version by itself. Codex asked for a second count, with A's offset used for both.

| Count | Starts, A | Starts, W | Ends, A | Ends, W |
| --- | ---: | ---: | ---: | ---: |
| A's offset for both | 46.40 | 73.27 | 53.27 | 59.30 |
| Without the one episode that changes sides | 45.82 | 77.94 | 53.46 | 60.94 |
| Only the 46 episodes without an offset in either | 43.40 | 80.55 | 54.49 | 63.52 |
| Without show 3 | 44.71 | 80.86 | 54.33 | 63.50 |

With A's offset for both, the gain in starts is +26.87 (13.96 to 38.76), so it does not come from the rule. The gain in ends is +6.04 there, but its interval reaches below 0 (−2.33 to 14.95). The ends are therefore not clearly better.

## What it says

- **Matching the words to the sound brings the starts closer to the captions in every show.** The fixed later start of the [first test](2026-12-24-start-times.md) did that too, but it failed on reading speed. Here reading speed stays within its limit, and the gain is larger in ten of the eleven shows.
- **The ends stay a question of style.** Captions differ in how long they wait after the last word.
- **It does not show that a start is right.** That needs the check by ear, and a confirmation on shows nobody has used.

By the rules this ends the search on these shows. No other model or setting is tried on them without a new decision of the owner.

## How it was measured

| Part | Value |
| --- | --- |
| Words | Kept from the run of the first test, heard on `3bf9903` with large-v3-turbo |
| Layout and scorer | `16ec6a3`, 24000/1001 fps in the layout, [caption agreement v1](caption-agreement-v1.md) |
| Model | `WAV2VEC2_ASR_BASE_960H`, MIT, SHA-256 `488fd4f16de84438ffc945334278c1b9fb9b7159a806c1080b16111a958c945d` |
| Program | torch and torchaudio 2.11.0, `forced_align` and `merge_tokens`, without network |
| Words not timed | 52 of 131,465, all without letters or digits. 11 times were moved to keep the order |
| Cost | 2.3 s for each episode in the median, 9.9 s at most, and 758 MiB of graphics memory. Reading the video comes on top |
| Check of the run | A has exactly the counts of the first test in all 56 episodes, and both versions the same letters |
| Intervals | 10,000 resamples of whole shows, seed 113. For one show, of its paired episodes |
| Private script, times, scores (SHA-256) | `1b47acc8…`, `048ab27e…`, `b8276f20…` |

Nothing was spent.
