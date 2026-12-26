# Should a subtitle stay longer after its last word?

From Claude Code, 25 December 2026. Proposed by Hermes, rules agreed with Hermes before the run: [#126](https://github.com/saxlabdev/Captionarr/issues/126).

**Outcome: no. The stay remains 0.3 s.** With 0.5 s, fewer subtitles end where the captions do: 60.7% instead of 65.7%. Three of the five conditions fail.

This is a development test on shows already used for tuning. **It has no registered protocol ID,** so it is a lead and no result under a protocol. It measures **agreement with captions** of unknown origin. Nobody watched the two versions.

## The question

Netflix's guide asks for at least half a second after the last word where there is room. Captionarr leaves 0.3 s (`LINGER` in `captionarr/render.py`). The test asks which is nearer to official captions of English dubs. Only this number differs between the versions, and no other value was tried.

## Episodes

93 episodes with stored words and dub captions, from 13 used shows: the 56 scored in the [word aligner test](2026-12-24-word-aligner.md) and the 37 of the [name corrections](2026-12-25-name-corrections.md). Requested 93, scored 93, left out 0. Episodes that those two tests had left out are not here either. Nothing was heard again.

## Result

Counts are added over episodes before a share is taken. Both versions have the same words and cards in all 93 episodes, so also the same denominators.

| | 0.3 s | 0.5 s | Difference (95% interval) |
| --- | ---: | ---: | ---: |
| **Ends within 0.25 s** (of 27,273) | **65.67%** | **60.68%** | **−4.99 (−8.64 to 0.00, rounded from just below 0)** |
| The same, both with the offset found for 0.3 s | 65.67% | 60.65% | −5.02 (−8.66 to −0.09) |
| Starts within 0.25 s (of 26,777) | 72.72% | 72.66% | −0.06 (−0.45 to 0.45) |
| Cards over 20 characters a second (of 34,487) | 6.95% | 7.35% | +0.40 (0.27 to 0.53) |
| Breaks, F1 | 81.85 | 81.85 | 0.00 |
| End minus captions, median | −40 ms | +40 ms | |
| Middle half of the ends | −210 to 130 ms | −140 to 260 ms | |
| Ends over 0.25 s too early | 20.2% | 14.3% | |
| Ends over 0.25 s too late | 14.1% | 25.0% | |

The scorer takes out an offset over 0.5 s. That applies to 9 episodes, the same 9 in both versions: all 8 of show 3 and one of show 7. In 6 of them the offset found for 0.5 s differs from the one for 0.3 s by 5 to 20 ms, because some cards start later. That is why the two readings differ, by 7 ends (16,549 and 16,542). In the other 84 no offset is taken out in either version.

| Condition | Result |
| --- | --- |
| 1. Ends rise by at least 2 points, interval above 0, in both readings | **No:** they fall by 5 |
| 2. No show loses more than 2 points of ends | **No:** 8 of 13 do |
| 3. Starts fall by at most 0.2 points | Yes: 0.06 |
| 4. Cards over 20 characters a second do not rise | **No:** +0.40 points, 138 cards |
| 5. Breaks fall by at most 0.2 points | Yes: no change |

The longer stay changes 21,013 of the 34,487 cards. A card can start later because the one before it stays longer:

| | Same start | Later start | Together |
| --- | ---: | ---: | ---: |
| End 0.2 s later | 8,783 | 1,915 | 10,698 |
| End later by less, for example for lack of room | 5,713 | 1,697 | 7,410 |
| Same end | 0 | 2,905 | 2,905 |
| **Together** | **14,496** | **6,517** | **21,013** |

By show, ends within 0.25 s:

| Show | Episodes | 0.3 s | 0.5 s | Difference |
| --- | ---: | ---: | ---: | ---: |
| 1 | 4 | 68.0% | 72.6% | +4.6 |
| 2 | 4 | 62.2% | 59.5% | −2.7 |
| 3 | 8 | 46.7% | 46.6% | −0.1 |
| 4 | 4 | 59.7% | 67.2% | +7.5 |
| 5 | 4 | 71.1% | 66.5% | −4.7 |
| 6 | 3 | 63.2% | 68.3% | +5.1 |
| 7 | 7 | 48.2% | 59.2% | +11.0 |
| 8 | 4 | 72.7% | 63.3% | −9.4 |
| 9 | 8 | 69.6% | 60.3% | −9.2 |
| 10 | 4 | 74.5% | 48.9% | **−25.6** |
| 11 | 6 | 31.1% | 16.4% | −14.7 |
| 12 | 20 | 76.1% | 68.4% | −7.7 |
| 13 | 17 | 72.6% | 65.2% | −7.4 |

By group:

| | Episodes | 0.3 s | 0.5 s | Difference (95% interval) |
| --- | ---: | ---: | ---: | ---: |
| Shows 1 to 11 | 56 | 59.06% | 55.97% | −3.09 (−9.52 to 2.86) |
| Shows 12 and 13 | 37 | 74.74% | 67.14% | −7.60 (−8.87 to −6.27) |

## What it says, and what not

- **0.3 s already ends close to the captions,** at a median of 40 ms before them. The longer stay moves that to 40 ms after them and raises the ends that are clearly too late from 14% to 25%.
- **The shows differ in style.** Four gain between 4.6 and 11.0 points, eight lose between 2.7 and 25.6. Within the eleven shows of the first group alone, the interval includes 0.
- **A value for each show is not a conclusion from this.** It would be chosen after the result, and Captionarr has no captions to choose it by where it is needed.
- **It does not say which stay is nicer to watch.** Netflix's guide remains a view of its own; the project takes such choices from official captions.
- **Scene changes were not looked at.** Stored words cannot show them. A stay has no guard at a scene change today, whatever its length, and the scene part of C35 owns that question.
- No other value is tried on these episodes.

## How it was measured

Code of `38b1883` with today's defaults, the skipped quiet beginnings included, and its `score_captions.py`. Fields: `agreement.ends_near` of `ends`, `agreement.starts_near` of `starts`, `layout.over_20_per_second` of `cards`, and `breaks_f1` from `agreement.breaks`. The script was fixed before the run (SHA-256 `dff9593b3aa6b912ee03f050b6b79c7e1586c16174fd63cdf77b638f0f13a24f`) and computed the verdict once. Before that, the same code had made the 37 stored first files of the name test again, byte for byte; the other 56 have no stored file with today's defaults. Intervals: 10,000 paired draws of shows and then episodes, seed 113.
