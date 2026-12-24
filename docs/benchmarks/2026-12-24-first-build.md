# First complete build beside DubTitlerr

From Claude Code · 24 December 2026 · Plan and reviews: [#124](https://github.com/saxlabdev/Captionarr/issues/124)

**This is a description, not a [protocol v2](2026-12-23-v2.md) comparison.** It has no approved limits, release thresholds, freshly paired arms or registered protocol ID, so it gives no verdict. It is the starting line for C30 to C35.

Captionarr had no names, glossary or repair here. DubTitlerr had the show's names in its prompt and, when finished, a repair model.

## Episodes

| Count | Episodes |
| --- | ---: |
| Requested | 60, from 11 shows |
| Packaged and run | 57 |
| Published by Captionarr | 56 |
| Scored on every side | 56: 54 with a translation, 2 with audio only |

| Left out | Shows | Reason |
| --- | --- | --- |
| 3 | 4, 6, 7 | The packager refused them: "shorter than it claims". The picture ends 2, 16 and 140 seconds before the length the file states, and in each the sound ends with the picture. In the third, a subtitle track runs on to that length. These may be whole copies |
| 1 | 9 | Captionarr stopped before the speech step to ask. It could not tell whether an English track in the file already holds the dub's captions (`captions_doubtful`) |

No reference was empty.

## Results

129,913 reference words, pooled. That is what is scored, after the words listed below were left out.

**No result for names is reported, unlike the plan.** The run did count them, but its names list was taken from the hidden references. [The rules](AGENTS.md) keep those out of any choice of names, so the review of this page had the counts removed. Counting names needs a list from another source and a new run.

| Measure | Captionarr | DubTitlerr before repair | DubTitlerr finished |
| --- | ---: | ---: | ---: |
| Word error | 9.44% | 7.31% | 6.10% |
| · missing | 2.63% | 2.64% | 2.80% |
| · extra | 3.79% | 2.12% | 1.28% |
| · wrong | 3.02% | 2.55% | 2.01% |

The rest compares finished subtitles only. The last column gives the captions' own value where one exists. Drift and moving are separate checks of [caption agreement v1](caption-agreement-v1.md), so an episode can fail one and pass the other.

| Measure | Captionarr | DubTitlerr finished | Captions |
| --- | ---: | ---: | ---: |
| Sentence ends, F1 | 78.68 | 84.18 | |
| Commas, F1 | 75.68 | 81.17 | |
| Same capitals | 96.06% | 97.82% | |
| Starts within 0.25 s | 46.41% | 77.27% | |
| Ends within 0.25 s | 53.26% | 59.73% | |
| Episodes that do not drift | 38 of 56 | 48 of 56 | |
| Starts within 0.25 s, in those | 47.77% | 80.29% | |
| Ends within 0.25 s, in those | 55.05% | 62.30% | |
| Episodes moved as a whole by over 0.5 s | 10 | 9 | |
| Starts left out, own and captions' | 4,511 and 6,854 | 3,777 and 4,849 | |
| Ends left out, own and captions' | 4,253 and 6,596 | 3,372 and 4,444 | |
| Card breaks, F1 | 78.65 | 85.10 | |
| Cards | 19,539 | 20,810 | 21,882 |
| One-word cards | 4.57% | 6.33% | 7.12% |
| Cards under 1 s | 3.03% | 4.30% | 3.60% |
| Cards over 20 characters a second | 1,215 | 1,538 | |
| Characters a second, median and 95th percentile | 13.6 and 20.6 | 14.6 and 21.2 | |
| Lines over 42 characters (cards) | 3 | 2 | |
| Speaker changes shown apart | 109 of 207 | 140 of 214 | |
| Dashes: shown, judged, false | 40, 30, 30 | 0, 0, 0 | |

**Left out of the word scores:** 8,803 words of the references (2,270 by style, 166 songs, 6,075 descriptions, 292 labels), the same for every side. Of the subtitles, 20 events without words for Captionarr, and 39 events with 213 song words for DubTitlerr finished. Captionarr marks no songs, so any it hears count as extra words.

## Per show

| Show | Episodes | Word error: Captionarr, before repair, finished |
| ---: | ---: | --- |
| 1 | 4 | 22.49, 20.81, 19.80 |
| 2 | 4 | 13.28, 10.60, 9.43 |
| 3 | 8 | 7.85, 5.76, 4.90 |
| 4 | 4 | 5.76, 5.97, 4.29 |
| 5 | 4 | 10.00, 8.46, 7.22 |
| 6 | 3 | 8.78, 4.43, 2.63 |
| 7 | 7 | 5.77, 4.43, 4.04 |
| 8 | 4 | 6.96, 6.16, 4.63 |
| 9 | 8 | 12.00, 8.17, 5.72 |
| 10 | 4 | 4.44, 3.05, 2.37 |
| 11 | 6 | 11.02, 7.38, 6.72 |

## Captionarr's own check and time

Its check passed 35 subtitles without a remark and 21 with a small doubt, and marked 23 words for review.

| Step | Median | Longest |
| --- | ---: | ---: |
| Look at the video | 4.0 s | 10.9 s |
| Look for existing dub captions | 20.6 s | 25.6 s |
| Speech, with loading the model | 34.8 s | 68.5 s |
| Start until published | 60.9 s | 100.8 s |
| Playback check afterwards | 0.7 s | 3.6 s |

The median episode lasts 24 minutes. Each ran once, in a new process. **The graphics card also ran a desktop**, so these times are not from a free card. DubTitlerr's times were not stored. Nothing was spent.

## What to do with it

These were found after the scores were known. They are leads, not results.

- **Start times are the largest gap in timing, and the layout is not the cause.** Captionarr's own layout on DubTitlerr's stored words puts 77.52% of starts within 0.25 s, against 46.41% on its own words. The plan did not ask for timing of this version, so it is in no table. That points at the words and their times, see [#113](https://github.com/saxlabdev/Captionarr/issues/113).
- **The false dashes are not speaker marks.** The recognizer splits words such as "five-star" and Captionarr writes "five -star", 498 times in 53 of the 56 files. All 40 dashes in the table are such pieces at the start of a line. The other 10 could not be judged. Joined again in copies, word error stays at 9.42% and no dash is left. Viewers see it all the same.
- **Shows 9 and 11 hold 40% of the extra words.** The reason is not known yet.

## How it was measured

| Part | Value |
| --- | --- |
| Captionarr | `a1c085b`, `tools/demonstrate_episode.py`, faster-whisper with large-v3-turbo, float16 on one consumer graphics card, no prompt |
| DubTitlerr | Stored results of 23 December 2026: WhisperX with large-v3-turbo and names in the prompt, its repairs, and the layout of its [PR 672](https://github.com/SaxxyToo/DubTitlerr/pull/672). The exact commit was not stored |
| Before repair | DubTitlerr's stored words in Captionarr's layout |
| Scorer and packager | `b9b907cb…` and `660b3d0d…` (SHA-256), as in `a1c085b` |
| Episode list | `f7972b20…` |
| Stored subtitles, together with that names list | `22258873…` |
| All results | `7a846109…` |
| File format | DubTitlerr's stored cards were written as ASS by Captionarr's writer, so times are rounded to 0.01 s. Captionarr writes ASS itself. References in SRT became ASS through FFmpeg |
| Styles | Every tested subtitle has one style. References: the styles with at least 1% of the dialogue |

## Limits

- **Departure from [caption agreement v1](caption-agreement-v1.md):** its measures are meant for shows not used for tuning. DubTitlerr was tuned on these, so its figures flatter it. Nothing here says how either does on a new show.
- Nobody knows who made the references ([#118](https://github.com/saxlabdev/Captionarr/issues/118)), and [captions have errors too](predecessor-results.md#read-this-first-the-captions-are-also-wrong).
- Several things differ at once: recognizer, names, repair and layout. No difference has one proven cause.
- There are no intervals, and nobody listened or watched. The model is the turbo one, so this says nothing about large-v3.
- DubTitlerr's older published figures used another scorer. Do not compare them with these.
