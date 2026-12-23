# Caption agreement v1 · 23 December 2026

How the five timing and card targets in [Quality](../QUALITY.md) are counted. They compare finished subtitles with hidden official dub captions. This is the separate score that [protocol v2](2026-12-23-v2.md#scorer-contract) asks for and does not define. It never replaces the acoustic timing there, and the two are reported under different names. C07 builds both.

It adds no registration field. A study with one of these as its primary measure still needs a new protocol version.

## Shared rules

- **Population.** Shows not used for tuning. Count every dialogue card of an eligible episode, pooled over all episodes, and also report each show. Leave out signs and songs on both sides.
- **Matching.** Align the words of both files by the word rules of protocol v2. A matched word is one that aligns as equal.
- **Times.** Seconds as written in the file, compared after rounding to milliseconds.
- **Offset.** If the captions sit more than 0.5 s off for a whole episode, by the median over matched card starts, move them by that median and report it. If the offset changes within an episode by more than the limit registered beforehand, report results with and without that episode.
- **No denominator** means unknown, never 0 or 100.

## The five measures

| Measure | Counted | Out of |
| --- | --- | --- |
| Starts within 0.25 s | Absolute difference of 0.250 s or less | Matched words that begin a card in **both** files |
| Ends within 0.25 s | The same, for card ends | Matched words that end a card in **both** files |
| Card breaks, F1 | Matched words that begin a card in both files | 100 × 2TP / (2TP + FP + FN) over matched words. The first card of an episode does not count. A break one word away is wrong |
| One-word cards | Cards with exactly one word between spaces | All dialogue cards |
| Cards under 1 s | Cards shown for less than 1.000 s | All dialogue cards |

Timing counts only cards that begin or end at the same word, because a different split is not a timing error. The break score covers those. Always report how many card starts were left out, so good timing on few cards cannot hide.

One-word cards have a **range**, 5.5 to 7.5%. Far fewer than the captions is as unlike them as far more.

## Counted by hand

| Captions | Candidate |
| --- | --- |
| 1.00–2.20 We lost the road. | 1.10–2.20 We lost the road. |
| 2.50–3.10 Run! | 2.80–3.40 Run! |
| 4.00–5.50 Look. There it is! | 4.10–4.60 Look. |
| | 4.70–5.60 There it is! |

- **Starts:** +0.10, +0.30 and +0.10, so 2 of 3. "There" begins a card on one side only and is left out.
- **Ends:** 0.00, +0.30 and +0.10, so 2 of 3. "Look" is left out.
- **Breaks:** "Run" and "Look" are right, "There" is extra, so 2TP = 4, FP = 1, FN = 0 and F1 is 80.0.
- **One-word cards:** 2 of 4, 50%. **Under 1 s:** 0.60, 0.50 and 0.90, so 3 of 4, 75%.

## Compared with the predecessor

Its [figures](predecessor-results.md) used these rules with three differences. It left out filler words before matching, it counted the first card as a break, and its shows were used for tuning. C07 counts them again with this version before anyone calls a difference progress.
