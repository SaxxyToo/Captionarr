# Caption agreement v1 · 23 December 2026

How the five timing and card targets in [Quality](../QUALITY.md) are counted. The [scorer](README.md#score-a-finished-subtitle) does it. They compare finished subtitles with hidden official dub captions. This is the separate score that [protocol v2](2026-12-23-v2.md#scorer-contract) asks for and does not define. It never replaces the acoustic timing there, and the two are reported under different names. C07 builds both.

Every limit is fixed on this page, so it needs no registration field. A study with one of these as its primary measure still needs a new protocol version.

## Shared rules

- **Population.** Shows not used for tuning. Count every dialogue card of an eligible episode, pooled over all episodes, and also report each show.
- **Dialogue.** On both sides, leave out signs, songs, sound descriptions and speaker labels. A sound description is anything in square or round brackets, such as `[door slams]` or `(sighs)`. A speaker label is up to 31 characters at the start of a line or behind its dash, in capitals, followed by a colon and a space, such as `ANNA: `. A line with a music note is a song. A card with no word left is not a card.
- **Words** follow protocol v2. Fillers count. Align both files by its rules. A matched word is one that aligns as equal.
- **Times.** Seconds as written in the file. Round every difference to milliseconds before comparing it with a limit.
- **Offset.** Take candidate start minus caption start for every compared start, and the median of these for the episode. If it is more than 0.5 s either way, **add it to every caption time** before counting starts and ends, and report it. The other three measures do not use it.
- **Drift.** Put the compared starts of an episode in caption order and cut them into ten groups of equal size, as nearly as possible. Drift is the highest group median minus the lowest. Above **0.3 s** the captions probably belong to another cut. The target is judged on all episodes. Report starts and ends a second time without the drifting ones, and how many there were. With fewer than 50 compared starts, drift is unknown and the episode stays in.
- **No denominator** means unknown, never 0 or 100.

## The five measures

| Measure | Counted | Out of |
| --- | --- | --- |
| Starts within 0.25 s | Absolute difference of 0.250 s or less | Matched words that begin a card in **both** files |
| Ends within 0.25 s | The same, for card ends | Matched words that end a card in **both** files |
| Card breaks, F1 | Breaks in the same gap in both files | 100 × 2TP / (2TP + FP + FN) over every break in both files |
| One-word cards | Cards with exactly one word. Split at spaces and line breaks, and ignore a piece without a letter or digit, such as a dash. "Twenty-one" is one word here, although protocol v2 splits it | All dialogue cards |
| Cards under 1 s | Cards shown for less than 1.000 s | All dialogue cards |

**Breaks.** A break is the start of any card but the first of the episode. Its place is the gap between the last matched word before it and the first matched word after it. Breaks in the same gap pair up one to one. What is left over in the candidate is a false positive, and in the captions a false negative. Before the first matched word the gap begins at the start of the file, and after the last it ends at the end of the file, so extra cards there count too. A break beside an added, missing or wrong word still counts, and a break one matched word away is wrong.

**Timing** counts only cards that begin or end at the same matched word, because a different split is not a timing error. Always report how many card starts and ends were left out, so good timing on few cards cannot hide.

**One-word cards** have a range, 5.5 to 7.5%. Far fewer than the captions is as unlike them as far more.

## Counted by hand

| Captions | Candidate |
| --- | --- |
| 1.00–2.20 We lost the road. | 1.10–2.20 We lost the road. |
| 2.50–3.10 Run! | 2.80–3.40 Run! |
| 4.00–5.50 Look. There it is! | 4.10–4.60 - Look. |
| | 4.70–5.60 There it is! |
| 6.00–7.20 Stay close, now. | 6.10–6.60 Stay close, |
| | 6.70–7.30 uh, now. |

- **Starts:** +0.10, +0.30, +0.10 and +0.10, so 3 of 4. The median is 0.10, so nothing moves. "There" begins a card on one side only, and "uh" is not matched.
- **Ends:** 0.00, +0.30, +0.10 and +0.10, so 3 of 4. "Look" and "close" end a card on one side only.
- **Breaks:** before "Run", "Look" and "Stay" are right. Before "There", and between "close" and "now", are extra. TP = 3, FP = 2, FN = 0, so F1 is 75.0.
- **One-word cards:** "Run!" and "- Look." are 2 of 6, 33.3%. "uh, now." has two words.
- **Under 1 s:** 0.60, 0.50, 0.90, 0.50 and 0.60, so 5 of 6, 83.3%.

## The predecessor by these rules

Its stored results were recounted with a private script for the 60 dubbed episodes it was tuned on. The scorer of C07 agrees within 0.1 points when it gets the same exact times.

| Measure | Reported before | By this page | Captions |
| --- | ---: | ---: | ---: |
| Starts within 0.25 s | 74.8% | 77.1%, and 80.0% without 8 drifting episodes | |
| Ends within 0.25 s | 58.9% | 59.8%, and 62.2% without them | |
| Card breaks, F1 | 86.5 | 85.3 | |
| One-word cards | 6.4% | 6.4% | 7.1% |
| Cards under 1 s | 4.4% | 4.4% | 3.6% |

**ASS files hold hundredths of a second.** Written as ASS, the same subtitles score 77.7% for starts, 60.5% for ends and 4.2% under 1 s (captions 3.4%), because a few differences just over a limit are rounded onto it. Compare only scores that come from the same file format.

The old break score skipped breaks beside a word that did not match, which flattered it. The old timing took its offset from the recognized words instead of the card starts.
