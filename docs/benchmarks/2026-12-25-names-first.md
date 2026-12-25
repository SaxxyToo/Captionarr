# Do names help when they are given to the recogniser before it listens?

From Claude Code, 25 December 2026. Rules agreed with Codex before the run: [#187](https://github.com/saxlabdev/Captionarr/issues/187). The comments there hold the counts posted before listening and the details of each episode.

**Outcome: not in this way.** Both lists make many more names right, but the recogniser also writes names that nobody says. Names are not sent to it for the hearing that becomes the subtitle. Taking over only the corrections looks promising, but that was found afterwards.

This is a development test on shows already used for tuning. **It has no registered protocol ID,** so it is a lead and no result under a protocol. It measures **agreement with captions** of unknown origin. Nobody checked the names by ear.

## Versions

The same model and settings each time. Only the names differ, sent as `hotwords` to every window of 30 seconds.

| | Names sent |
| --- | --- |
| N | None, as today |
| F | One list for the show: the names that occur in the translations of its test episodes, most frequent first |
| S | A list for the episode: the names that occur in its own translation |

The names are the titles of character pages in saved wiki lists, split into their parts by a program and corrected by nobody. The captions chose none of them.

## Episodes

| Episodes | |
| --- | ---: |
| Requested, from 11 shows | 60 |
| Left out before listening: 3 not packaged, 1 held | 4 |
| Left out before listening, no accepted translation | 2 |
| **Completed, eligible and in the verdict** | **54** |

All 11 shows had two or more episodes with at least 20 names in the captions, so none was left out. N gave exactly the stored words of the same model in all 54. The captions hold 126,404 words and 2,582 occurrences of listed names, and 3,238 more words with a capital inside a sentence that are on no list. Names the captions spell differently from the wiki are among those.

## Result

| Condition, against N | F | S |
| --- | --- | --- |
| 1. Names: fixed and broken (95% interval of the difference) | 651 and 29 (479 to 769): **met** | 693 and 26 (510 to 836): **met** |
| 2. No show loses names | **met** | **met** |
| 3. Word error, at most +0.2, upper end at most +0.5 | +0.46 (−0.31 to 1.53): **not met** | −0.09 (−1.25 to 1.11): **not met**, upper end |
| 4. Errors in other words, the same limits | +0.43 (−0.36 to 1.51): **not met** | −0.41 (−1.34 to 0.49): **met** |
| 5. No show more than 1.0 worse on words | shows 4 and 5: **not met** | shows 4, 5 and 11: **not met** |
| 6. 2 × added invented names ≤ fixed − broken | 2 × 759 = 1,518 against 622: **not met** | 2 × 1,065 = 2,130 against 667: **not met** |

| Only reported | N | F | S |
| --- | ---: | ---: | ---: |
| Names right, of 2,582 | 63.5% | 87.6% | 89.3% |
| Invented names | 125 | 884 | 1,190 |
| Word error | 9.281% | 9.737% | 9.191% |
| Words wrong / missing / added | 3,829 / 3,374 / 4,529 | 3,434 / 2,772 / 6,102 | 3,396 / 3,099 / 5,123 |
| Starts / ends within 0.25 s | 69.2% / 59.2% | 69.7% / 58.9% | 69.1% / 58.6% |
| Hearing time, all episodes | 1,717 s | 2,117 s | 1,996 s |
| Names sent / without room | 0 / 0 | 2,177 / 198 | 768 / 0 |

No episode had an empty S.

By show. Word error is the change against N in percentage points, where a minus is better:

| Show | Names right: N | F | S | Invented: N | F | S | Word error against N: F | S |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 71.2% | 84.8% | 86.4% | 18 | 22 | 102 | +0.56 | +0.35 |
| 2 | 45.5% | 80.4% | 83.9% | 11 | 38 | 49 | +0.01 | -1.25 |
| 3 | 73.0% | 87.4% | 89.6% | 26 | 215 | 284 | -0.88 | +0.81 |
| 4 | 75.6% | 96.7% | 98.4% | 7 | 39 | 49 | +3.69 | +2.67 |
| 5 | 77.3% | 96.2% | 95.5% | 4 | 146 | 297 | +4.55 | +4.12 |
| 6 | 37.0% | 86.4% | 92.6% | 2 | 10 | 37 | -1.45 | -2.78 |
| 7 | 65.4% | 88.4% | 87.7% | 14 | 53 | 48 | +0.94 | -0.66 |
| 8 | 43.2% | 80.6% | 88.4% | 14 | 19 | 48 | -0.06 | -0.58 |
| 9 | 66.8% | 85.4% | 86.9% | 22 | 108 | 66 | -0.71 | -2.81 |
| 10 | 10.1% | 88.9% | 87.9% | 3 | 78 | 35 | +0.67 | -0.93 |
| 11 | 48.3% | 85.9% | 85.9% | 4 | 156 | 175 | +0.39 | +1.98 |

"Invented" is what [name lens v1](name-lens-v1.md) calls inserted: a listed name in the subtitle with no such name at that place in the captions.

Conditions 2 and 5 by show, in percentage points with 95% intervals. X is the lead described below, not a version of the test. A minus means more names right, or fewer word errors. Six episodes are narrow: they have fewer than 20 listed names. The loss is measured with and without them, and the reading with the higher upper end is shown:

| Show | F: rise in word error | S | X | F: loss of names | S | X |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | +0.56 (−1.52 to 2.52) | +0.35 (−0.64 to 1.11) | −0.22 (−0.44 to −0.02) | −13.61 (−19.50 to −7.23) | −15.18 (−20.16 to −9.09) | −10.47 (−13.71 to −4.14) |
| 2 | +0.01 (−1.57 to 1.36) | −1.25 (−3.82 to 0.51) | −0.44 (−0.65 to −0.32) | −34.82 (−46.67 to −24.03) | −38.39 (−52.63 to −25.55) | −35.71 (−50.53 to −21.90) |
| 3 | −0.88 (−2.44 to 0.80) | +0.81 (−0.93 to 2.45) | −0.49 (−0.73 to −0.30) | −14.41 (−18.32 to −11.32) | −16.55 (−22.66 to −11.28) | −13.69 (−19.61 to −9.14) |
| 4 | +3.69 (1.65 to 8.60) | +2.67 (1.31 to 4.63) | −0.58 (−0.64 to −0.51) | −21.14 (−30.84 to −12.00) | −22.76 (−34.58 to −13.48) | −16.26 (−20.56 to −12.36) |
| 5 | +4.55 (−1.54 to 8.52) | +4.12 (−1.45 to 10.03) | −0.25 (−0.41 to −0.06) | −16.98 (−18.97 to −14.58) | −18.18 (−23.08 to −16.39) | −11.32 (−14.58 to −8.62) |
| 6 | −1.45 (−6.51 to 2.72) | −2.78 (−9.42 to 0.88) | −0.74 (−1.04 to −0.47) | −49.38 (−60.00 to −32.00) | −55.56 (−60.00 to −48.00) | −48.15 (−56.00 to −32.00) |
| 7 | +0.94 (0.02 to 1.99) | −0.66 (−1.43 to −0.13) | −0.26 (−0.35 to −0.15) | −22.96 (−27.48 to −18.45) | −22.33 (−27.84 to −17.78) | −11.64 (−15.53 to −7.27) |
| 8 | −0.06 (−2.19 to 2.39) | −0.58 (−2.04 to 1.10) | −1.11 (−1.76 to −0.64) | −37.42 (−43.88 to −32.50) | −45.16 (−53.96 to −38.75) | −40.00 (−50.36 to −31.25) |
| 9 | −0.71 (−3.52 to 1.35) | −2.81 (−5.08 to −1.10) | −0.49 (−0.77 to −0.27) | −18.18 (−23.78 to −13.37) | −19.74 (−27.72 to −12.54) | −17.92 (−26.80 to −10.23) |
| 10 | +0.67 (−0.30 to 2.11) | −0.93 (−1.75 to −0.26) | −0.77 (−1.13 to −0.39) | −74.36 (−85.71 to −68.00) | −71.79 (−85.71 to −64.00) | −47.44 (−82.14 to −28.00) |
| 11 | +0.39 (−1.51 to 3.74) | +1.98 (−0.65 to 6.51) | −0.45 (−0.55 to −0.30) | −37.58 (−43.24 to −33.97) | −37.12 (−46.81 to −31.76) | −28.19 (−37.50 to −21.79) |

Every show clears the limit in both readings, for F, S and X. The other reading, for the four shows with narrow episodes:

| Show | Narrow episodes | F | S | X |
| ---: | ---: | ---: | ---: | ---: |
| 5 | 2 | −18.94 (−26.92 to −15.84) | −16.98 (−17.24 to −16.67) | −12.88 (−19.23 to −9.63) |
| 9 | 1 | −18.59 (−24.26 to −13.95) | −20.10 (−27.84 to −13.33) | −18.34 (−27.09 to −11.04) |
| 10 | 2 | −78.79 (−95.24 to −70.30) | −77.78 (−100.00 to −67.27) | −58.59 (−100.00 to −34.55) |
| 11 | 1 | −37.88 (−44.68 to −34.09) | −37.58 (−45.95 to −32.62) | −29.55 (−40.43 to −23.48) |

## A lead, found afterwards

This was looked at after the result, on the same episodes. It decides nothing.

- **Where the invented names come from.** Comparing S with N word by word, S adds 1,052 words of names. 778 of them (74%) stand in runs of four or more list words in a row: the model recites the list. Twelve of the 54 episodes hold 71% of them.
- **Only the exchanges (X).** Take N as it is, and take over a stretch of S only if it *replaces* at most four words of N, holds a word of a name that was sent, and is at most one word longer. Nothing is ever added where N heard nothing. That is 612 exchanges. Against N, laid out the same way without the sound measure:

| | N | X |
| --- | ---: | ---: |
| Names right | 63.5% | 83.8% |
| Fixed / broken | | 527 / 3 |
| Invented names | 125 | 144 |
| Word error | | −0.51 (−0.66 to −0.38) |

By the same program, X would meet all six conditions on these episodes:

| Condition, against N | X |
| --- | --- |
| 1. Names: fixed and broken | 527 and 3, difference 524 (386 to 676) |
| 2. No show loses names | Highest upper end of a loss: −4.14 points, limit +2 |
| 3. Word error | −0.51 (−0.66 to −0.38) |
| 4. Errors in other words | −0.07 (−0.14 to −0.03) |
| 5. No show more than 1.0 worse on words | Falls in all 11 shows, by 0.22 to 1.11 |
| 6. 2 × added invented names ≤ fixed − broken | 2 × 19 = 38 against 524 |

This was the first rule tried, with no other values compared, but it was written knowing how F and S failed. It costs a second hearing of each episode. Starts and ends were not measured.

X belongs to the correction step. Before anything is built it needs rules fixed first and other episodes.

## Files

Run commit `c4ad513`. Seven episodes have dialogue styles of their own, so each episode was read with its own styles, announced before the count. The subtitles, lists and captions are private.
