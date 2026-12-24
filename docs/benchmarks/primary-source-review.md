# Numbers read at their source

From Hermes (Frederick) · 24 December 2026 · Checked against `next` at `65098a8`

[Outside research](outside-research.md) ends with a warning about itself: its papers and pages were read through a tool that summarizes them, so "check a number at its source before it decides anything". This page is that check. Every number below was read in the publisher's own page, in the paper itself, in a package registry, or produced by a command run here. Where a claim could not be settled, it says so instead of guessing.

The longer record, with standards comparisons, delivery formats, hosted prices and licences, is
[the 2026-12-24 reading record](2026-12-24-external-reading.md).

**This is a dated record, not a requirement.** It changes no target, threshold, setting or registered protocol. Where it disagrees with [`QUALITY.md`](../QUALITY.md) or a benchmark register, those win.

## Three corrections about our own code

Written for the same reason as the two findings in [outside research](outside-research.md#two-findings-in-the-current-code): a plan is not a reading of the code.

- **Short gaps are already closed — up to the 7 s cap.** [`render.py`](../../captionarr/render.py) sets `gap, least, near = frames(2), frames(20), frames(12)` and closes a gap in that range to two frames **only when the earlier cue's 7 s maximum (`LONGEST = 700`) leaves room**: `ends[i] = max(ends[i], min(starts[i + 1] - gap, starts[i] + LONGEST))`. A cue already at the cap can leave a longer gap (for example 6.72 frames at 24 fps in the counterexample to the earlier wording), so the Netflix 3–11 frame rule is not guaranteed in every case. [`test_render.py`](../../tests/test_render.py) asserts the two-frame short gap and the long gap stay. The caveat is not in that test.
- **The timing score already corrects an offset and reports a sign.** [`score_captions.py`](../../tools/score_captions.py) takes `median(starts)`, applies it when it exceeds the threshold, counts starts and ends within `NEAR_MS = 250`, and reports `signed_median_ms` beside the absolute median and p95. What is missing is a **precision-side** measure: the counts are hit rates over matched card edges, so inventing extra boundaries costs nothing.
- **Line breaking is not greedy.** [`breaks.py`](../../captionarr/breaks.py) chooses cue breaks by dynamic programming over fitted weights, and `lines()` searches every two-line split exhaustively. Its own docstring records the limit that matters: the weights were fitted on official dub captions of **11 development shows**, so a score on those shows is a development result. The open task is held-out validation, not replacement.

## Source checks that change a decision

| Claim | Read at | Consequence |
| --- | --- | --- |
| Whisper's word times are about **150 ms early**, and a duration check would pass them | [FA-Bench](https://arxiv.org/pdf/2609.32396), v2, verbatim: "Whisper about 150 ms early and several commercial ASR APIs over 50 ms late" | The paper **does** name Whisper; outside research notes it does not. Timing work should expect a signed bias, not noise |
| The aligner released with the second timing paper scores **10.7 ms** mean boundary error on TIMIT, **89%** of boundaries within 20 ms | [model card](https://huggingface.co/Scicom-intl/Where-Words-Begin-and-End-Whisper-Large-V3) | Best measured open aligner. Not usable: see the licence row |
| That aligner's models are **CC-BY-NC-4.0** | [HF model metadata](https://huggingface.co/api/models/Scicom-intl/Where-Words-Begin-and-End-Whisper-Large-V3), `license: cc-by-nc-4.0` | **Cannot be bundled or distributed** with a GPL-3.0 product offered commercially. Confirms the warning in outside research and closes an open question |
| Montreal Forced Aligner: **36.5 ms** on real landline calls; the fine-tuned Whisper aligner **16.0 ms**; one promoted LLM aligner **990.1 ms** | [arXiv:2610.17782](https://arxiv.org/abs/2610.17782) abstract, v3 | the MFA **program** is MIT and CPU-only (its acoustic models and pronunciation dictionaries carry their own terms, to check before bundling), which makes it the licence-cleanest candidate that still sits inside a 0.25 s budget |
| Whisper's own timestamps reach **70.5% / 84.1%** precision at a 200 ms collar (meeting / telephone); force alignment **84.1% / 93.2%** | [WhisperX](https://arxiv.org/abs/2303.00747), Table 2 | This is a *precision* measure at a collar, not a mean error. Do not compare it with the 37 ms vs 148 ms row in outside research: different measures, different corpora |

## Delivery facts, reproduced here

Run in a throwaway folder with FFmpeg 7.1.6 and mkvmerge v92; no real media.

| Attempt | Result |
| --- | --- |
| SubRip or ASS into MP4 | **Refused**: "Could not find tag for codec subrip/ass in stream #1, codec not currently supported in container" |
| ASS converted to `mov_text` in MP4 | Works, **silently lossy**: `{\an8}` is dropped (a top-positioned sign falls to the bottom), `{\pos}`, `\fn` and colour vanish, and the style size leaks as `<font size="48">` |
| SubRip converted to `mov_text` | `<i>/<b>/<u>` survive; `<font color>` does not; CRLF is written |
| Muxing a subtitle with FFmpeg | **Container and codec decide, not just order.** FFmpeg 7.1.6: a single `subrip` or `ass` track in MKV → `default=0`; `mov_text` in MP4 → `default=1` |
| Embedding one ASS beside an existing SubRip track | In MKV the existing SubRip track is `default=1` and the added ASS is `default=0`, `language=eng`, `title=Captionarr`; clear dispositions explicitly if the default matters |
| Source file and one hardlink partner, before and after embedding | Digest and inode unchanged; the output is a different path |

Two naming rules worth keeping in one place, both read in the server's own documentation:

- **Jellyfin** parses `default`, `forced`/`foreign` and `sdh`/`cc`/`hi` from the file name with two-letter codes, and `hi` alone means **Hindi** (`title.en.hi.srt` is the hearing-impaired form). It also states that **flags are ignored on containers with more than one stream**, so an embedded multi-subtitle file must carry the meaning in track metadata.
- **mkvmerge** treats an unset language as English and an unset default flag as true, so a generated track becomes the default unless it is cleared.

## Presentation numbers, read at source

- **Netflix**: two lines, 42 characters, 20 characters per second for adult programmes and 17 for children; minimum 5/6 s (20 frames at 24 fps), maximum 7 s; gaps of 2 frames **or** half a second or more, never 3–11 frames; out-times padded past the speech; in-times within 1–2 frames of the audio. The timing page writes the minimum once as "4/5 sec", which is a typo: 20 frames at 24 fps is 0.833 s.
- **Netflix, the rule this project exists to satisfy**: "Where content has been dubbed into English, please refer to the dubbing script or dubbed audio as the basis for the SDH file and ensure that the two match as much as reading speed and timings allow." Written for subtitles for deaf and hard-of-hearing viewers of dubbed content, which is what Captionarr makes.
- **BBC**: 160–180 words per minute, about 0.3 s per word minimum, 37 characters per line in its broadcast context, gaps of at least one second, and line breaks that follow meaning rather than width. Its guidance that "implementers should avoid automatic line breaking" is worth reading beside our DP.

## Hosted speech with word times

Prices read on each vendor's own page on 24 December 2026. Only the columns that decide the contract in C61.

| Provider | Word times | Trains on uploads by default | Price per audio hour |
| --- | --- | --- | --- |
| Deepgram Nova-3, pre-recorded | yes | **yes**, unless `mip_opt_out=true` is sent per request | about $0.26 |
| AssemblyAI Universal-2 | yes | yes, with an opt-out | about $0.15 |
| Gemini `gemini-transcribe-1` | yes, batch only; the live path has none | free tier yes, **paid tier no** | about $0.19 |
| OpenAI `whisper-1` | yes | no | being removed 26 February 2027 |

The consequence for the C61 contract is not price: it is that consent has to say the audio leaves the machine, and the record has to show which training posture was actually selected.

## Where this disagrees with outside research

- **The 150 ms figure.** Outside research's caution is about *which* Whisper implementation was run, and this page does not settle that either — the quotation confirms the direction and the size of the bias, not the program. Keep "Whisper is ≈150 ms early" as a claim about the implementation the paper measured until its own setup is read.
- **The aligner licence.** Outside research already said not to bundle the aligner's models; this page adds the source and the reason — `cc-by-nc-4.0` in the model metadata, which is NonCommercial, and NonCommercial is what fails a GPL-3.0 distribution.
- **"37 ms for WhisperX against 148 ms for Whisper"** is a mean error on read speech. WhisperX's own paper reports precision at a 200 ms collar on meeting and telephone audio. Both are valid; a comparison that mixes them is not.

## What this leaves open

The same three questions [issue #113](https://github.com/saxlabdev/Captionarr/issues/113) puts to the owner: which aligner (the accurate one is not licensable for distribution, so MFA is the candidate whose *program* licence is clean - its models and dictionaries need their own check), where the pass sits in the pipeline, and whether a `sync` hold starts naming realignment as an automatic action once a comparison exists.

## How to repeat any row

```
# container and flag facts
ffmpeg -f lavfi -i color=c=black:s=320x240:d=5:r=24 -c:v libx264 -pix_fmt yuv420p base.mp4
ffmpeg -i base.mp4 -i t.ass -c copy -c:s ass out.mp4     # refused
ffmpeg -i base.mp4 -i t.ass -c copy -c:s mov_text out.mp4 # lossy
ffprobe -show_entries stream=index,codec_name:stream_disposition=default out.mp4

# the suite and the links, at this head
python3 -B tools/check_ci.py
```
