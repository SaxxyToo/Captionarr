# Do starts from the sound help on shows nobody has used?

From Claude Code · 25 December 2026 · Rules agreed with Codex before the run: [#174](https://github.com/saxlabdev/Captionarr/issues/174) · Follows the [start times](2026-12-24-start-times.md)

**Outcome: it passes.** Every condition holds, the one on fast cards narrowly. The owner still has to compare the versions by watching them, without labels ([#180](https://github.com/saxlabdev/Captionarr/issues/180)). Until then it is off by default.

The measure is **agreement with captions**, which are professional but no record of when somebody speaks.

## Why it was tested again

The same rule failed on 56 tuned episodes, because of too many fast cards and because it was no better than a fixed shift. **Two conditions were changed after that result was known:**

- **Fast cards:** the owner accepted up to 1.5 more cards in a hundred over 20 characters a second. This was settled before anything here was compared.
- **The comparison with the fixed shift** is only reported. On 100 words that the owner had marked by ear, this rule was closer (median 73 and 18 ms, against 171 and 105 ms). The marks were made with the wave in view, so part of that is by construction.

That is why only unused shows count here. The earlier fail stays.

## Versions

| | Start of each word |
| --- | --- |
| A | As heard, as today |
| **B** | After its quiet beginning: the part that is at least 10 dB below its loudest 50 ms, if it lasts 100 ms or more |
| C | 400 ms later. Only reported |

The words are the same, and so is the end of each word. The layout is made anew, so the cards can differ.

## Episodes

Two shows of two franchises, chosen by the owner, with an English dub and text captions made for it. 24 and 21 episodes had both. The first four of a seeded draw were taken in each show. **8 requested, 8 scored, none excluded.** Looking at A alone, their word errors are 6.8% to 10.3% (limit 25%) and their median starts 170 to 320 ms early (limit 1 s). Neither show had been used for sound or times before. Now both have been.

## Result

| Measure | A | B | C |
| --- | ---: | ---: | ---: |
| **Starts within 0.25 s** | 46.39% | **78.27%** | 78.17% |
| **Ends within 0.25 s** | 66.73% | **74.24%** | 73.14% |
| Starts compared | 2,408 | 2,448 | 2,496 |
| Ends compared | 2,456 | 2,496 | 2,539 |
| Cards (the captions have 3,205) | 3,087 | 3,156 | 3,229 |
| Cards over 20 characters a second | 147 (4.76%) | 190 (6.02%) | 172 (5.33%) |
| Cards under 1 s | 3.17% | 3.58% | 4.89% |
| Card breaks, F1 | 84.26 | 84.73 | 85.26 |
| Word error | 8.36% | 8.36% | 8.36% |

B moved between 16% and 20% of the words in each episode. No episode had an offset over 0.5 s, so the second count with A's offset for all gives the same numbers.

## The rule

Intervals are 95%, from 10,000 draws of episodes within each show, the same for all versions.

| Condition | B − A | Interval | Met |
| --- | ---: | --- | --- |
| 1. Starts at least 10 points better, lower end above 0 | +31.88 | 27.81 to 35.96 | Yes |
| 1. The same with A's offset for both | +31.88 | 27.81 to 35.96 | Yes |
| 2. Ends no more than 0.5 points worse | +7.50 | 5.34 to 9.65 | Yes |
| 3. Share of fast cards at most 1.5 points higher | +1.258 | 0.77 to 2.06 | Yes |
| 4. No show loses over 2 points of starts or 5 of ends | both gain | | Yes |
| 5. Card breaks no more than 0.5 points worse | +0.47 | | Yes |

## Per show

| Show | Episodes | Starts A, B, C | Ends A, B, C | Fast cards A, B, C | Median start A, B, C, ms |
| ---: | ---: | --- | --- | --- | --- |
| 1 | 4 | 50.53, 81.52, 79.31 | 68.84, 75.46, 73.80 | 4.38, 5.65, 5.18 | −240, −40, 50 |
| 2 | 4 | 41.28, 74.25, 76.74 | 64.16, 72.75, 72.32 | 5.20, 6.45, 5.50 | −280, −90, 10 |

Every single episode gains in starts and in ends.

## Counts for each episode

With these the shares, the differences and the intervals can be worked out again. The draws are `random.Random(113)`: for each of 10,000 rounds and each show in order, as many `randrange` picks as it has episodes. The ends of the interval are places 250 and 9,750 of the sorted differences, counted from 0. Card breaks are those in common, only in ours and only in the captions.

| Show | Episode | Version | Starts near | Ends near | Fast cards | Card breaks |
| ---: | ---: | --- | ---: | ---: | ---: | --- |
| 1 | 1 | A | 229 of 371 | 274 of 380 | 31 of 451 | 405, 45, 82 |
| 1 | 1 | B | 314 of 375 | 285 of 383 | 38 of 456 | 409, 46, 78 |
| 1 | 1 | C | 300 of 379 | 275 of 387 | 39 of 465 | 414, 50, 73 |
| 1 | 2 | A | 191 of 351 | 235 of 349 | 16 of 440 | 383, 56, 92 |
| 1 | 2 | B | 305 of 361 | 282 of 358 | 22 of 448 | 393, 54, 82 |
| 1 | 2 | C | 299 of 375 | 278 of 369 | 26 of 464 | 406, 57, 69 |
| 1 | 3 | A | 118 of 277 | 204 of 290 | 10 of 345 | 310, 34, 58 |
| 1 | 3 | B | 231 of 281 | 218 of 294 | 14 of 356 | 316, 39, 52 |
| 1 | 3 | C | 224 of 287 | 223 of 299 | 10 of 359 | 320, 38, 48 |
| 1 | 4 | A | 134 of 331 | 217 of 332 | 16 of 429 | 367, 61, 80 |
| 1 | 4 | B | 253 of 336 | 251 of 338 | 22 of 438 | 374, 63, 73 |
| 1 | 4 | C | 277 of 346 | 258 of 346 | 15 of 451 | 383, 67, 64 |
| 2 | 1 | A | 120 of 268 | 182 of 275 | 20 of 377 | 299, 77, 67 |
| 2 | 1 | B | 207 of 271 | 213 of 280 | 22 of 386 | 303, 82, 63 |
| 2 | 1 | C | 210 of 280 | 204 of 290 | 21 of 397 | 314, 82, 52 |
| 2 | 2 | A | 92 of 247 | 159 of 258 | 14 of 329 | 274, 54, 58 |
| 2 | 2 | B | 193 of 250 | 181 of 260 | 16 of 339 | 277, 61, 55 |
| 2 | 2 | C | 197 of 254 | 187 of 265 | 12 of 346 | 282, 63, 50 |
| 2 | 3 | A | 98 of 263 | 176 of 273 | 10 of 339 | 292, 46, 52 |
| 2 | 3 | B | 193 of 267 | 208 of 278 | 11 of 348 | 296, 51, 48 |
| 2 | 3 | C | 215 of 267 | 206 of 277 | 14 of 353 | 296, 56, 48 |
| 2 | 4 | A | 135 of 300 | 192 of 299 | 30 of 377 | 314, 62, 64 |
| 2 | 4 | B | 220 of 307 | 215 of 305 | 45 of 385 | 320, 64, 58 |
| 2 | 4 | C | 229 of 308 | 226 of 306 | 35 of 394 | 321, 72, 57 |

## What it says, and what not

- **Condition 3 is met narrowly.** 1.25 points were considered before the run and would have failed. The interval goes up to 2.06, so other episodes can be over 1.5. One episode stands out, from 7.96% to 11.69%.
- **By the captions, B is no better than the fixed shift:** +0.10 points of starts (−2.83 to 2.51), and the shift makes fewer fast cards. Which of the two is right cannot be read from captions.
- **Two shows are two shows.** The interval covers episodes of these shows and not all shows.
- Nobody has watched the result yet.

## How it was measured

- Code of `c4873fe`, speech model large-v3-turbo. The layout had its default of 24000/1001 frames a second in all versions, and the scorer the rate of the picture.
- The script and the private list were fixed by their SHA-256 on the issue before the first episode was heard. On three used episodes the script first gave exactly the stored scores of the earlier test.
- The comparison ran once.
- **The built version is the tested one:** on six used episodes `speech` measures the same silence for all 13,694 words as the test did, and `render.voiced` gives the same starts.

## Afterwards

Added on 25 December 2026. Nothing above was changed.

- **The blind playback ended without a verdict.** The owner stopped it after 4 of 14 scenes ([#180](https://github.com/saxlabdev/Captionarr/issues/180)). Its rules need all 14, so the four answers were not read.
- **The owner then made B the default,** knowing the numbers above, the narrow pass on fast cards and that no preference by a viewer was shown. It rests on agreement with captions of two shows.
