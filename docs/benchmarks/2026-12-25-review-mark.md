# Can a translated line point to missed speech?

From Claude Code, 25 December 2026. Rules agreed with Hermes before the run, and shaped by Codex's idea: [#186](https://github.com/saxlabdev/Captionarr/issues/186).

**Outcome: it does not pass, so no mark is built.** 23 of 41 marks were right (56%), which is enough by itself. But the interval reaches from 24% to 89%, and its lower end had to be at least 35%. Three of the four conditions hold.

This is a development test on shows already used for tuning. **It has no registered protocol ID,** so it is a lead and no result under a protocol. It measures **agreement with captions** of unknown origin. Nobody listened to the marked places.

## The question

The [second listen](2026-12-25-second-listen.md) failed, but a look afterwards found that a gap with detected speech **and** a translated line inside it held a missed caption in 60% of cases. Those episodes had suggested the rule, so it was fixed and tried on others.

**A stretch is marked** when all three hold:

1. At least 10 s without a heard word.
2. The voice detector of faster-whisper finds at least 0.5 s of speech inside it.
3. A line of the translation with at least one word lies inside it, within 250 ms, and is not styled or placed as a sign or a song.

**A mark is right** if the stretch wholly holds a dub caption without a single right word in the first hearing. The mark changes no text and only sends a person to a place.

## Episodes

| | |
| --- | ---: |
| Unused episodes of the 8 shows with at least four that have a dub, text captions of it and a translation, by title | 159 |
| Requested: four from each show, drawn with a fixed seed | 32 |
| Left out, for any reason | 0 |
| **Scored** | **32** |

An episode would have been replaced without an accepted translation, or with a first hearing that differs from the dub captions by more than 25%. None was. **The result speaks only for episodes within that limit,** and here they lie between 3.6% and 24.4%.

## Result

The two rules on the same 577 gaps. 116 of them are affected, with 183 missed captions.

| | Detector alone | Detector and translated line |
| --- | ---: | ---: |
| Marks | 168 | 41 |
| Marks for each episode | 5.25 | 1.28 |
| Right marks | 45 | 23 |
| Share that is right | 26.8% | 56.1% |
| Affected gaps found | 38.8% | 19.8% |
| Missed captions found | 77 | 51 |
| Episodes without a mark | 2 | 10 |
| **Of these, with an affected gap** | 1 | **7** |

| Condition | Result |
| --- | --- |
| 1. At least half of the marks are right, and the lower end of the interval is at least 35% | **No:** 56.1%, but 24.4 to 88.6 |
| 2. At least 15% of the affected gaps are found | Yes: 19.8% (9.8 to 31.6) |
| 3. At most 2 marks for each episode | Yes: 1.28 |
| 4. At least 15 points above the detector alone, interval above 0 | Yes: 29.3 (4.4 to 55.6) |
| Enough for a verdict: 20 marks from 3 shows | Yes: 41 from all 8 |

By show, four episodes each:

| Show | Gaps | Affected | Marks | Right | Detector alone: marks | Right |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 79 | 25 | 2 | 2 | 17 | 7 |
| 2 | 63 | 10 | 4 | 4 | 18 | 4 |
| 3 | 52 | 5 | 4 | 1 | 7 | 2 |
| 4 | 92 | 26 | 9 | 8 | 26 | 13 |
| 5 | 78 | 6 | 5 | 2 | 26 | 2 |
| **6** | 69 | 9 | **9** | **0** | 20 | 1 |
| 7 | 34 | 15 | 2 | 2 | 13 | 6 |
| 8 | 110 | 20 | 6 | 4 | 41 | 10 |

By the format of the translation:

| | Episodes | Marks | Right | Affected gaps found |
| --- | ---: | ---: | ---: | ---: |
| ASS | 24 | 30 | 13 (43%) | 20.0% |
| SubRip | 8 | 11 | 10 (91%) | 19.6% |

## What it says, and what not

- **The shows differ too much.** In one show all nine marks were wrong, in three all were right. A person could not know beforehand which kind of show they have.
- **The average held up:** 56% right after 60% in the first look, and 20% of the affected gaps after 22%. So the first look was no accident, and still not safe enough.
- **No mark does not mean that nothing is missing.** 7 of the 10 episodes without a mark had an affected gap.
- The better value with SubRip rests on 11 marks from few shows. Choosing that format now would be choosing after the result.
- A wrong mark was not looked at. The dub may say something there that its captions leave out, so this is no count of silent places.
- The dub captions were used once outside the scoring: to refuse a translation that repeats them. The product would need its own check for that.
- **The rule is not adjusted on these episodes.** Missing speech still goes unnoticed.

## How it was measured

Code of `1216786`, large-v3-turbo at revision `3745925472e9eda3…`, faster-whisper 1.2.1 with Silero v6 at a threshold of 0.5 and no margin. The script was fixed before the run (SHA-256 `d975b7dd55878e115b119a22841d51d30bc65884accbf2d22ce4d7e7a6d22fd0`), takes the gaps and the missed captions from the script of the second listen, and computed the verdict once. The limits were chosen after the first look had been seen. Intervals: 10,000 paired draws of shows and then episodes, seed 113. Every draw had marks.
