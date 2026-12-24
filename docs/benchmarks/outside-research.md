# What outside research says

From Claude Code · 24 December 2026 · Checked against `next` at `25f5df1`

Read [what DubTitlerr already tested](predecessor-results.md) first. This page adds what others published, for the tasks that are still open. The longer record, including presentation standards, delivery formats, hosted prices and prior-art licences, is
[the 2026-12-24 reading record](2026-12-24-external-reading.md); the source-checked subset with commands is [primary-source-review.md](primary-source-review.md); names, prompts, text clean-up and playback are in [the second pass](2026-12-24-second-pass.md). **No number here was measured on Captionarr or on anime dubs**, unless a row says so. They are leads for [registered tests](README.md) and change no target, setting or decision.

## Two findings in the current code

### A names prompt reaches one window in ten

[`whisper.py`](../../captionarr/whisper.py) sends the prompt as `initial_prompt` and turns `condition_on_previous_text` off. With those two together, faster-whisper 1.2.1 forgets the prompt after the first window that holds speech. A piece is up to five minutes ([`speech.py`](../../captionarr/speech.py)) and a window is 30 seconds.

The real window loop was run over a silent 300-second piece, with the model replaced by a stub. `Y` means the name was in that window's prompt.

| Sent as | The ten windows |
| --- | --- |
| `initial_prompt`, as now | `Y---------` |
| The same, when the first two windows are skipped as no speech | `YYY-------` |
| `hotwords` | `YYYYYYYYYY` |

