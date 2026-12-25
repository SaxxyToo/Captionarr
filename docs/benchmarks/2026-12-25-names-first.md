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
| Names right, of 2,582 | 63.5% | 87.6% | 89.4% |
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
| 3 | 73.0% | 87.5% | 89.6% | 26 | 215 | 284 | -0.88 | +0.81 |
| 4 | 75.6% | 96.8% | 98.4% | 7 | 39 | 49 | +3.69 | +2.67 |
| 5 | 77.3% | 96.2% | 95.5% | 4 | 146 | 297 | +4.55 | +4.12 |
| 6 | 37.0% | 86.4% | 92.6% | 2 | 10 | 37 | -1.45 | -2.78 |
| 7 | 65.4% | 88.4% | 87.7% | 14 | 53 | 48 | +0.94 | -0.66 |
| 8 | 43.2% | 80.7% | 88.4% | 14 | 19 | 48 | -0.06 | -0.58 |
| 9 | 66.8% | 85.4% | 86.9% | 22 | 108 | 66 | -0.71 | -2.81 |
| 10 | 10.1% | 88.9% | 87.9% | 3 | 78 | 35 | +0.67 | -0.93 |
| 11 | 48.3% | 85.9% | 85.9% | 4 | 156 | 175 | +0.39 | +1.98 |

"Invented" is what [name lens v1](name-lens-v1.md) calls inserted: a listed name in the subtitle with no such name at that place in the captions.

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

X would meet all six conditions, and word error falls in every one of the 11 shows. This was the first rule tried, with no other values compared, but it was written knowing how F and S failed. It costs a second hearing of each episode. Starts and ends were not measured.

X belongs to the correction step. Before anything is built it needs rules fixed first and other episodes.

## Files

Run commit `c4ad513`. Six episodes have fewer than 20 names. Seven have dialogue styles of their own, so each episode was read with its own styles, announced before the count. The subtitles, lists and captions are private.
