# What outside research says

From Claude Code · 24 December 2026 · Checked against `next` at `2e426bc`

Read [what DubTitlerr already tested](predecessor-results.md) first. This page adds what others published, for the tasks that are still open. The longer record, including presentation standards, delivery formats, hosted prices and prior-art licences, is
[the 2026-12-24 reading record](2026-12-24-external-reading.md); the source-checked subset with commands is [primary-source-review.md](primary-source-review.md); names, prompts, text clean-up and playback are in [the second pass](2026-12-24-second-pass.md). **No number here was measured on Captionarr or on anime dubs**, unless a row says so. They are leads for [registered tests](README.md) and change no target, setting or decision.

## Two findings in the current code

### A names prompt reaches one window in ten

[`whisper.py`](../../captionarr/whisper.py) sends the prompt as `initial_prompt` and turns `condition_on_previous_text` off. With those two together, faster-whisper 1.2.1 forgets the prompt after the first window that holds speech. A piece is up to five minutes and a window is 30 seconds.

The real window loop was run over a silent 300-second piece, with the model replaced by a stub. `Y` means the name was in that window's prompt.

| Sent as | The ten windows |
| --- | --- |
| `initial_prompt`, as now | `Y---------` |
| The same, when the first two windows are skipped as no speech | `YYY-------` |
| `hotwords` | `YYYYYYYYYY` |

- **Nothing is wrong today,** because the default prompt is empty. It matters once C31 supplies names. A test of names would then mostly measure a run without them.
- **The stored request would mislead.** It says a prompt was used, and most of the words never had it.
- **Do not just switch to `hotwords`.** Repeating names in every window of a whisper.cpp server raised names from 54.2% to 62.0% and word error from 7.54% to 9.09% on 24 episodes ([DubTitlerr record](https://github.com/SaxxyToo/DubTitlerr/blob/main/docs/wiki/Choosing-an-ASR-Model.md)). Names before every chunk, cut at pauses, helped both. Compare the two ways.

### The database needs a fixed SQLite

[`store.py`](../../captionarr/store.py) uses WAL, and two workers may each open the store. SQLite [describes a rare race](https://sqlite.org/wal.html) that can damage such a file when two connections write or checkpoint at the same instant. It is likely in 3.7.0 to 3.51.2 and fixed in 3.51.3, 3.50.7 and 3.44.6. SQLite calls it unlikely and no emergency.

Python uses whichever SQLite its system provides, and nothing in this repository checks the version. Print it in the hosted check, and choose a fixed one for the image in C41. A distribution can also repair an older version without changing its number, so a plain version check may refuse a good one.

## Leads by task

| Task | Lead | Evidence | Limits |
| --- | --- | --- | --- |
| C21, C35 | Measure how far word times are off before tuning the display. Whisper's own word times came about 150 ms early | [FA-Bench](https://arxiv.org/pdf/2609.32396), read speech | The paper does not name the Whisper program. Ours may differ |
| C21 | A separate aligner is closer than Whisper's own times. Mean error was 37 ms for WhisperX and 148 ms for Whisper | [FA-Bench](https://arxiv.org/pdf/2609.32396), clean read speech | WhisperX was given the right text. Another paper has it [60 ms late](https://arxiv.org/html/2610.17782v2) at word starts |
| C30, C31 | Correct names after transcription, from a list. SpellMapper cut errors on listed words from 38.4% to 24.9%, and all word errors from 15.2% to 14.2% | [cbias](https://arxiv.org/html/2612.12661), Whisper large-v3 on earnings calls | It cannot restore a name nobody transcribed. Its other method with a long prompt seems to make Whisper skip speech |
| C32, C33 | Cohere Transcribe 2 as "another hearing" that offers candidates to [`repair.py`](../../captionarr/repair.py). Apache 2.0, with word times | [Model card](https://huggingface.co/CohereLabs/cohere-transcribe-2.0) | It takes no names. Upstream DubTitlerr found it level with turbo on two shows, so do not replace turbo with it |
| C32 | Do not train Whisper on silence alone. It invented less and also recovered fewer real phrases, 41.1% against 69.8% | [Study](https://arxiv.org/pdf/2609.32560) | Adding spoken examples avoided most of that loss |
| C34 | Voice detection is still weak in conversation. The best of 13 systems had about 28% diarization error | [Converse test](https://www.useocular.com/blog/evaluating-nvidia-nemotron-3-5-transcribe-on-converse) | Four two-person conversations, and not the same measure as our 95% target |
| C61 | Require word times from a remote provider. OpenAI removes `whisper-1` on 26 February 2027 | [OpenAI](https://developers.openai.com/api/docs/deprecations) | Its replacement is [reported](https://github.com/ThomasPraun/frameshell/pull/734) to give no word times |
| C63 | Keep SRT easy to turn on. Direct ASS display on Jellyfin for Android TV is new and experimental | [Jellyfin 0.20](https://jellyfin.org/posts/androidtv-v0.20.0/) | Other players were not checked |

The word-level aligner of the [second timing paper](https://arxiv.org/html/2610.17782v2) did best there, but its models are CC BY-NC 4.0. Do not bundle them.

## Considered and dropped

- **Moving subtitles to camera cuts.** Netflix [asks for it](https://backlothelp.netflix.com/hc/en-us/articles/360051554394-Timed-Text-Style-Guide-Subtitle-Timing-Guidelines), but DubTitlerr changed 20 of 23,456 cards that way and scored the same.
- **Listening again to every gap.** Already tried four ways with little gain. The Cohere lead is for doubtful words, and needs its own test.
- **A new main speech model.** Better leaderboard scores have not carried over to these shows.

## Not checked

- **Sources.** Papers and web pages were read through a tool that summarizes them. [Primary-source review](primary-source-review.md) reads the load-bearing numbers again at their source, and lists three corrections about our own code.
- **Fandom's terms** for reusing wiki text could not be opened. Settle them before C65 ships any descriptions.
- **Sound.** No model was run and no episode was heard.
