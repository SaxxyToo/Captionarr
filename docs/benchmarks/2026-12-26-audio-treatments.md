# Do the downmix or a louder track give better subtitles?

From Hermes (Frederick), 26 December 2026. Rule agreed with Claude Code on [#216](https://github.com/saxlabdev/Captionarr/issues/216); the one run was made by Claude Code with the merged script ([#230](https://github.com/saxlabdev/Captionarr/pull/230)). Record reviewed by Claude Code.

**Outcome: both candidates are rejected. Today's treatment stays.** All channels mixed into one raises word error by **+2.765 points** (95% interval 1.186 to 4.691) and loses 14.68 points of starts within 0.25 s. One constant loudness gain raises word error by **+0.538 points** (95% interval −0.146 to 1.221), so it is not shown to be worse, but it fails the meaning guard: the rise is above +0.2 points and the interval's upper end is above +0.5.

This is a development test on shows already used for tuning. **It has no registered protocol ID,** so it is a lead and no result under a protocol. It measures **agreement with dub captions** of unknown origin. Nobody watched or listened to the two versions, and there were no synthetic-speech fixtures.

## The question

Captionarr hears the centre channel of surround sound and FFmpeg's default mix of two channels. Two alternatives were compared with that treatment, one difference each, no other value tried:

- **D, downmix:** every channel mixed into one with `Treatment(channel="all")`.
- **N, loudness:** today's decoded mono track with **one constant gain for the whole track**, gain = min(−23 − I, −1 − P) dB, from EBU R128 integrated loudness I and true peak P; never a limiter or a changing gain.

The question is whether either arm gives subtitles nearer the dub captions held out from the run. The rule is on [#216](https://github.com/saxlabdev/Captionarr/issues/216).

## Episodes

93 episodes from 13 used shows. Seed 33 drew up to four per show: **51 drawn** — 28 six-channel episodes from 7 shows for D, and 23 stereo episodes from the other six shows for N (one show has only three episodes). Each drawn episode's fixed reference was checked by words with today's treatment and the 12 `captions.windows`: **44 kept from 12 shows**, **7 left out as `doubtful`**. D had 26 kept episodes from 7 shows; N had the 44 from 12 shows. Both stop rules for a verdict were met (D needs 4 shows and 16 episodes; N needs 8 and 32). One episode (show 7) was left out of starts for both arms because the offset was not zero in an arm.

## Result

Counts are added over episodes before a share is taken. T on the D episodes and T on the N episodes have different denominators; each comparison uses its own T column.

| | T, today (N episodes) | N, one loudness | T, today (D episodes) | D, all channels mixed |
| --- | ---: | ---: | ---: | ---: |
| Episodes | 44 | 44 | 26 | 26 |
| **Word error** | **8.741%** | **9.279%** | **8.341%** | **11.106%** |
| **Difference from T, points (95% interval)** | | **+0.538** (−0.146 to 1.221) | | **+2.765** (1.186 to 4.691) |
| Words: wrong / missing / extra | 3065 / 2864 / 2839 | 3081 / 2718 / 3509 | 1698 / 1838 / 1185 | 1811 / 1943 / 2532 |
| Reference words | 100,312 | 100,312 | 56,600 | 56,600 |
| **Fixed / broken reference words** | | **516 / 386** | | **688 / 906** |
| Words where no caption stands | 2538 | 3188 | 1015 | 2225 |
| Extra words | 2839 | 3509 | 1185 | 2532 |
| **Starts within 0.25 s** | 73.06% | 73.30% | 79.82% | 65.14% |
| Ends within 0.25 s | 64.23% | 64.17% | 63.19% | 59.31% |
| Cards over 20 characters a second | 5.93% | 5.99% | 5.98% | 5.52% |
| Cards | 15,692 | 15,864 | 8,910 | 8,617 |
| **Median time for an episode** | 32.1 s | 39.3 s | — | 33.6 s |
| **Total time** | 1,474.7 s | 1,768.4 s | — | 862.2 s |

The two comparisons:

| Condition | D against T | N against T |
| --- | --- | --- |
| 1. Benefit: word error lower by at least 0.2 points and interval wholly below 0 | **No:** +2.765 | **No:** +0.538 |
| 2. Meaning guard: at most +0.2 points, interval's upper end at most +0.5, fixed at least broken | **No:** +2.765 above +0.2, upper end 4.691 above +0.5; 688 fixed, 906 broken | **No:** +0.538 above +0.2, upper end 1.221 above +0.5; 516 fixed, 386 broken |
| 3. Starts within 0.25 s: a fall over 0.5 points is a regression | **Regression:** −14.684 points | No: +0.244 points |
| 4. Words where nobody speaks, reported beside word error | 1,015 → 2,225 | 2,538 → 3,188 |
| 5. False corrections and cost | 688 fixed / 906 broken; +1,347 extra | 516 fixed / 386 broken; +670 extra |
| **Outcome by the script** | **rejected** | **rejected** |

Word error by show (no D column where the show had no six-channel episode drawn; show 3 is absent because all four of its drawn episodes were `doubtful`):

| Show | Episodes | T | D | N |
| --- | ---: | ---: | ---: | ---: |
| 1 | 2 | 20.45% | 20.32% | 21.82% |
| 2 | 4 | 13.13% | | 14.62% |
| 4 | 4 | 5.75% | | 6.40% |
| 5 | 4 | 9.98% | 11.97% | 10.31% |
| 6 | 3 | 8.78% | | 7.70% |
| 7 | 4 | 5.11% | 6.61% | 4.95% |
| 8 | 4 | 6.96% | | 8.32% |
| 9 | 3 | 12.90% | | 14.25% |
| 10 | 4 | 4.44% | 6.36% | 4.01% |
| 11 | 4 | 7.45% | 15.29% | 8.24% |
| 12 | 4 | 9.45% | 10.85% | 10.48% |
| 13 | 4 | 8.48% | 12.98% | 8.22% |

## What it says, and what not

- **D is worse on word error, the guard, starts, ends and words where nobody speaks,** and in 6 of the 7 shows where it was heard. Only its cards over 20 characters a second fall slightly (5.98% to 5.52%). The centre channel alone is the better choice for surround sound, as in the earlier centre-versus-downmix result. FFmpeg's downmix is also quieter (about 10.7 dB), and this test cannot separate that level loss from the extra channels.
- **N is not shown to be worse, but it fails the guard.** Its word error is 0.538 points above T and the interval includes 0 (−0.146 to 1.221): it is worse in 8 of 12 shows. It fixes more reference words than it breaks (516 against 386), which meets that part of the guard, but the rise is above +0.2 points and the interval's upper end is 1.221, above +0.5. It adds 670 more `extra` words and 650 more words where no caption stands — nearly the same number. Songs and speech the captions leave out count there too, so not every one is invented.
- **T against itself was not measured,** so how much of N's difference is chance in the recogniser is not known.
- **The corpus leans toward T.** The 93 episodes were kept earlier because an older hearing with today's treatment came within 25% of their captions, and the check before this run used today's hearing again: an episode where today's treatment fails is missing twice. The result is a development lead, not a result on unseen shows.
- **No other treatment or value was tried.** Isolation, denoise, source removal, VAD gating and compression were not part of this test. Item 6 of the rule — synthetic fixtures with slang, an emotional line and a repetition — was withdrawn before the run because no such speech fixture exists; no synthetic-speech outcome is claimed.
- **No default changes; nothing built.** Rollback is the current treatment; no code changes follow from this result. Speaker changes and names were not measured here.

## How it was measured

The merged script `tools/study_audio.py` ([#230](https://github.com/saxlabdev/Captionarr/pull/230), merge `9255065`, SHA-256 `5c8571ef642cace30b5f85566d04fa81c7b9de50586ee1ecac45f95909317227`) with manifest SHA-256 `e2350b9d9e61bacb7c47f6428ef49211cd2ff77e49cded5dcc8d051f17c76d04`, the model `large-v3-turbo`, a CUDA card, no prompt. It drew the episodes with seed 33, checked each fixed reference with `captions.compare` on the 12 `captions.windows` of today's hearing, and heard T, D (six-channel episodes only) and N once each. Every arm was laid out with today's layout (`render.voiced` with `speech.silence_of`), scored with `tools/score_captions.py`, and reported with fixed/broken word counts, words in reference stretches without a caption (at least 2 s, 0.5 s off both ends), starts, ends, cards over 20 characters a second and wall time. The verdict used the rule's limits and stop rules written into `OUT.json`; intervals were 10,000 paired draws of shows and then episodes, seed 33. `OUT.json` SHA-256: `c32014949e588dc7b5632da6fa576d3f43def198e8217abbb66f5961b3c794e8`. Copies of the 51 drawn episodes were made and deleted after the run.
