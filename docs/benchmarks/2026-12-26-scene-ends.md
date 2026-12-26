# Should a subtitle end at a scene change?

From Claude Code, 26 December 2026. Rules agreed with Hermes before the run: [#217](https://github.com/saxlabdev/Captionarr/issues/217). It takes the question that [the longer stay](2026-12-25-longer-stay.md) left open.

**Outcome: not by this rule for every show. Nothing is built.** In six shows official captions end at a cut 6.5 times as often as by chance. But the rule, tried on six others, helps four shows and harms two. Three of the five conditions fail.

This is a development test on shows already used for tuning. **It has no registered protocol ID,** so it is a lead and no result under a protocol. It measures **agreement with captions** of unknown origin. Nobody watched the two versions.

## Episodes

| | Shows | Episodes |
| --- | ---: | ---: |
| Requested: stored words and dub captions, as in the longer stay | 13 | 93 |
| Left out: an offset over 0.5 s between captions and words | 1 whole show, and 1 episode of another | 9 |
| Step 1, to look at | 6 | 52 scored |
| Step 2, to test on | 6 | 32 scored |

The groups were drawn with a fixed seed before any cut was read. Both large shows, with 20 and 17 episodes, fell into step 1. The shows keep the numbers of the longer stay.

## Step 1: what captions do

An end is **at a cut** when one lies within two frames of it. **Chance** is the mean of the same count with all cuts moved by 1, 2 and 3 s both ways.

| Show | Episodes | Caption ends at a cut | Chance | Times |
| --- | ---: | ---: | ---: | ---: |
| 1 | 4 | 33.6% | 6.3% | 5.31 |
| 4 | 4 | 33.4% | 3.8% | 8.70 |
| 5 | 4 | 30.6% | 4.8% | 6.37 |
| 6 | 3 | 11.5% | 3.6% | 3.23 |
| 12 | 20 | 32.8% | 5.0% | 6.54 |
| 13 | 17 | 40.0% | 6.0% | 6.70 |
| **Together** | **52** | **33.8%** | **5.2%** | **6.50** |

Captionarr knows no cuts. Its ends lie at one in 11.4% of the cards, 2.43 times chance, so a part of it comes from the speech. Up to half a second after a cut, 2.2% of the captions and 11.3% of Captionarr's cards run on.

The rule below would change 2,259 of 19,964 cards, or 11.3%. Both conditions for going on were met: at least 1.5 times chance in four shows, and at least 2% of the cards.

## Step 2: the rule

**If the last word has ended before a cut, and the subtitle would end at most 0.5 s after that cut, it ends two frames before the cut.** Only the first cut after the last word counts. The end does not move if it would then lie before the last word, or if the card would be shorter than 20 frames. No other value was tried.

| Show | Episodes | Changed cards | Of these, ends within 0.25 s (compared) | All ends within 0.25 s | Difference | Cards over 20 characters a second |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| **2** | 4 | 125 | 88.1% to 51.5% (101) | 62.15% to 58.83% | **−3.32** | 8.16% to 8.74% |
| **7** | 6 | 199 | 49.5% to 11.0% (182) | 47.99% to 43.71% | **−4.27** | 6.78% to 7.66% |
| 8 | 4 | 206 | 56.0% to 90.6% (191) | 72.66% to 77.80% | +5.14 | 4.95% to 5.93% |
| 9 | 8 | 184 | 52.0% to 77.0% (148) | 69.58% to 71.22% | +1.64 | 6.38% to 6.81% |
| 10 | 4 | 159 | 65.5% to 77.9% (145) | 74.50% to 76.06% | +1.56 | 5.19% to 6.92% |
| 11 | 6 | 94 | 19.1% to 77.5% (89) | 31.09% to 35.02% | +3.93 | 4.13% to 4.30% |
| **Together** | **32** | **967** of 11,113 | **55.5% to 63.2%** (856) | **59.90% to 60.66%** of 8,774 | **+0.75** | **6.01% to 6.74%** |

| Condition | Result |
| --- | --- |
| 1. More of the changed cards end within 0.25 s, interval above 0 | **No:** +7.71 points, but −21.15 to 35.16 |
| 2. Ends do not fall over all cards | Yes: +0.75 (−2.13 to 3.44) |
| 3. No show loses more than 1 point of ends | **No:** show 2 loses 3.32, show 7 loses 4.27 |
| 4. Cards over 20 characters a second rise by at most 0.2 points | **No:** +0.73 (0.41 to 1.17) |
| 5. Starts and breaks unchanged | Yes |

223 ends are right now and were not before; for 157 it is the other way round. A changed card ends 0.22 s earlier at the median. In 511 of the 967 the next card follows within 12 frames of the new end.

## Why the shows differ: a look after the result

The count of step 1, made on the test shows **after** the verdict was known. It changes nothing in it.

| Show | Caption ends at a cut | Chance | Times | Captions that run on after a cut | Effect of the rule on ends |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2 | 16.0% | 5.4% | 2.99 | **16.3%** | −3.32 |
| 7 | 3.5% | 3.5% | 1.00 | **16.9%** | −4.27 |
| 8 | 11.9% | 5.4% | 2.22 | 5.5% | +5.14 |
| 9 | 5.3% | 4.0% | 1.33 | 5.5% | +1.64 |
| 10 | 10.3% | 4.1% | 2.50 | 8.2% | +1.56 |
| 11 | 3.4% | 3.1% | 1.10 | 2.9% | +3.93 |

- **The habit is not general.** In step 1 the captions ended at a cut in 11.5% to 40.0% of the cases, here in 3.4% to 16.0%. The first group happened to hold the shows that do it most.
- **The two shows that lose are those whose captions run on after a cut,** in about one of six cards.
- **In show 11 the captions do not aim at cuts, and the rule still helps.** Its captions end early in general, as the longer stay showed. So there the gain is no sign that the cut matters.

## What it says, and what not

- **A rule for every show is not supported.** Captionarr cannot know which habit a show has where it is needed, because there are no captions to learn it from.
- **It does not say which version is nicer to watch.** Netflix's guide asks for the end at the cut, and that remains a view of its own.
- **Fast cards are a cost of their own.** Condition 4 fails by more than three times its limit, and no show gains without more of them.
- Captions may have been timed to another release of the video. That can hide a habit, and it was not checked.
- `scdet` also reports flashes and misses soft fades. How well it finds the cuts of real episodes was not checked.
- Starts at cuts were counted in step 1 (28.5%, 5.31 times chance) and not tested.
- **The rule is not adjusted on these episodes.**

## How it was measured

Code of `38b1883` with today's defaults. Cuts: ffmpeg 9.1, `scdet` at threshold 10 on the picture reduced to 480 pixels in width, the time of the first frame of the new scene. Reading them took 180 s for an episode at the median in step 1 and 112 s in step 2, with three at the same time over the network. Fields: `agreement.ends_near` of `ends`, `agreement.starts_near` of `starts`, `layout.over_20_per_second` of `cards`, and `agreement.breaks`. Intervals: 10,000 paired draws of shows and then episodes, seed 113.

**The scripts were published before their runs.** Step 1: `5dde54d4579d070bd861b27273019a8821129814dd6f066c6b5762e5f0bccf01`. **The first script of step 2 (`c194f37a…`) had a mistake:** it took the scorer's numbers of the cards for those of the layout, though the scorer leaves out cards without a word. A check in it stopped the run before any score was computed. The corrected script, `e70eb849b7dc6a9651a7b559de8447f3850c5d9aabf2ed30be68a0e3667bf629`, was published and then computed the verdict once.