- **Nothing is wrong today,** because the default prompt is empty. It matters once C31 supplies names. A test of names would then mostly measure a run without them.
- **The stored request would mislead.** It says a prompt was used, and most of the words never had it.
- **Do not just switch to `hotwords`.** Repeating names in every window of a whisper.cpp server raised names from 54.2% to 62.0% and word error from 7.54% to 9.09% on 24 episodes ([DubTitlerr record](https://github.com/SaxxyToo/DubTitlerr/blob/main/docs/wiki/Choosing-an-ASR-Model.md)). WhisperX, with names before every chunk, did better on both. It also cut at pauses and timed words with a second model, so that result does not show which part helped. Compare the ways.

**A third way is already in the pinned library.** Its `BatchedInferencePipeline` puts the prompt before every chunk it is given. The same kind of stubbed run reached ten chunks of ten, with `initial_prompt` and with `hotwords`. This is close to how WhisperX feeds the model, and needs no PyTorch. Test it as a candidate and do not swap it in, for three reasons:

- **It never tries a stuck chunk again at a higher temperature.** Captionarr would need its own retry.
- **It may leave out speech.** On one four-hour recording, 9.4% of WhisperX's words had no word near them in time, against 2.9% for the sequential way ([report](https://github.com/lukleh/besedy/issues/314)). That counts gaps within 1.5 seconds and compares with another model, so it is not a checked count of missing words. Asking it for timestamps helped there, and hurt three of four other recordings.
- **It pads the word timing.** A chunk of 7.05 seconds was handed on as 8 seconds in the stubbed run. That shows the length, not a late word, but its last word could end too late. A [fix is proposed](https://github.com/SYSTRAN/faster-whisper/pull/1755).

### The database needs a fixed SQLite

[`store.py`](../../captionarr/store.py) uses WAL, and two workers may each open the store. SQLite [describes a rare race](https://sqlite.org/wal.html) that can damage such a file when two connections write or checkpoint at the same instant. It is likely in 3.7.0 to 3.51.2 and fixed in 3.51.3, 3.50.7 and 3.44.6. SQLite calls it unlikely and no emergency.

Python uses whichever SQLite its system provides. Since #114 the hosted check prints it, and it was 3.45.1 there. Whether that build holds a repair is not known. Choosing a fixed one for the image stays with C41. A distribution can also repair an older version without changing its number, so a plain version check may refuse a good one.

Images on Debian 13, such as `python:3.14-slim`, are [reported](https://github.com/pvliesdonk/fastmcp-server-template/issues/829) to hold 3.46.1. Debian's update `3.46.1-7+deb13u2` was [reported](https://github.com/boldblackai/harness/pull/189) to hold no repair for this race. Python installed by uv came with 3.53.1 in both reports.

## Some references may be machine-made

Scores here compare with official dub captions. Some of those may come from a speech model, and then we would be measured against its mistakes.

- **What is known:** in November 2025 a Crunchyroll dub caption file was [reported](https://animecorner.me/crunchyroll-appears-to-use-ai-generated-closed-captioning-in-fall-2025-anime-the-banished-court-magician-aims-to-become-the-strongest/) to name the converter of Ollang, a company that sells AI captioning. Crunchyroll's president [said in 2024](https://noisypixel.net/crunchyroll-experimenting-with-ai-for-subtitles/) that it was testing speech to text for captions.
- **What is not:** a converter's name does not say who wrote the words. Crunchyroll's CEO has since [said](https://animecorner.me/crunchyroll-ceo-says-anime-creators-can-use-whatever-technology-they-want-but-its-a-no-for-ai-subs-and-dubs/) it does not use AI in its subtitling or dubbing.
- **What it touches:** DubTitlerr's scores, the timing and card figures, and the break weights, which were fitted on official captions.
- **Checked in [#118](https://github.com/saxlabdev/Captionarr/issues/118):** across the 13 used shows, **0 of 6,526 tracks** carry a header naming Ollang. 2,276 ASS/SSA tracks named a conversion tool (Aegisub, pysubs2) and 1,984 named none — neither says who wrote the words — and **2,266 tracks are SubRip, PGS or carry no ASS header, so the header test cannot speak for them at all**. The sampled signs were mixed, so every dub show's origin stays **unknown**. Record where each reference came from; for new shows prefer captions from discs or Netflix, a judgement only as nobody has shown those are free of it.

## Leads by task

| Task | Lead | Evidence | Limits |
| --- | --- | --- | --- |
| C21, C35 | Measure how far word times are off before tuning the display. Whisper's own word times came about 150 ms early | [FA-Bench](https://arxiv.org/pdf/2609.32396), read speech | The paper does not name the Whisper program. Ours may differ |
| C21 | A separate aligner is closer than Whisper's own times. Mean error was 37 ms for WhisperX and 148 ms for Whisper | [FA-Bench](https://arxiv.org/pdf/2609.32396), clean read speech | WhisperX was given the right text. Another paper has it [60 ms late](https://arxiv.org/html/2610.17782v2) at word starts |
| C30, C31 | Correct names after transcription, from a list. SpellMapper cut errors on listed words from 38.4% to 24.9%, and all word errors from 15.2% to 14.2% | [cbias](https://arxiv.org/html/2612.12661), Whisper large-v3 on earnings calls | It cannot restore a name nobody transcribed. Its other method with a long prompt seems to make Whisper skip speech |
| C32, C33 | Cohere Transcribe 2 as "another hearing" that offers candidates to [`repair.py`](../../captionarr/repair.py). Apache 2.0, with word times | [Model card](https://huggingface.co/CohereLabs/cohere-transcribe-2.0) | It takes no names. Upstream DubTitlerr found it level with turbo on two shows, so do not replace turbo with it |
| C30 | Allow only exact names from the list, and only where the spelling is at least half alike. With such rules a model cut errors in names by 38.5%, and all word errors stayed level | [RECOVER](https://arxiv.org/html/2603.16411v2), earnings calls | Needs a good list. The same list without the rules fixed about as many names and changed 5.85% of the words, not 0.21% |
| C32 | Check again, with looser settings, the sound that a speech detector rejected. A captioning system for television missed 19.1 words per 1,000, against 28.8 for WhisperX | [CAST](https://arxiv.org/pdf/2611.31055), 100 of its own programmes | Nobody measured this step alone. The system also removes music, which made DubTitlerr worse, so test the step on untreated sound |
| C32 | Do not train Whisper on silence alone. It invented less and also recovered fewer real phrases, 41.1% against 69.8% | [Study](https://arxiv.org/pdf/2609.32560) | Adding spoken examples avoided most of that loss |
| C32 | Measure how many real errors a signal finds before a second listen relies on it. Word confidence [missed many errors or raised many false alarms](https://arxiv.org/pdf/2503.15124) | A study with several models and 36 people | A second model is no sure answer. One [small test](https://arxiv.org/html/2601.18415v1) could not show that disagreement beats Whisper's own scores |
| C33 | Report shouted and emotional lines apart from the rest. Whisper turbo had 29.55% word error on such speech, and 14% more on the shouted part | [BERSt](https://arxiv.org/html/2505.00059v1) | Much of it was recorded from a distance. Whisper was the most robust model tested |
| C34 | Leave faces out, and try voice together with text. That found speaker turns with F1 0.927, against 0.865 for voice alone | [CineSRD](https://arxiv.org/pdf/2603.16966) | Measured on Chinese programmes. Its authors say its face models do not suit animation |
| C34 | Voice detection is still weak in conversation. The best of 13 systems had about 28% diarization error | [Converse test](https://www.useocular.com/blog/evaluating-nvidia-nemotron-3-5-transcribe-on-converse) | Four two-person conversations, and not the same measure as our 95% target |
| C35 | Look at card breaks and display rules before a better aligner. WhisperX placed 1.41% of words more than 300 ms off | [FuseAlign](https://arxiv.org/pdf/2609.33650), noisy speech, not dubs | That alignment is not what holds starts below 80% is a guess. [#113](https://github.com/saxlabdev/Captionarr/issues/113) proposes to measure it |
| C61 | Require word times from a remote provider. OpenAI removes `whisper-1` on 26 February 2027 | [OpenAI](https://developers.openai.com/api/docs/deprecations) | Its replacement is [reported](https://github.com/ThomasPraun/frameshell/pull/734) to give no word times |
| C63 | Keep SRT easy to turn on. Direct ASS display on Jellyfin for Android TV is new and experimental | [Jellyfin 0.20](https://jellyfin.org/posts/androidtv-v0.20.0/) | Other players were not checked |

The word-level aligner of the [second timing paper](https://arxiv.org/html/2610.17782v2) did best there, but its models are CC BY-NC 4.0. Do not bundle them.

## Wiki text in shared glossaries

Fandom's text is mostly [CC BY-SA 3.0](https://www.fandom.com/licensing), and some wikis differ. Reuse needs credit and the same licence. For C65, leave wiki descriptions out, or keep both with them. The glossary repository licence is CC BY-SA 4.0 ([decision 0011](../decisions/0011-community-glossary-files.md) item 6), so wiki-derived text still needs credit and share-alike; [decision 0012](../decisions/0012-glossary-data-sources.md) works out which sources may be used.

## What viewers notice

In a [study of live captions](https://arxiv.org/pdf/2609.11408) with 216 people, word error followed the ratings of machine captions only weakly to moderately (r = −0.39). A delay of about two seconds already lowered them. Live captions differ from ours, but it supports keeping blind playback beside the word scores.

## Considered and dropped

- **Moving subtitles to camera cuts.** Netflix [asks for it](https://backlothelp.netflix.com/hc/en-us/articles/360051554394-Timed-Text-Style-Guide-Subtitle-Timing-Guidelines), but DubTitlerr changed 20 of 23,456 cards that way and scored the same.
- **Listening again to every gap.** Already tried four ways with little gain. The Cohere lead is for doubtful words, and needs its own test.
- **A separate punctuation model for commas.** Whisper's own marks were [slightly better](https://huggingface.co/Horizon-Labs/punctuation-restoration-base) in 11 European languages, on read sentences.
- **A new main speech model.** Better leaderboard scores have not carried over to these shows.

## Not checked

- **Sources.** Papers and web pages were read through a tool that summarizes them. [Primary-source review](primary-source-review.md) reads the load-bearing numbers again at their source, and lists three corrections about our own code. Check a number at its source before it decides anything.
- **DubTitlerr #592 and #673** could not be opened. Read #592 before building the C32 check, in case it is one of the four ways already tried.
- **Fandom's terms** could not be opened, so nothing here settles them. Settle them before C65 ships any wiki-derived descriptions; [decision 0012](../decisions/0012-glossary-data-sources.md) records the project-side rule, which is that descriptions come from contributors' own words and a page URL is a reference only.
- **Sound.** No model was run and no episode was heard.
