# Does it help to show every subtitle a little later?

From Claude Code · 24 December 2026 · Plan by Hermes, with one condition added by Claude Code, both before the run: [#149](https://github.com/saxlabdev/Captionarr/issues/149) · Follows the [first test of start times](2026-12-24-start-times.md)

**Outcome: the shift does not pass, so it is not built.** Far more starts agree with the captions, but fewer ends do. In four of the eleven shows the ends get much worse.

**It fails only by the added condition.** By the five conditions of the plan as Hermes wrote it, it would have gone on to the check by ear. The sixth, on the ends, was added and posted before anything was computed.

This is a development test on shows already used for tuning. It has no registered protocol ID and measures **agreement with captions** of unknown origin.

## Versions

| | |
| --- | --- |
| A | As today |
| C | The finished cards of A, start and end later by one value. Text, cards and line breaks stay |

The value was 0 to 600 ms in steps of 50, chosen for each show on the other shows. **It was 300 ms for all eleven,** so not at the edge.

## Result

60 episodes of 11 shows were requested for the [first build](2026-12-24-first-build.md) and 56 of them scored: 3 could not be packaged and 1 was held. All 56 were eligible here, and none was left out. The numbers are pooled over them.

| Measure | A | C | Difference, 95% interval |
| --- | ---: | ---: | --- |
| **Starts within 0.25 s** | 46.40% | 65.56% | +19.16 (10.33 to 29.05) |
| **Ends within 0.25 s** | 53.27% | 51.26% | −2.00 (−15.70 to 12.29) |
| Episodes that do not drift: starts | 47.21% | 68.62% | |
| Episodes that do not drift: ends | 54.94% | 51.36% | |
| Episodes that drift, not in the two rows above | 19 | 19 | |
| Starts left out, own and captions' | 4,508 and 6,867 | 4,508 and 6,867 | |
| Ends left out, own and captions' | 4,241 and 6,600 | 4,241 and 6,600 | |
| Cards | 19,523 | 19,523 | |
| Cards under 1 s | 2.99% | 3.00% | |
| Card breaks, F1 | 78.62 | 78.62 | |
| Cards over 20 characters a second | 1,209 | 1,210 | |
| Time on screen after the last heard word, median and 95th percentile | 0.30 and 0.55 s | 0.60 and 0.85 s | |

The starts and ends that are left out are those of the first test, so the shift changed nothing in the matching: 15,015 starts and 15,282 ends are compared in both. Six cards were cut at the end of a video. Nothing else shortens a card, so the one more fast card comes from there. The difference in ends is worked out before rounding.

## The rule

| Condition | Result |
| --- | --- |
| 1. Starts at least 10 points better, interval above 0 | Yes |
| 2. Fast cards rise by no more than a tenth | Yes, **but by design.** Every card keeps its length, so this could not fail |
| 3. No show loses over 2 points of starts, unless its own interval reaches 0 | Yes. Show 8 loses 3.05 points, interval −38.58 to 20.52 |
| 4. Check by ear before anything is built | Not reached |
| 5. The value is not at the top of the grid for most shows | Yes, for none |
| 6. Ends fall by no more than 0.5 points (**added**) | **No, −2.00** |

## Per show

The last column is the range of the episodes' median start against the captions, from the first test. A negative number is early.

| Show | Episodes | Starts, A | Starts, C | Ends, A | Ends, C | Median start in A, ms |
| ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 4 | 39.59 | 68.66 | 50.94 | 68.41 | −390 to −250 |
| 2 | 4 | 22.51 | 66.51 | 45.81 | 71.15 | −440 to −360 |
| 3 | 8 | 55.84 | 55.84 | 47.48 | 47.48 | −6,920 to −6,110 |
| 4 | 4 | 49.38 | 65.20 | 45.43 | 69.13 | −415 to −160 |
| 5 | 4 | 35.25 | 70.59 | 56.36 | 58.69 | −360 to −320 |
| 6 | 3 | 48.73 | 65.69 | 59.76 | 60.29 | −450 to −110 |
| 7 | 7 | 40.72 | 72.19 | 33.37 | 62.94 | −360 to 610 |
| 8 | 4 | 60.63 | 57.58 | 73.78 | 43.96 | −250 to 60 |
| 9 | 8 | 53.19 | 61.40 | 68.38 | 44.61 | −450 to −70 |
| 10 | 4 | 33.06 | 66.94 | 70.05 | 38.29 | −520 to −420 |
| 11 | 6 | 53.28 | 80.94 | 42.56 | 9.79 | −270 to −210 |

The captions of show 3 belong to another cut. The measure takes out an offset over 0.5 s, and with it the whole shift, so nothing can change there. Without show 3, starts go from 44.71% to 67.31% and ends from 54.33% to 51.96%.

**One episode changes sides under that rule.** The measure takes out an offset only if it is over 0.5 s. One episode of show 10 has a median of −520 ms, so its offset was taken out in A and not in C. No episode changes the other way.

| Without that episode | Starts, A | Starts, C | Ends, A | Ends, C |
| --- | ---: | ---: | ---: | ---: |
| The other 55 | 45.82 | 65.75 | 53.46 | 51.35 |
| Show 10, 3 episodes | 19.19 | 70.62 | 77.88 | 36.29 |

The ends then lose 2.11 points in place of 2.00, and show 10 loses more and not less. So the rule does not explain the loss.

## What it says

- **Starts and ends need different corrections.** The starts come too early in most shows. The ends do not all lie on one side: they gain in six shows and lose 24 to 33 points in four.
- **The captions differ in how long they stay up.** One value for all shows cannot follow that. The pooled −2.00 hides it, and its wide interval shows it.
- **The first test and this one agree on the starts,** and each failed on what the shift does to the rest of the card: reading speed there, ends here.

## Every value, looked at afterwards

All 56 episodes at one value each. **Nothing may be chosen from this table:** it is the data of the test itself.

| Shift, ms | 0 | 50 | 100 | 150 | 200 | 250 | 300 | 350 | 400 | 450 | 500 | 550 | 600 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Starts | 46.40 | 50.85 | 55.84 | 59.61 | 62.63 | 64.80 | 65.56 | 64.21 | 61.48 | 58.59 | 53.58 | 47.88 | 45.20 |
| Ends | 53.27 | 55.42 | 56.59 | 56.78 | 55.84 | 53.98 | 51.26 | 47.56 | 43.74 | 40.32 | 35.60 | 31.00 | 29.41 |
| Episodes that change sides under the 0.5 s rule | 0 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 2 | 2 | 2 | 4 |

Up to 250 ms, both are above today. That is a question for shows nobody has used, with its own plan, and not a result.

## How it was measured

| Part | Value |
| --- | --- |
| Words | Kept from the run of the first test, heard on `3bf9903` with large-v3-turbo. Nothing was heard again |
| Layout and scorer | `f7b11cf`, [caption agreement v1](caption-agreement-v1.md) |
| Check of the run | A has exactly the counts of the first test in all 56 episodes |
| Intervals | 10,000 resamples of whole shows, seed 113. For one show, of its episodes |
| Private script, words, scores (SHA-256) | `683ea1c5…`, `2970dd87…`, `3b436722…` |

Nobody listened or watched. Nothing was spent.
