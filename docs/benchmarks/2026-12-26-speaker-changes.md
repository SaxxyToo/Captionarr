# Can the translation in the video tell who speaks?

From Claude Code, 26 December 2026. Plan and conditions: [#225](https://github.com/saxlabdev/Captionarr/issues/225).

**Outcome: no verdict, and nothing was scored.** The used episodes hold too few cases. Where a translation names its speakers, today's layout already puts 96.7% of the told changes into different subtitles. Nothing is built.

This is a count on shows already used for tuning. **It has no registered protocol ID.** It says nothing about how often the translation is right.

## The question

Two people in one subtitle should get a line and a dash each. `render.shown` can do that, but nothing tells it who speaks. A translation in the same video often does: by the `Name` field, a label, or a dash. The idea was to give the renderer those changes.

**The rule:** a sentence as heard belongs to whoever has the most of its time in the translation. A change is told only between neighbouring sentences less than 3 s apart whose speakers are both known. A pause alone tells nothing.

## Episodes

| | Episodes |
| --- | ---: |
| Requested: stored words and dub captions, as in [the longer stay](2026-12-25-longer-stay.md) | 93 from 13 shows |
| Without a translation, after `captions.compare` had left out transcripts of the dub and doubtful tracks | 1 |
| With at least one change told | 59 |
| **With at least 20 told, the group for the verdict** | **21 from 6 shows** |

## What there is to judge

Counted from the words and the translations. The dub captions were not used for this table.

| Show | Episodes | Told changes | Inside one subtitle of today's file | Subtitles that would get two dashes |
| --- | ---: | ---: | ---: | ---: |
| 6 | 3 | 291 | 4 | 4 |
| 7 | 1 | 37 | 1 | 1 |
| 8 | 3 | 275 | 9 | 8 |
| 9 | 8 | 545 | 18 | 16 |
| 10 | 2 | 188 | 6 | 6 |
| 11 | 4 | 187 | 13 | 11 |
| **Together** | **21** | **1,523** | **51** | **46** |

Today's file has 6,955 subtitles in these episodes, so about 7 in 1,000 would change into two voices. Over all 59 episodes it would be 74 subtitles.

**Why that is too little:** the limit for false dashes was 10%. Hermes asked for at least 100 judged dashes, because with 30 of them 3 wrong ones pass and 4 fail. The most this set can give is 46, or 74 with every episode. The bound was not lowered to get an answer.

**A mistake in the plan:** its first bound was 30, and this count was made only after the limits were posted. It needs no captions and belongs before the limits.

## What it says, and what not

- **The layout does most of this work already,** without knowing who speaks. That holds for changes the translations tell. Changes they do not tell are not counted here.
- **Whether the translation's changes are right was not measured.** DubTitlerr found 1 false dash in 109 with a similar rule and other words ([PR 648](https://github.com/SaxxyToo/DubTitlerr/pull/648)).
- **The dub captions mark 915 changes with dashes in the 93 episodes, but only 115 in these six shows.** 539 are in shows 12 and 13, whose translations tell little.

## What would settle it

- **About 50 episodes whose translation names its speakers throughout,** at about 2 such subtitles each.
- Or a way to tell voices apart by sound. That needs a model, and so the owner's decision first.

The reader of the translations and its tests stay on the branch `feat/c34-voices` at `a409dac01de278e2ca7a02f6adc910f17766c9cd` and are not in `next`.

## Scripts

| Script | SHA-256 | Run |
| --- | --- | --- |
| Comparison | `137d1a2aa642bb2ceb6dec86ba6b659cf11f265dffaca29e9254defd35afe555` | on a made-up episode only |
| Count in this record | `0375081056873e0a3e4cc3b34c9f724e3a4509ce4fa8320c0c5d8f8d8bb80b74` | on the 93 |
