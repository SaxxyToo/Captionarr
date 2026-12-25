# What DubTitlerr already tested

From Claude Code · 23 December 2026 · Results of DubTitlerr 0.9.x

Use this page to avoid repeating a test, or to pick a better one. **None of these numbers says anything about Captionarr.** They are leads for its own [registered tests](README.md), and most of them come from the same 50 to 65 episodes the ideas were tuned on. Each row links to its full record.

Unless noted, a score compares subtitles with hidden official dub captions. "Points" are percentage points.

## Read this first: the captions are also wrong

One listener checked 80 clips (4,398 words) against the audio ([record](https://github.com/SaxxyToo/DubTitlerr/issues/610#issuecomment-7979160536)):

| Subtitles | Wrong, missing or extra words, by ear |
| --- | ---: |
| Official dub captions | 1.9% |
| DubTitlerr 0.9.0 | 2.4% |

Across [60 dubbed episodes](https://github.com/SaxxyToo/DubTitlerr/issues/610#issuecomment-7979143152), word error against captions was 5.31% for all delivered dialogue and 5.09% for dialogue during captioned speech. Both figures use the same episodes. A disagreement with the captions can reflect an error on either side.

In 80 places where two versions agreed with each other and not with the caption, the ear sided with them 43 times and with the caption 36 times ([record](https://github.com/SaxxyToo/DubTitlerr/issues/605#issuecomment-7977393941)).

**For C00:** the owner decided on 23 December 2026 to use both. Versions are compared against captions, and the final word target is judged by ear.

**Treat the by-ear figures as weak.** The listener was not confident in this check. Claude Code then looked at how it was built, which is private because it holds subtitle text, and found:

- Half the questions covered about one second of speech, with 1.2 seconds on either side.
- The answer choices were on screen before the sound played, and the text around the gap came from the captions. Both steer the answer.
- The marked spot assumed evenly spaced words, so it could be off.
- Questions overlapped. 104 of 232 played sound that another question also played, and 29 showed another question's choice in the text around the gap.
- No planted mistakes showed whether errors would be noticed. Of 54 checks where every version agreed, 53 were answered "correct".
- All clips came from shows already used for tuning.

It supports one careful conclusion: a caption score mixes our mistakes with the captions' own. It does not show how large either share is, and it does not show that DubTitlerr reached 3%.

## Where DubTitlerr ended

| Measure | Result | Population |
| --- | --- | --- |
| Word error | 4.96% | 60 episodes of shows used for tuning, 6 more without a score |
| Word error | 6.76% | 13 episodes of new shows, 16 more without a score |
| Names spelled right | 91.6% tuned, 94.0% new | the same two sets |
| Sentence ends, commas (F1) | 94.1, 80.8 | 60 episodes |
| Capitals right | 97.8% | 60 episodes |
| Subtitle starts within 0.25 s of the caption | 74.8% | 60 episodes |
| Subtitle ends within 0.25 s of the caption | 58.9% | 60 episodes |
| Card breaks (F1) | 86.5 | 60 episodes, each show with weights fitted on the others |
| One-word cards | 6.4%, captions 6.6% | 60 episodes |
| Cards under 1 s | 4.4%, captions 3.7% | 60 episodes |
| Speaker changes shown apart | 71.6% | 65 episodes, before repair |

The first three rows are finished subtitles after repair ([record](https://github.com/SaxxyToo/DubTitlerr/issues/450)). The punctuation, timing and card rows replay stored transcripts and repairs. The timing and card rows are from [PR 672](https://github.com/SaxxyToo/DubTitlerr/pull/672). [Caption agreement v1](caption-agreement-v1.md#the-predecessor-by-these-rules) counts them again by stricter rules.

**What is still wrong.** More than half of the word errors are missing words. Commas are the weakest punctuation. Of 285 names missed, 136 were absent from the subtitles, and 104 of those were already in the glossary ([record](https://github.com/SaxxyToo/DubTitlerr/issues/605#issuecomment-7977467791)). A better glossary cannot fix a name nobody transcribed.

## Worked: start from these

| Idea | Effect | Record |
| --- | --- | --- |
| WhisperX with large-v3-turbo and the show's names before every chunk, replacing a whisper.cpp server | Word error 6.67% to 5.58%, names 80.9% to 86.1%, after repair, 55 episodes | [#527](https://github.com/SaxxyToo/DubTitlerr/issues/527) |
| Choosing the prompt's names per episode from its subtitles | Names 83.7% to 85.9%, before repair, 60 episodes | [PR 676](https://github.com/SaxxyToo/DubTitlerr/pull/676) |
| Trying again when a chunk gets stuck repeating | Repeated words 683 to 27 on 20 stretches | [#628](https://github.com/SaxxyToo/DubTitlerr/issues/628) |
| Lossless upload instead of 32 kbps mp3 | Word error 8.66% to 7.00%, 12 episodes | [#527](https://github.com/SaxxyToo/DubTitlerr/issues/527) |
| Front-centre channel of surround audio | Word error 7.44% to 7.18% against the full mix, 65 episodes | [#465](https://github.com/SaxxyToo/DubTitlerr/issues/465#issuecomment-7937383631) |
| Spelling a near-miss name as nearby subtitles spell it | Names 69.9% to 74.6% before WhisperX, no model used | [#339](https://github.com/SaxxyToo/DubTitlerr/issues/339#issuecomment-7902709041) |
| A small hosted repair model, ten lines per request | About $0.02 for 26 episodes, and as good as models costing over ten times more | [comparison](https://github.com/SaxxyToo/DubTitlerr/blob/main/docs/wiki/Choosing-a-repair-model.md#measured-end-to-end-december-2026) |
| Speakers named or marked in the file's own subtitles | Changes shown apart 61.9% to 71.6%, 1 wrong dash of 109 | [PR 648](https://github.com/SaxxyToo/DubTitlerr/pull/648) |
| Speakers by voice where no subtitle tells | 71.6% to 81.4%, 4 wrong dashes of 215. Built, never merged | [PR 673](https://github.com/SaxxyToo/DubTitlerr/pull/673) |
| Ending subtitles where professional captions do, with learned weights | Break places F1 83.6 to 86.5, one-word cards 9.3% to 6.4% | [PR 672](https://github.com/SaxxyToo/DubTitlerr/pull/672) |

## Did not work: do not repeat without a new idea

| Idea | What happened | Touches | Record |
| --- | --- | --- | --- |
| Listening again to gaps in the transcript | 473 gaps, four ways. Saved about 0.15 points at best, and 34 of 106 added lines matched nothing | C32 | [#592](https://github.com/SaxxyToo/DubTitlerr/issues/592) |
| Removing music before transcription | Word error 7.18% to 7.59%, 65 episodes | C33 | [#465](https://github.com/SaxxyToo/DubTitlerr/issues/465#issuecomment-7937383631) |
| High-pass and compression filter | No gain inside captioned lines, more invented text outside them | C33 | [#527](https://github.com/SaxxyToo/DubTitlerr/issues/527) |
| whisper.cpp's own voice detection | Missing words 2.2 to 9.4 points at the gentle setting | C32 | [#527](https://github.com/SaxxyToo/DubTitlerr/issues/527) |
| Camera cuts for display timing | 20 of 23,456 cards differed, scores the same, at the cost of decoding every video | C35 | [PR 653](https://github.com/SaxxyToo/DubTitlerr/pull/653) |
| Speaker changes guessed from pauses | 59 wrong and 7 right | C34 | [#630](https://github.com/SaxxyToo/DubTitlerr/issues/630) |
| large-v3 instead of turbo | Better before repair, no measurable difference after it (−0.13 points, −0.32 to +0.04) | C21 | [#527](https://github.com/SaxxyToo/DubTitlerr/issues/527) |
| Another Whisper engine | Three engines level when fed the same chunks and names, 12 episodes | C21 | [#527](https://github.com/SaxxyToo/DubTitlerr/issues/527) |
| Paid audio models | Fewer punctuation mistakes, more wrong words (8.9% and 10.0% against 7.8%), 26 episodes | C33 | [#397](https://github.com/SaxxyToo/DubTitlerr/issues/397) |
| Training the speech model on dub captions | Names up 15 points on unseen shows, word error up 0.3. It also invented text | After 1.0 | [#466](https://github.com/SaxxyToo/DubTitlerr/issues/466) |
| Full copy of a release's sign and karaoke styling | Removed as more trouble than it was worth. Plain text at the top stayed | C36 | [#614](https://github.com/SaxxyToo/DubTitlerr/issues/614) |
| Neighbouring lines and word confidence in the repair prompt | No gain | C22 | [#498](https://github.com/SaxxyToo/DubTitlerr/issues/498) |
| A second punctuation pass by a model | No gain on WhisperX transcripts | C22 | [PR 656](https://github.com/SaxxyToo/DubTitlerr/pull/656) |

## Traps that cost us days

1. **An answer key can leak.** Two of 26 episodes once had their hidden captions in the prompt, because sound tags hid what the track was. Compare a track's words with the transcript in order, and remove the captions from the file itself. This is C02.
2. **A names prompt can be ignored or can backfire.** One server dropped it silently. Sending a folder name with an ID tag cost a point of word error. Names also appear over music, so very unsure pieces that hold only names should go.
3. **A step can stop helping when the speech model changes.** The second punctuation pass helped whisper.cpp transcripts and did nothing for WhisperX ones. Measure every later step again after a change of model.
4. **A test before repair can mislead.** Repair closed most of the gap between large-v3 and turbo.
5. **Rebuilding text and transcribing again are different tests.** Report them apart, or old work gets counted as new. This is C03.

## Open questions worth testing

Leads from outside this project are in [what outside research says](outside-research.md). The project
this one forked from still ships code of its own; its newest release and the rules worth comparing are
read in [what the upstream project shipped](2026-12-25-upstream-0-5-0.md).

- Another voice detector for missing speech, if it adds no invented lines.
- Voting word by word between two passes, or showing repair the second pass on unsure lines.
- Commas: nothing tried so far moved them much.
- Whether the voice result holds on finished subtitles, and with people talking over each other.
