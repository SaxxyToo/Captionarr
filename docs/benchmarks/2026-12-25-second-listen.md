# Does a second listen to long gaps recover missed lines?

From Claude Code, 25 December 2026. Rules agreed with Codex before the run: [#186](https://github.com/saxlabdev/Captionarr/issues/186).

**Outcome: no.** Both versions fail, so no second listen is built. A mark for review from the sound alone would be wrong about three times in four. With a translated line in the same gap it was right in 60%, which is a lead found afterwards.

This is a development test on shows already used for tuning. **It has no registered protocol ID,** so it is a lead and no result under a protocol. It measures **agreement with captions** of unknown origin. Nobody checked the added lines by ear.

## Why it was tried

On the 56 episodes, 1.52 of every 100 caption words had nothing heard during their caption, up to 11.4 in one episode. Half of the words missed between two heard words lay in 48 gaps with eleven or more missed words each. That looked like whole stretches the recogniser had skipped.

## Versions

Every stretch of 10 s or more without a heard word was heard once more, with 1 s on both sides, by the same model at temperature 0. A passage was kept with an average log probability of at least −0.7 and a compression ratio of at most 2.4, and only its words wholly inside the gap.

| | Gaps heard again |
| --- | --- |
| A | None, as today |
| L | All |
| V | Those where the voice detector of faster-whisper finds at least 0.5 s of speech |

## Result

| Episodes | |
| --- | ---: |
| Requested, from 11 shows | 60 |
| Left out before listening: 3 not packaged, 1 held | 4 |
| Heard and scored | 56 |
| Left out of the verdict, because they have only the dub's sound and no accepted translation | 2 |
| **In the verdict** | **54** |

The 54 have 126,404 caption words and 863 gaps. In all 56 the first hearing gave exactly the stored words.

| | A | L | V |
| --- | ---: | ---: | ---: |
| Missing words | 3,374 | 2,944 | 3,089 |
| Wrong words | 3,829 | 3,770 | 3,742 |
| Extra words | 4,529 | 5,203 | 4,882 |
| **Word error** | **9.281%** | **9.428%** | **9.266%** |

| Condition | L | V |
| --- | --- | --- |
| 1. Word error falls by 0.3 points or more, interval above 0 | **No:** −0.146 (−0.463 to 0.180) | **No:** 0.015 (−0.280 to 0.323) |
| 2. At least 80% of the added words at their caption word | **No:** 473 of 1,105, 43% | **No:** 365 of 639, 57% |
| 3. No show worse by more than 0.1 points, by the value itself without an interval | **No:** 8 of 11 are, by up to 0.76 | **No:** 5 of 11 are, by up to 0.57 |
| 4. At most a quarter more time | Yes: 17.6% | Yes: 8.0% |
| 5. Nothing kept from made-up sound | **No:** 1 or 2 words from noise, a tone, chords and beats | Yes |

Change in word error by show, 1 to 11. **Here a minus is better,** while condition 1 above gives the fall, where a plus is better:

| | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| L | −0.475 | 0.763 | −0.304 | 0.427 | 0.448 | 0.264 | 0.203 | −0.295 | 0.254 | 0.141 | 0.676 |
| V | 0.087 | 0.569 | −0.598 | 0.124 | 0.124 | 0.083 | 0.000 | −0.325 | 0.169 | 0.000 | 0.279 |

**The gaps by length.** A missed caption is one inside the gap without a single right word. The longest gap is 58 s:

| Length | Gaps | Seconds | With a missed caption | Still empty, L and V | Words added, L and V |
| --- | ---: | ---: | ---: | ---: | ---: |
| 10 to 15 s | 287 | 3,506 | 56 | 42 and 49 | 155 and 86 |
| 15 to 20 s | 170 | 2,941 | 34 | 20 and 26 | 169 and 85 |
| 20 to 30 s | 266 | 6,859 | 47 | 29 and 39 | 497 and 305 |
| 30 to 40 s | 90 | 3,044 | 15 | 9 and 11 | 148 and 107 |
| 40 s and more | 50 | 2,308 | 15 | 10 and 12 | 139 and 57 |
| **All** | **863** | **18,658** | **167** | **110 and 137** | **1,108 and 640** |

These are pieces as heard, and three units appear in this record:

| Unit | L | V |
| --- | ---: | ---: |
| Pieces as heard | 1,108 | 640 |
| Words by the scorer's rule, each piece for itself. **Condition 2 uses these, as fixed before the run** | 1,105 | 639 |
| Words in the finished subtitle, as the change in missing and extra words shows | 1,104 | 638 |

The last step is one word in one episode, the same in both versions: it was heard in two pieces, and the subtitle joins them.

**Made-up sound,** 30 s each. V kept nothing anywhere. Words kept by L:

| | Quiet (0.03) | Loud (0.3) |
| --- | ---: | ---: |
| Silence | 0 | |
| White noise | 2 | 2 |
| Brown noise | 0 | 0 |
| 440 Hz tone | 1 | 1 |
| Pulsed chords | 2 | 1 |
| Beats | 2 | 1 |

- **Of 1,774 passages heard in the gaps, L kept 335.** The others missed a limit or had no word wholly inside the gap.
- **Most gaps with a missed caption stayed empty:** 110 of 167 with L, 137 of 167 with V.
- **Kept passages without a single match:** 249 of 335 with L, 89 of 143 with V. They were to be sorted one by one before an adoption. Nothing is adopted, so that was not done. Sung lines and signs may be among them, so this is no count of invented lines.
- **The two episodes with audio only** got worse with both: 20.57% to 21.47% and 20.69%, 8.21% to 8.55% and 8.38%.

## Could the detector mark gaps for a person?

Looked at after the result, so only an indication. With at least 0.5 s of detected speech, 259 of 863 gaps would be marked, about five for each episode. 67 of them (26%) hold a missed caption, and together they cover 141 of the 333 missed captions. A higher limit up to 8 s does not get above 31%. **That is too many false marks to be worth a person's time.**

**With a translated line it looks better.** Codex proposed this look after the result. It uses only the translation track that `package_inputs.py` had accepted, and a line counts if it lies inside the gap, within 250 ms, and is not styled or placed as a sign or a song:

| Mark | Gaps marked | For each episode | Hold a missed caption | Of the 167 affected gaps | Of the 333 missed captions |
| --- | ---: | ---: | ---: | ---: | ---: |
| Detected speech | 259 | 4.8 | 67 (26%) | 40% | 141 |
| **Detected speech and a translated line** | **62** | **1.1** | **37 (60%)** | **22%** | **93** |
| Detected speech without such a line | 197 | 3.6 | 30 (15%) | 18% | 48 |
| A translated line alone | 195 | 3.6 | 70 (36%) | 42% | 168 |

A translated line is no proof that this dub says anything there, so it may only point a person to a place and never give words. It misses most gaps and needs a translation. **The numbers come from the same episodes that suggested the idea.** Before a mark is built, the rule has to be fixed and tried on others.

## What it says, and what not

- It agrees with the predecessor's test of 473 gaps ([DubTitlerr #592](https://github.com/SaxxyToo/DubTitlerr/issues/592)), with another program and other gaps.
- V gained on two shows, by 0.60 and 0.33 points. Choosing those shows now would be choosing after the result.
- It covers this model and this way of asking. **Another recogniser is a new question** and needs its own rules.
- Missing speech therefore still goes unnoticed, as [the architecture](../ARCHITECTURE.md) says.

## How it was measured

Code of `1109089`, large-v3-turbo at revision `3745925472e9eda3…`, faster-whisper 1.2.1 with Silero v6. The script was fixed before the run (SHA-256 `037ef925e0c429840c39336da5b0bec5a48cb43270a551996c09c892775bcf28`) and ran once. Listening never opened a caption file. An added word matches when the same word has a caption card around its middle, within 250 ms, one to one and in order. Intervals: 10,000 paired draws of shows and then episodes, seed 113.
