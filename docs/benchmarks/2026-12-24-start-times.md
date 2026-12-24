# Can the sound correct starts that come too early?

From Claude Code · 24 December 2026 · Plan, review and fixed details: [#113](https://github.com/saxlabdev/Captionarr/issues/113)

**Outcome: neither correction passes the rule fixed before the run, so neither is built.** Both bring far more starts close to the captions. Both also make more subtitles hard to read than the plan allowed.

This is a development test on shows already used for tuning. It has no registered protocol ID and no approved release limits. It measures **agreement with captions** of unknown origin. That does not show that a start is right.

## Versions

| | Start of each word |
| --- | --- |
| A | As heard, as today |
| B | Moved past the quiet part at its beginning, found in the sound |
| C | Later by one fixed value |

All three have the same words, and the full layout was worked out again for each. B looks for a part of at least 100 ms that is X dB quieter than the loudest 50 ms of the word. X (10, 15, 20 or 25 dB) and the shift in C (0 to 400 ms) were chosen for each show on the other shows.

## Result

56 episodes of 11 shows, pooled.

| Measure | A | B | C |
| --- | ---: | ---: | ---: |
| **Starts within 0.25 s** | 46.40% | 69.00% | 71.13% |
| Ends within 0.25 s | 53.27% | 59.06% | 60.25% |
| Card breaks, F1 | 78.62 | 80.13 | 80.70 |
| Cards | 19,523 | 20,011 | 20,557 |
| Cards over 20 characters a second | 1,209 | 1,469 | 1,364 |
| Cards under 1 s | 2.99% | 3.47% | 4.08% |
| Episodes that do not drift | 37 | 44 | 47 |
| Episodes moved by over 0.5 s | 10 | 9 | 9 |
| Starts left out, own and captions' | 4,508 and 6,867 | 4,507 and 6,378 | 4,734 and 6,059 |
| Word error | 9.42% | 9.42% | 9.42% |

| Difference in starts | Points | 95% interval, whole shows resampled |
| --- | ---: | --- |
| B − A | +22.60 | 13.32 to 33.67 |
| C − A | +24.73 | 16.21 to 34.79 |
| B − C | −2.13 | −5.65 to 1.17 |

## The rule

| Condition | B | C |
| --- | --- | --- |
| 1. At least 10 points over A, interval above 0 | Yes | Yes |
| 2. B at least 2 points better than C | **No** | |
| 3. Ends fall by no more than 0.5 points | Yes | Yes |
| 3. Cards over 20 characters a second rise by no more than a tenth | **No, +21.5%** | **No, +12.8%** |
| 4. No show loses more than 2 points | Yes | Yes |

**Condition 3 can be read in three ways,** because the plan did not say what the tenth is of:

| Rise in fast cards, A to C | Value | C |
| --- | ---: | --- |
| Number of cards | +12.8% | Fails |
| Share of all cards, relative | +7.1% (6.19% to 6.64%) | Passes |
| Share of all cards, in points | +0.44 | Passes |

B fails the first two (+21.5% and +18.5%), and condition 2 in any case. The reading by number stands, because changing it after seeing the result would favour C.

**Condition 4:** a show with four or more episodes counts as worse only if the interval over its own episodes also lies below 0. No show came that far. The largest loss is 0.36 points, B in show 3, so these intervals were not needed and not computed.

**Two questions go to the owner:** whether to try an aligner, as the plan says, and whether C should go on in spite of the unclear limit. C is a fixed shift and not an aligner. If it goes on, the plan still asks for the check by ear first, and for a setting that is 0 by default.

## Per show

Starts within 0.25 s, and the range of the episodes' median start against the captions in A. A negative number is early.

| Show | Episodes | A | B | C | Median start in A, ms |
| ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 4 | 39.59 | 81.85 | 78.18 | −390 to −250 |
| 2 | 4 | 22.51 | 47.13 | 65.50 | −440 to −360 |
| 3 | 8 | 55.84 | 55.48 | 60.30 | −6,920 to −6,110 |
| 4 | 4 | 49.38 | 70.16 | 68.28 | −415 to −160 |
| 5 | 4 | 35.25 | 80.89 | 80.06 | −360 to −320 |
| 6 | 3 | 48.73 | 65.23 | 67.96 | −450 to −110 |
| 7 | 7 | 40.72 | 74.91 | 78.09 | −360 to 610 |
| 8 | 4 | 60.63 | 68.70 | 66.19 | −250 to 60 |
| 9 | 8 | 53.19 | 67.28 | 69.45 | −450 to −70 |
| 10 | 4 | 33.06 | 89.17 | 80.91 | −520 to −420 |
| 11 | 6 | 53.28 | 70.66 | 77.38 | −270 to −210 |

The captions of show 3 belong to another cut. The measure takes out an offset over 0.5 s, so early starts hardly count there. So B gains nothing there (−0.36). Over A, B gains most in shows 10, 5 and 1. Neither correction can help a show whose starts are late.

## What it says

- **The sound adds little over a fixed shift.** Every show got X = 10 dB, and B does not beat C. Compared with C, B does best in show 10 (+8.26 points) and worst in show 2 (−18.37). Whether music explains that was not looked at.
- **Both choices lie at the edge of what was tried,** 10 dB and 400 ms. A larger shift might agree even more. It was not tried, because more searching on the same shows proves little.
- **A shift of 400 ms may show subtitles after the voice begins.** The layout shows a card up to 220 ms before its first word. Captions that come late themselves would reward that. Only the check by ear could tell.
- **For orientation:** DubTitlerr's WhisperX words in the same layout reach 77.52% ([first build](2026-12-24-first-build.md)). Their text differs too.

## The check by ear

It was not done, because it was planned only for a version that passes. The 50 words were drawn before any score was seen and are kept for the next comparison. They all follow a pause of over 0.3 s. So the check is a guard against starting too late and not a measurement of starts in general.

## How it was measured

| Part | Value |
| --- | --- |
| Captionarr | `3bf9903`, large-v3-turbo, float16, one graphics card, no prompt |
| Episodes | The 56 scored in the [first build](2026-12-24-first-build.md). None was left out: every subtitle has the same letters as there |
| Words | Heard again, because the databases of the first run had been deleted with their work folders |
| Scorer | `tools/score_captions.py` of `3bf9903`, [caption agreement v1](caption-agreement-v1.md). That page is meant for shows not used for tuning |
| Intervals | 10,000 resamples of whole shows, seed 113 |
| Private script, words, scores (SHA-256) | `f2577493…`, `2970dd87…`, `bc66e86c…` |

Nobody listened or watched. Nothing was spent.
