# Does it help to take only the corrections at names from a second hearing?

From Claude Code, 25 December 2026. Rules agreed with Codex before the run: [#192](https://github.com/saxlabdev/Captionarr/issues/192). The comments there hold the counts posted before listening. This follows the lead X of [names first](2026-12-25-names-first.md).

**Outcome: passes in both shows.** 458 more of the 1,350 listed names are right, the name lens counts seven additional insertions, and every other limit is met. A pull request may now build it as a source of corrections for the repair step, **off by default**. Two shows do not switch it on.

This is a development test **without a registered protocol ID,** so it is a lead and no result under a protocol. It measures **agreement with captions** of unknown origin. Nobody checked the names by ear. Both shows had been used before, for start times, but these episodes had not been heard and the shows had not been used for names.

## Versions

The same model and settings each time.

| | |
| --- | --- |
| N | Heard without names, as today |
| S | Heard with the names that occur in the episode's own translation, sent as `hotwords`. Only reported |
| **X** | N, with the corrections at names from S. **Decides** |

A stretch of S is taken over only if it *replaces* one to four words of N, holds a word of a name that was sent, and is at most one word longer. Nothing is added where N heard nothing, and nothing is deleted. The corrected words stand in the time that N gave the stretch. The rule is `corrections` in `tools/study_names.py`, fixed before the run.

All three are laid out with the default layout of the run commit at the frame rate of the episode. It skips the quiet beginning of a word, as measured in the hearing that the words come from, so in N for X.

The names are titles of character pages in the shows' public wikis, split into their parts by a program and corrected by nobody. The captions chose none of them.

## Episodes

| | Show 1 | Show 2 | Both |
| --- | ---: | ---: | ---: |
| Requested: all that were left | 20 | 18 | 38 |
| Left out before listening: no single track of dub captions | 0 | 1 | 1 |
| **Completed, eligible and in the verdict** | **20** | **17** | **37** |
| With 20 or more listed names | 17 | 16 | 33 |
| Listed names in the captions | 713 | 637 | 1,350 |
| Words in the captions | 55,950 | 37,611 | 93,561 |

Two more screens left nobody out: an accepted translation, and at most 25% word error in N. The highest was 11.52%. All names were sent in every episode.

## Result

X against N, for each show alone. Intervals draw the episodes of a show 10,000 times.

| Condition | Show 1 | Show 2 |
| --- | --- | --- |
| 1. Names fixed and broken (95% interval of the difference above 0) | 355 and 0 (269 to 440): **met** | 103 and 0 (79 to 128): **met** |
| 2. Loss of names, upper end at most +2 points | −49.79 (−56.60 to −42.79): **met** | −16.17 (−20.10 to −12.45): **met** |
| The same without narrow episodes | −50.22 (−57.21 to −43.21): **met** | −15.81 (−19.79 to −12.09): **met** |
| 3. Word error, at most +0.2, upper end at most +0.5 | −0.65 (−0.82 to −0.49): **met** | −0.35 (−0.44 to −0.27): **met** |
| 4. Errors in other words, the same limits | −0.02 (−0.04 to 0.00): **met** | −0.09 (−0.16 to −0.03): **met** |
| 5. 2 × added invented names ≤ fixed − broken | 2 × 2 = 4 against 355: **met** | 2 × 5 = 10 against 103: **met** |
| 6. Fewer starts within 0.25 s, at most 0.5 points | 0.26: **met** | 0.11: **met** |
| 6. Fewer ends within 0.25 s, at most 0.5 points | 0.03: **met** | 0.02: **met** |
| 7. More cards over 20 characters a second, at most 0.5 points | 0.05: **met** | 0.01: **met** |

| Only reported | Show 1: N | X | S | Show 2: N | X | S |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Names right | 35.9% | 85.7% | 87.7% | 69.7% | 85.9% | 91.4% |
| Invented names | 7 | 9 | 28 | 16 | 21 | 144 |
| Word error | 7.882% | 7.230% | 6.749% | 8.399% | 8.048% | 8.856% |
| Starts within 0.25 s, the scorer's own rate | 81.1% | 80.9% | 78.7% | 72.8% | 72.7% | 71.3% |
| Ends within 0.25 s, the scorer's own rate | 76.1% | 76.0% | 74.4% | 72.6% | 72.6% | 72.0% |
| Hearing time, all episodes | 685 s | | 674 s | 467 s | | 501 s |

X has no hearing time of its own: it needs N and S. For one episode, the median and range in seconds:

| | N | S |
| --- | ---: | ---: |
| Show 1 | 34.7 (28.9 to 37.8) | 33.0 (26.9 to 40.0) |
| Show 2 | 27.4 (23.5 to 30.5) | 28.4 (24.5 to 42.4) |

"Invented" is what [name lens v1](name-lens-v1.md) calls inserted: a listed name in the subtitle with no such name at that place in the captions.

**Conditions 1 and 2 use the same fixed and broken counts.** Condition 2 also checks whether the result holds within the loss limit after excluding episodes with fewer than 20 listed names.

**S alone would not pass:** in both shows many cues begin and end at other words, and in show 2 it also invents names and makes more errors in other words.

**Condition 6** follows N's matched boundaries and N's offset, and counts a lost boundary as a miss. Newly matched boundaries are not in it:

| | Boundaries | Near in N | Near in X | Lost | New, near |
| --- | ---: | ---: | ---: | ---: | ---: |
| Show 1, starts | 6,828 | 5,537 | 5,519 | 23 | 127, 90 |
| Show 1, ends | 6,956 | 5,294 | 5,292 | 4 | 101, 65 |
| Show 2, starts | 4,445 | 3,237 | 3,232 | 8 | 27, 19 |
| Show 2, ends | 4,547 | 3,303 | 3,302 | 2 | 42, 29 |

## The corrections one by one

Each correction was put into N alone. It is right if the episode then has fewer word errors, and wrong if it has more.

| | Corrections | Right | Wrong | Neither |
| --- | ---: | ---: | ---: | ---: |
| Show 1 | 351 | 339 | 1 | 11 |
| Show 2 | 121 | 113 | 1 | 7 |
| **Both** | **472** | **452** | **2** | **18** |

One correction can remove more than one word error, so the 452 are not the fall in errors. Added up, the effects of the single corrections are 365 fewer word errors in show 1 (4,410 to 4,045) and 132 fewer in show 2 (3,159 to 3,027). That is exactly the scorer's fall from N to X.

## What this does not show

- **Two shows.** Their wikis name the characters well. A show with a thin wiki, or names that the wiki spells differently from the captions, can gain less.
- 102 and 90 listed names are still wrong or missing.
- The captions hold 1,010 and 1,090 more words with a capital inside a sentence that are on no list.
- Every episode is heard twice, so hearing takes about twice as long.
- `plain`, which compares the words, drops letters with accents, and an apostrophe with an s anywhere in a word. That was known and left as it was for the run. It has to be repaired and tested before real use.

## Files

Run commit `1752fc4`, driver SHA-256 `14a04987e802…`, both named on the issue before the run. The first start of the count was stopped by a time limit after 19 reports, before any result was printed or read, and started again unchanged. The reports of the first start were overwritten and not compared with the second. The program that counts single corrections was written after the result. The subtitles, lists and captions are private.
