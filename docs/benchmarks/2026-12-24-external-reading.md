# What the outside reading said, in full

From Hermes (Frederick) · 24 December 2026 · Code re-read at `aefe36e` (the C25 branch head); `next` at `65098a8`

A dated reading record, not a specification. It changes no target, threshold, setting or registered
protocol, and where it disagrees with [`QUALITY.md`](../QUALITY.md) or a benchmark register, those win.
The source-checked subset, with the commands to repeat it, is
[primary-source-review.md](primary-source-review.md); a later pass on names, prompts, presentation
clean-up and delivery is [2026-12-24-second-pass.md](2026-12-24-second-pass.md); the short lead table is
[outside-research.md](outside-research.md).

Organised by what it changes for Captionarr, not by topic.

---

## 0. How to read the confidence labels

| Label | Means |
|---|---|
| **measured** | a number taken from a paper or a command I ran here |
| **documented** | stated in the publisher's own docs (Netflix, BBC, Jellyfin, FFmpeg, mkvtoolnix) |
| **vendor** | the vendor's own benchmark or marketing — direction probably right, magnitude suspect |
| **community** | issue threads, blogs, forum reports — useful but not authority |
| **unknown** | nobody publishes it; say so rather than guess |

Anything load-bearing was re-checked by me. Two claims that arrived second-hand and would have
changed decisions were traced to the primary source and confirmed: the FA-Bench 150 ms figure and
the *Where Words Begin and End* aligner numbers. **Three claims in the first draft of this page
were wrong about Captionarr's own code** and are corrected in place (§1, items 2 and 3, and §3.2) — I had read
the roadmap instead of `captionarr/`. Read §10 before quoting anything as a gap.

---

## 1. The findings that change a decision

**1. Word timing is the weak layer, and no recogniser choice fixes it.**
Whisper derives word times from decoder cross-attention + DTW. Measured against human word
boundaries at a 200 ms collar, that reaches **70.5% precision on meeting audio and 84.1% on
telephone** (WhisperX, Interspeech 2023, Table 2). forced alignment lifts the same audio to
**84.1% / 93.2%**. A 2026 study puts Whisper's timestamps about **150 ms early** on average, and
notes that a naive duration check would accept them (FA-Bench, arXiv:2609.32396 — verified).
Dedicated aligners reach **11.6–16.0 ms** boundary error (arXiv:2610.17782 — verified).
→ Captionarr's architecture is right; it is missing a realignment stage, and that stage is worth
more to the "start within 0.25 s" target than any recogniser swap.

**2. The timing numbers are better instrumented than I first wrote — the gap is alignment, not measurement.**
Correction: `tools/score_captions.py` **already** computes a per-episode offset (`median(starts)`, applied
when |offset| > `OFFSET_MS`), a **signed** median beside the absolute median and p95
(`signed_median_ms`, lines 515–521, at line 520), and starts/ends within `NEAR_MS = 250` (line 37). The registered
page `docs/benchmarks/caption-agreement-v1.md` documents all of it, including drift. So "add bias and
calibration" was describing something that exists.
What is genuinely missing: a **per-cue boundary F1**. The current measure is a hit *rate* over matched
card starts and ends — recall only. A candidate can hit every reference boundary and still invent
extra ones, and nothing scores that. That, and the reference-noise ceiling, are the real items.

**3. The gap rule is already implemented — the real delta with Netflix is out-time padding.**
Correction to an earlier draft of this page: `captionarr/render.py::_times` **already chains gaps**. It
closes any gap between 2 and 12 frames to exactly 2 (`near = layout.frames(12)`), and
`tests/test_render.py::test_a_short_gap_is_closed_and_a_long_one_stays` asserts it. That close is
bounded by the earlier cue's 7 s cap (`LONGEST = 700`), so a cue already at the cap can leave a longer
gap — 6.72 frames at 24 fps in the counterexample that corrected this paragraph — and Netflix's
"2 frames or ≥ half a second, never 3–11 frames" is **met in the ordinary case, not guaranteed in every
one**.
What genuinely differs: out-times are padded **`LINGER = 0.30 s`** past the last word, where Netflix
asks for **≥0.5 s** when nothing follows; and there is **no shot-change snapping** at all — that is
C35 ("optimize display rhythm and test scene boundaries"), already on the roadmap, not a defect.
Read the code before repeating a claim from this file.

**4. "Embed subtitles" has a container-shaped wall, and it is testable in one command.**
On this host with FFmpeg 7.1.6: SubRip and ASS into MP4 are **refused** by the muxer
("codec not currently supported in container"); ASS→`mov_text` succeeds but **silently drops
`{\an8}`** so a top-positioned sign becomes a bottom subtitle, and leaks `size="48"` into the text;
and FFmpeg's default flag **depends on container and codec**: a single SubRip or ASS track in MKV comes
out `default=0`, `mov_text` in MP4 comes out `default=1`, and adding an ASS beside an existing SubRip track
in MKV left the SubRip at `default=1` and the added ASS at `0` (FFmpeg 7.1.6), so a generated track
appended to a file that already has one can take or lose the default flag depending on order and container.
→ C25/#101 should either refuse MP4-with-ASS explicitly or ship a written loss report, and must
clear dispositions explicitly rather than inherit them.

**5. There is a published, licence-clean metric that already scores what caption agreement v1
scores by hand — and the reference-based word comparison has a human floor that the by-ear target does
not.**
**SubER** (IWSLT 2022; `pip install subtitle-edit-rate`; Apache-2.0 — licence read directly) is an
edit distance with shifts over words *and* cue breaks, constrained by cue timings: one number
covering text, segmentation and timing, correlating better with professional post-editing effort
than WER (Spearman −0.692 vs −0.676) or BLEU. It is the ranking metric of the IWSLT subtitling
track and is used in industry caption pipelines.
Separately, for the **automatic** comparison: professional transcribers disagree with a careful verbatim
reference at **4.1–5.9% WER** (9.6–11.3% for quick or telephone transcription), and two independent
professional references of the same audio can differ by ~20%. That is a floor on reference-based scoring,
not on the by-ear target: [`QUALITY.md`](../QUALITY.md#metric-definitions) judges the ≤3% word target **by
ear against the audio**, and says the two methods must never be compared with each other. The consequence
is therefore for the automatic panel — a reference-based word number carries a floor no amount of
recogniser improvement removes, and a residual gap there should be attributed with adjudicated or
multi-reference scoring (measured; Stolcke & Droppo 2017, and the multi-reference literature).

---

## 2. Speech recognition: what to run, and what to stop expecting

### 2.1 The shortlist (word timestamps are the column that matters)

| Model / stack | Native word times | Measured timing | Licence | Fit here |
|---|---|---|---|---|
| **faster-whisper 1.2.1** (current, Oct 2025; CT2 4.9.4 Dec 2026) | yes (`word_timestamps=True`), same DTW family as Whisper | **70.5–84.1% @200 ms** | MIT | keep as the text engine; owns the timing problem itself |
| **WhisperX 3.8.6** (May 2026) | no — adds wav2vec2 CTC alignment | **84.1–93.2% @200 ms** | BSD-2 | the reference design for a second stage; heavy dep tree |
| **MFA 3.4.5** (Nov 2026) | yes, by construction | **36.5 ms** boundary error on landline calls; best classic aligner | MIT (program); its acoustic models and dictionaries carry their own terms | the closest thing to a licence-clean aligner at program level; needs a pronunciation dictionary; subprocess, not a library |
| **LoRA-tuned Whisper aligner** (arXiv:2610.17782, released weights) | yes | **11.6 ms TIMIT, 16.0 ms landline, 14.6 ms on 5-min single pass** | **CC-BY-NC-4.0** (model metadata) — cannot be bundled | best accuracy, unusable for a distributed product; CPU cost still unmeasured |
| **Parakeet-TDT-0.6B-v3** (NeMo) | yes — TDT predicts token durations | no published boundary benchmark | CC-BY-4.0 | the one model that could collapse recognise+align; NeMo on 8 CPU cores unproven |
| **Moonshine** (tiny/base) | yes, cross-attention derived | no published boundary benchmark | MIT-ish, check | CPU-friendly spike; same mechanism as Whisper, so verify bias first |
| **Qwen3-ForcedAligner-0.6B** | yes, 80 ms grid | **990.1 ms** — measured, unusable | Apache-2.0 | reject |
| **ctc-forced-aligner / MMS-300M** | yes | start-late bias (blank token), spurious pauses reported | **CC-BY-NC-4.0** | reject on licence alone |
| **stable-ts** | yes | — | MIT, **archived 2026-05-30** | port the regrouping logic; do not depend on it |
| **Aeneas** | yes | — | **AGPL-3.0**, unmaintained since 2020 | do not touch (GPL-3 §13 network obligations) |

Two corrections to assumptions worth recording: **turbo's thin decoder (32→4 layers) is a
plausible cause of worse word timing** — if turbo and large-v3 tie on WER for you, A/B them on
boundary error before choosing turbo for speed. And several hosted APIs are **systematically late**
rather than noisy (FA-Bench), which matters if any provider ever becomes an arm.

### 2.2 Hallucination is a config problem before it is a model problem

- `vad_filter=True` so silence never reaches the recogniser; faster-whisper's default only strips
  silence longer than 2 s, which is too permissive for OP/ED and eyecatches.
- `condition_on_previous_text=False` — the documented fix for ghost-text seeding and repetition.
- Post-filter at the cue layer: a chunk with no VAD speech must not be allowed to produce a cue.
- Expect residual hallucination **on music** even with 2026 mitigations (one measured system still
  emitted words over 47.8% of voice-free audio). Treat music segments as "no caption unless a
  detector says lyrics".

### 2.3 Chunking

Captionarr's 4–5 minute checkpointed chunks are right for resumability, but the recogniser must
still see **≤30 s windows internally** with conditioning off, and chunk cuts should land on VAD
quiet points (~30 ms resolution from Silero VAD 6.3, MIT) rather than a fixed half-second grid.
Surround audio beyond 30 s degrades Whisper regardless of engine.

---

## 3. Presentation: where Captionarr's numbers sit against the published standards

### 3.1 The numbers, side by side

| Rule | Netflix (English) | BBC (current, v1.2.5 Mar 2026) | Captionarr today |
|---|---|---|---|
| Max lines | 2 | 2 recommended for 16:9; 3 max exceptional | 2 ✔ |
| Chars per line | 42 | **37** (Teletext/broadcast) | 42 ✔ (streaming-grade) |
| Reading speed | 20 cps adult, 17 cps children | 160–180 wpm ≈ 13–15 cps | 17 cps |
| Min duration | 5/6 s (20 f @24) — reserve for 1–2 word cues | ~0.3 s/word (1.2 s for 4 words) | 20 frames ✔ |
| Max duration | 7 s | none stated | 7 s ✔ |
| Gaps | 2 frames, **and no 3–11 frame gaps**; or ≥0.5 s | **≥1 s, preferably 1.5 s** | 2 frames, short gaps closed ✔ |
| Out-time | ≥0.5 s past speech, or snap to shot change | roughly end of speech | 0.3 s pad (`LINGER`) |
| Shot changes | snap in/out within 0.5 s; never cross a scene change | start on first frame of shot, avoid straddling | not modelled |
| Anticipation | in-time within 1–2 frames of audio; never spoil | ≤1.5 s, never pre-empt an effect | "never early" (stricter) |

The single biggest public disagreement is **gaps**: 2 frames (streaming) vs ≥1 s (BBC). Captionarr
targets a streaming audience, so Netflix is the right reference — and on that, the short-gap close is
implemented and bounded by the 7 s cap, so the 3–11 frame rule is met in the ordinary case and not in
every one (see the correction in §1). The two real deltas in this table are the 0.3 s out-time pad and
the absence of shot-change snapping, which is C35 and therefore planned rather than missing.

### 3.2 Line breaking is semantic — and Captionarr is already ahead of every tool I surveyed

Both Netflix and BBC constrain *where* a break may fall: after punctuation, before conjunctions and
prepositions, never between article/noun, adjective/noun, first/last name, pronoun/verb; prefer a
bottom-heavy pyramid; avoid one or two words alone on the top line. BBC explicitly says
**"implementers should avoid automatic line breaking"** because a width-only wrapper cannot see
meaning.

**Correction to an earlier draft:** I wrote that Captionarr used a greedy wrapper and that optimal
wrapping would be a differentiator. That was wrong — I had read the roadmap, not the code.
`captionarr/breaks.py::choose` is a **dynamic programme** over break positions with weights fitted on
128,008 break places from official dub captions of 11 development shows, and `breaks.lines` is an
**exhaustive** search over the two-line split space scored by `_line_score`. Subtitle Edit, subgen and
karaoke-subs are greedy; Captionarr is not, and this is the strongest piece of prior art in the
repository. Two consequences: the "differentiator" framing should be dropped, and the risk is the
opposite of what I said — these weights are a *fitted development result* on 11 shows, so they need
held-out validation rather than replacement.

### 3.3 Styling conventions worth encoding once

- **Italics** (Netflix I.9): narration, inner monologue, sung lyrics, unfamiliar foreign words,
  titles of works, and voices through electronic media. **Not** for merely off-screen or behind a
  door — that distinction is the one most automated systems get wrong, and anime uses it constantly.
- **Dual speakers** (I.6): hyphen + no space, one speaker per line, each line a complete sentence.
- **Songs** (I.15): verbatim, italic, wrapped in `♪`, title in quotes in brackets when space allows.
  ⚠ Rights note: **lyric transcription/translation is a separate publisher licence** and streaming
  blanket royalties do not cover it — which is why official tracks often omit OP/ED lyrics
  entirely. Any pipeline that "helpfully" transcribes sung lyrics is reproducing licensed text.
- **Signs / forced narrative** (II.10): only plot-pertinent, timeless enough to mimic the on-screen
  text, never merged with dialogue in the same cue.

---

## 4. Speakers, overlap and non-speech (C34/C36/C37)

| Option | Licence | Published DER (no collar, overlap included) | Notes |
|---|---|---|---|
| pyannote `community-1` (4.2.0) | code MIT, **weights CC-BY-4.0, gated on HF** (confirmed: unauthenticated fetch refused) | 11.2 VoxConverse, 17.0 AMI-IHM, 19.9 AMI-SDM, 26.7 CALLHOME | ships an **exclusive** single-speaker mode built for reconciling against transcription |
| Nemotron-3-Diarization | OpenMDW-1.1 | 9.10 CALLHOME-P2, 12.73 DIHARD III; **27.6 on 5–9 speaker subsets** | up to 8 speakers; 100M params |
| Sortformer 4spk v1 | NeMo terms | 16.28 DIHARD3, 6.49–14.14 CALLHOME (2/3/4 spk) | 4-speaker cap |
| sherpa-onnx | Apache-2.0 | **no published DER** | the only gate-free, torch-free offline stack |

Three things to take from this:

1. **DER hides the error you care about.** A 0.2–0.3 s boundary error is invisible in time-weighted
   DER but can flip the speaker label of an entire 1–4 s cue — which *is* a false dash. Measure
   **word-level diarization error (WDER)** or per-cue speaker-change decisions, not DER.
2. **Feed the cast size.** pyannote accepts speaker-count bounds; Nemotron reports speaker-count
   accuracy. Captionarr knows a show has 2–6 recurring voices — that is free accuracy.
3. **Character ≠ speaker in dubs.** KyaraBench (2026, built on the anime dub corpus Anim-400K)
   measures that one actor voices multiple characters and one character survives a change of actor.
   A voice cluster is a *voice* identity layer; naming it needs script/visual evidence or an
   enrolled per-cast voiceprint list.

**Non-speech:** inaSpeechSegmenter splits speech/music/noise but **tags singing as music by
design** and cannot hear music under speech; pair it with a singing class (YAMNet/PANNs) to tell
"lyrics" from "instrumental". **Vocal separation does not help ASR**: three measured studies find
Demucs-style pre-separation gives no gain or degrades WER except where interference dominates —
which independently confirms your predecessor's finding. Keep it as an opt-in per-segment tool for
song cues, never a global pre-stage.

---

## 5. Formats and delivery (C25, #101)

### 5.1 Container truth table (reproduced here, FFmpeg 7.1.6 / mkvmerge v92)

| Path | Result |
|---|---|
| ASS → MKV (`-c:s copy`) | ✔ works, header + styles preserved in CodecPrivate (`S_TEXT/ASS`) |
| SRT/WebVTT → MP4 | ✘ refused, "codec not currently supported in container" |
| ASS → MP4 | ✘ refused |
| SRT → `mov_text` → MP4 | ✔ works; `<i>/<b>/<u>` survive, `<font color>` dropped, CRLF written |
| ASS → `mov_text` → MP4 | ✔ but **lossy**: `{\an8}` position lost, `{\pos}`, `\fn`, `\c` dropped, style size leaks as `size="48"` |
| muxing subtitles | default flag depends on container/codec: single `subrip`/`ass` in MKV → `0`; `mov_text` in MP4 → `1`; adding ASS beside SubRip in MKV left SubRip `1`, added ASS `0` (FFmpeg 7.1.6) |
| TTML → MP4 | ✔ (`stpp`, ISO/IEC 14496-30) — the only lossless-ish rich text path into MP4 |

### 5.2 Player reality

- **libass** (mpv, FFmpeg) is the reference renderer; **VLC** uses its own parser and can override
  fonts/sizes; **Jellyfin Android TV / ExoPlayer** has an incomplete ASS implementation — Android
  TV historically **forces a transcode** rather than render ASS, and the app's "ASS compatibility"
  mode **strips fonts, positioning and animation**. Plex may **burn in** complex ASS, forcing a
  full video transcode. Apple has no ASS renderer at all (HLS = WebVTT or IMSC1; MP4 = mov_text).
- Consequence: **ASS is for mpv/Plex-desktop-class clients.** For anything else the honest options
  are SRT (plain, no styling) or burned-in video. Do not promise styling that ExoPlayer will drop.

### 5.3 Naming and flags

- Jellyfin parses `default`, `forced`/`foreign`, `sdh`/`cc`/`hi` from the filename with **two-letter
  ISO 639-1** codes (`Film.en.sdh.srt`); `hi` alone means **Hindi**, `title.en.hi.srt` means
  hearing-impaired; and **"flags are ignored on containers with more than one stream"** — so an
  embedded multi-subtitle MKV must carry meaning in track metadata instead. (verified, Jellyfin docs)
- mkvmerge: `--language` (639-2/B canonical, `--language 0:ger` also writes `LanguageIETF=de`),
  `--default-track-flag`, `--forced-display-flag`, `--hearing-impaired-flag`, `--original-flag`,
  `--track-name`, `--sub-charset`.
- **mkvmerge treats unset language as English and unset default as true** — a generated track
  becomes the default unless you clear it. FFmpeg is not one rule either: its default flag depends on
  container and codec (§5.1), so "just add a track" can change what viewers see first in one container
  and not in another. Clear the disposition explicitly instead of relying on either default.
- An `.mks` sidecar carrying ASS **and attached fonts** is supported by Jellyfin and avoids touching
  the video — worth considering for the "separate embedded video" export.

### 5.4 Fonts

libass resolves named fonts through the platform (fontconfig/CoreText/DirectWrite), so the same
family string renders differently across machines; the libass guide says fonts used **must** exist
and be attached, and prefers attaching to the MKV over embedding in the subtitle file. OFL fonts may
be embedded/attached with notices kept; **commercial desktop fonts generally may not be
redistributed** inside an MKV. Practical rule: ship an OFL face (or reference a generic
`sans-serif`), never attach a licensed font.

---

## 6. Evaluation: a better shape for caption agreement (#107, QUALITY.md)

**Register SubER as the external anchor** (Apache-2.0, SRT in, SubER out, also prints WER/BLEU/TER).
Then keep the panels separate, as IWSLT does:

1. **Reference-based panel** — SubER (primary), WER with a *frozen* normalisation spec reported both
   cased/punctuated and lowercased/stripped (normalisation alone is worth ~2.7 absolute WER points
   on real entertainment TV), name/keyword error rate on whole phrases, punctuation F1 per class,
   cue onset/offset **tolerance F1 at ±250 ms plus signed bias and MAE**, card-break boundary F1.
2. **Reference-free panel** — CPS/line-length/duration compliance and an editor-effort proxy
   (dSpot-style: distance between generated and accepted cues). Never blend this into one score.
3. **Uncertainty** — paired bootstrap over **episodes**, not cues (cues within an episode are
   dependent); 1,000–10,000 resamples, report the 95% CI on the *difference*. Speaker/episode
   clustering is the documented correction for over-optimistic intervals.

For the **name lens (#107)**, SubER and WER both under-credit name fixes, so the per-occurrence
counting you specified is the right instrument; the literature equivalent is whole-phrase keyword
error rate with frozen annotations, plus the rule that a claim needs a positive pooled net and no
show where broken > fixed. Keep "exact names ≥98%" — it coincides with the NER standard's
"acceptable" band (98.0–98.5%) used by regulators, and trained-evaluator disagreement on that scale
is tiny (0.09%), so it is the one near-exact target that is realistic.

**On the ceiling:** nobody publishes agreement between two professional caption versions of the
same dubbed programme — that number is unknown. Closest anchors: two professional post-editions of
the same content were only 12% identical (hTER 25.8%); human-vs-reference WER floors are 4–11%;
reference *convention* alone can move WER between 9.81% and 17.38%. The only reliable way to
attribute the residual gap is to **double-caption 5–10% of the hidden set** and report raw,
adjudicated, and human-human agreement side by side.

---

## 7. Prior art, with the licences that decide reuse

| Project | Licence (verified) | What to take |
|---|---|---|
| **Subtitle Edit 5** (`main`) | **MIT** — `LICENSE` reads "Copyright (c) 2026 Nikolaj Olsson" (read directly). The 4.x/`se4-legacy` line is GPL-3.0 | 15 Netflix QC checkers incl. language-dependent CPS and the children/SDH variants; `TextLengthCalculator` family (CJK, no-space, diacritics); `SplitLongLinesHelper` dialogue-aware splitting; `ForcedAlignment/` retiming pipeline (SpeechStartRefiner, SubtitleRetimer); the "97 fixers + review-first" FixCommonErrors pattern |
| **ffsubsync** | MIT | FFT cross-correlation over speech-activity signals + framerate-ratio inference; the standard offset finder (Bazarr uses it) |
| **subaligner** | MIT | single vs dual-stage alignment as a fallback strategy (avoid its `[stretch]` extra — that pulls AGPL aeneas) |
| **WhisperX** | BSD-2 | the recognise → VAD → align pipeline; Numba-JIT phoneme DP |
| **stable-ts** | MIT but **archived 2026-05-30** | the `regroup` algorithm (words → cues using punctuation and pauses) is the closest published prior art for cue segmentation — port it, don't depend on it |
| **TeroSubtitler** (Subtitle Workshop successor) | MPL-2.0 | classic editor behaviours if needed |
| **Aegisub** | BSD-3 | normative ASS semantics; cite, don't port |
| **Aeneas** | **AGPL-3.0**, stale since 2020 | avoid entirely |

**Withdrawn claim:** I originally wrote that optimal line breaking and reading-speed-aware cue
segmentation were Captionarr's differentiator to build. That was wrong. `captionarr/breaks.py` already
does both — a DP over break positions with weights fitted on 128,008 official caption breaks, and an
exhaustive two-line split search. The differentiator is real but it already exists and is unvalidated
on held-out shows; the work is proving it, not building it.

---

## 8. Integrations and providers (M6, #108)

### 8.1 Arr webhooks — the payload you actually get

- Sonarr: `eventType` values are `Grab, Download, Rename, SeriesAdd/Delete, EpisodeFileDelete,
  Health, ApplicationUpdate, HealthRestored, ManualInteractionRequired`. **Batch imports reuse
  `eventType: "Download"`** and are distinguished by `episodeFiles[]`, `fileCount`,
  `sourcePath`/`destinationPath` instead of a single `episodeFile`. Per-file payload carries
  `series`, `episodes`, `episodeFile{path, relativePath, quality, releaseGroup, languages}`,
  `isUpgrade`, `downloadId`.
- Radarr: same shape, **no batch import payload** — repeated `Download` events.
- Auth is one static API key (`X-Api-Key` header or `apikey` query); **no published rate limit**, so
  webhook-first is the correct design and any polling interval is self-imposed.

### 8.2 Media servers

- Jellyfin: `GET /Sessions` gives `NowPlayingItem`, `PlayState.PlayMethod`, `TranscodingInfo`
  (that is your "is someone watching / is it transcoding" signal); `POST /Library/Refresh` or
  `POST /Items/{id}/Refresh` to index a new sidecar; `POST /Videos/{itemId}/Subtitles` with
  `UploadSubtitleDto{Data, Format, IsForced, IsHearingImpaired, Language}` is the clean injection
  path. ⚠ Use the `MediaBrowser` Authorization scheme — legacy token headers are disabled in
  Jellyfin 12.
- Plex: webhooks need **Plex Pass** and arrive as multipart with the JSON in a `payload` field (plus
  a JPEG thumbnail on `media.play`/`media.rate`); `TranscodeSession.videoDecision/audioDecision` is
  the transcode signal from `/status/sessions`.
- Tautulli `get_activity` is the cheapest "is it watching" signal for a Plex household;
  Home Assistant has official Jellyfin and Plex integrations if you prefer automation triggers.

### 8.3 Hosted speech, prices read from each vendor's own page today

| Provider | Word timestamps | Diarization | Price / audio-hour | Trains on your upload by default? |
|---|---|---|---|---|
| [Deepgram](https://deepgram.com/pricing) Nova-3 (batch) | yes | **included** | ~$0.26 ($0.0043/min) | **yes — needs `mip_opt_out=true`** |
| [AssemblyAI](https://www.assemblyai.com/pricing) Universal-2 | yes | included | ~$0.15 ($0.15/hr list) | yes, opt-out available |
| [Gemini](https://ai.google.dev/gemini-api/docs/pricing) `gemini-transcribe-1` | yes (batch only; **live has none**) | up to 8 speakers | ~$0.19 blended | free tier yes, **paid no** |
| [ElevenLabs](https://elevenlabs.io/pricing) Scribe | yes | yes | see page | explicitly forbids unlicensed content |
| [Speechmatics](https://www.speechmatics.com/pricing) / [Azure](https://azure.microsoft.com/en-us/pricing/details/cognitive-services/speech-services/) / [Groq](https://groq.com/pricing) | yes | varies | see page | no by default |
| OpenAI `whisper-1` | yes (only model with them) | no | — | no; **removed 26 February 2027** — [OpenAI deprecations](https://developers.openai.com/api/docs/deprecations), linked from [outside research](outside-research.md) |

Design consequence for #108: consent must say **the audio leaves the LAN**, and the provider record
must capture both the training posture and the opt-out actually sent. For a fully local install
none of this matters — which is the strongest argument for making local the default and remote the
documented exception.

---

## 9. Anime and dub specifics that will bite the glossary (#107 and names)

- **The dub is its own script.** Measured, peer-reviewed: 319.57 hours across 54 professionally
  dubbed titles show dubbing prioritises naturalness and translation quality **over** lip-sync and
  length constraints (Brannon et al., TACL 2023). Practitioner accounts put ADR rewriting at ~1 hour
  per minute of dialogue. So the JP→EN subtitle track is a *semantic hint*, never a transcript, and
  cue counts will not align. Netflix's own rule agrees: use the **dubbing script or dubbed audio**
  as the basis.
- **Names: one house style per show, alias-tolerant matching.** Hepburn vs modified Hepburn vs
  Kunrei/Nihon-shiki differ systematically (`shi/chi/tsu` vs `si/ti/tu`), and long vowels appear as
  macron (`ō`), circumflex (`ô`), doubled vowel (`oo`/`ou`), or nothing. Crunchyroll-style releases
  drop macrons inconsistently. The documented professional rule is **standardised romanisation with
  well-established localised names as exceptions** (Netflix TTSG). Practical implication: store one
  canonical spelling per show and match mishearings against a normalised alias set (strip macrons,
  fold `ou/oo/ō`, fold `si/shi`), rather than a single exact string.
- **Honorifics and name order are inconsistent even within one licensor**, and dubs almost always
  drop them — so canonical names should be base names, with honorific-bearing forms as aliases.
- **Lyrics are licensed content.** Streaming blanket royalties cover *playing* a song, not
  transcribing or translating its words; that needs publisher clearance, which is why simulcast
  tracks usually omit OP/ED lyrics while home-video releases (~90%) include them. Treat sung text
  as a rights-sensitive category, not as free transcript.
- **Dub cards are a spelling authority** (SAG-AFTRA dubbing agreement §9 credits) — cast lists in
  credits are a better source for official romanisations than any romanisation algorithm.

---

## 10. Corrections and unverified claims

**Wrong about Captionarr's own code — my first draft, corrected here and in §1:**

- *"Captionarr only enforces the 2-frame minimum; 3–11 frame gaps are a visible bug."* Mostly false.
  `render.py:131,143-145` closes a gap of 3–11 frames to two frames, asserted by
  `tests/test_render.py::test_a_short_gap_is_closed_and_a_long_one_stays` — bounded by the earlier
  cue's 7 s cap, so a cue at the cap can leave a longer gap, which the test does not cover.
- *"Timing metrics need tolerance F1, signed bias and a calibrated offset."* Mostly false.
  `score_captions.py` already applies a median offset above threshold (computed at 390–391, applied at 392), reports
  `signed_median_ms` beside median and p95 (515–521, at line 520), and counts hits at `NEAR_MS = 250` (37). Only
  a precision-side boundary F1 is missing.
- *"Captionarr uses a greedy line wrapper; optimal wrapping is its opening."* False.
  `breaks.choose` is a DP with weights fitted on 128,008 places, and `breaks.lines` is exhaustive
  over the two-line space. The open risk is that those weights are a development result on 11 shows.

**Refuted / needs qualifying (do not propagate):**

- *"Netflix minimum duration is 4/5 second."* That phrasing exists on the timing page but is a
  typo; 20 frames at 24 fps is 5/6 ≈ 0.833 s, which is what the General Requirements say. Use 5/6.
- *"Captionarr's cue must equal first-word onset and end at last-word offset."* Compatible with
  Netflix's in-time rule, but Netflix **pads out-times ~0.5 s** past speech and snaps to shot
  changes; onset→offset with no padding is the machine tell, not the standard.
- *"2-frame gaps satisfy Netflix."* Only if no gap falls in 3–11 frames at 24 fps.
- *"ASS styling carries into MP4."* It does not; `mov_text` drops position, font and colour.

**Unverified but plausible (flagged so they are not treated as fact):**

- Azure Fast Transcription price (the live page did not render a figure; third-party snapshots say
  ~$0.36/hr). The `whisper-1` retirement date is now sourced: see the provider table in §8.3.
- Whether Google bills diarization separately (no such line item seen).
- Any specific VRAM figure for pyannote/Nemotron (none published; both run CPU by default).
- Any diarization accuracy figure on **English anime dub audio** — none exists. All DERs above are
  meeting/telephone numbers and should be treated as a *lower bound on error* for this domain.
- The LoRA-aligned Whisper aligner's **CPU cost** (its licence is now settled: CC-BY-NC-4.0).

---

## 11. What I would do next, ranked (revised after reading the code)

| # | Action | Why | Effort |
|---|---|---|---|
| 1 | **Realign word times** after recognition — issue [#113](https://github.com/saxlabdev/Captionarr/issues/113) registers the comparison; the aligner itself is the owner's model decision | the single largest lever on the 0.25 s targets: 70% → 84%+ @200 ms before any tuning, and `validation` already has a `sync` hold with no repair behind it | M–L |
| 2 | Add a **per-cue boundary F1** to caption agreement v1 (precision as well as the existing hit rate) | the current measure is recall-only; invented boundaries are unscored | S |
| 3 | Validate the **fitted break weights** on held-out shows | `breaks.py` weights are a development result on 11 shows; that is the risk here, not greedy wrapping | S–M |
| 4 | Register **SubER** (Apache-2.0) as an external anchor, and double-caption 5–10% of the hidden set | only honest estimate of the reference ceiling | S–M |
| 5 | Land **C25** — PR [#119](https://github.com/saxlabdev/Captionarr/pull/119) (containing #104) is **merged** into `next` at `571e6d8` (24 December 2026) | done — SRT and embedded video are in `next`; C26 uses them | done |
| 6 | Raise the out-time pad from 0.3 s to 0.5 s where no shot follows (`render.LINGER`), and settle shot snapping under C35 | the one measured Netflix delta left in the timing table | S |
| 7 | Port Subtitle Edit's **Netflix QC rule table** (MIT on `main`) as validation checks | ready-made, code-verified rule set incl. per-language CPS | S |
| 8 | For C34, feed **speaker-count bounds**, cache per-show voiceprints, and score **WDER / per-cue dash decisions** | DER conceals exactly the error that produces a false dash | M |
| 9 | Draft #108 around **local-first**, with remote requiring word times or a registered aligner, an explicit recorded training opt-out, and no silent fallback | matches the measured failures in the predecessor | S (doc) |
| 10 | Spike **Parakeet-TDT-0.6B-v3** and **Moonshine** word times on real dub audio | the only paths that collapse two stages into one — unbenchmarked on CPU | M |

---

## Appendix A — other standards, and packaging facts

**Other published guides** (for breadth; Netflix remains the right default): Amazon Studios
English SDH (2/2025 V4) allows cues 2–4 frames early and pairs 20 cps with 180–200 wpm; Disney
supply specs tighten CPL toward 32 for mobile/SCC; DCMP's Captioning Key (US educational) caps at
6 s, 32 chars, and allows up to 1 s 10 frames minimum duration; EBU-TT-D / IMSC 1.3 (W3C REC, May
2026) are the delivery formats for broadcast and Apple respectively. Public guides disagree on
just about every number — Netflix 5/6 s vs BBC "no maximum" vs DCMP 6 s — so cite the one you
target rather than claiming "the standard".

**Packaging / ops:**
- Unraid ships Docker apps via Community Applications XML templates (`/boot/config/plugins/dockerMan/templates-user`),
  with host paths as `Config` entries. Large models belong on a **persistent host volume**, not in
  image layers — download-or-mount at first run, never bake a 3 GB model into every pull.
- NVIDIA on Unraid: install the Nvidia-Driver plugin, add `--runtime=nvidia` to Extra Parameters,
  set `NVIDIA_VISIBLE_DEVICES` (GPU UUID or `all`) and `NVIDIA_DRIVER_CAPABILITIES=compute,utility,video`.
- Declare a Compose `healthcheck` (test/interval/timeout/retries/start_period) and expose a health
  endpoint; without it, operators can't tell "loading model" from "wedged".
- Scheduled work should defer while a session is active — both media servers expose that signal
  (§8.2), and it costs one HTTP call.

## Appendix B — where this lands

| Research area | Roadmap / issue |
|---|---|
| Recogniser choice, alignment stage, hallucination config | M2 (#11), C21–C24 |
| Presentation numbers, gap chaining, shot snapping, line breaking | M3 (#12), C32–C34 |
| Speaker separation, overlap, signs & lyrics | M3 (#12), C34/C36/C37 |
| SRT export, embed, container limits, font attachment | M2 (#11), **C25 (#101)** |
| SubER, name lens, bootstrap, reference ceiling | **C07 (#107)**, QUALITY.md, benchmark register |
| Provider contract, consent, spend cap, opt-outs | M6 (#15), **C61 (#108)** |
| Install, model distribution, Docker/Unraid | M4 (#13) |
| Prior art porting (Subtitle Edit, ffmpeg conventions) | M1–M2 as implementation aids |

### Sources


Primary documents read directly: Netflix TTSG (General Requirements, English USA, Subtitle Timing
Guidelines) · BBC Subtitle Guidelines (bbc.co.uk/accessibility/forproducts/guides/subtitles) ·
Jellyfin media docs · FFmpeg/mkvmerge manuals + local experiments · libass wiki · Aegisub 3.5 manual ·
Matroska codec specs · AOSP/Plex/Jellyfin issue threads · PyPI registry (versions dated) ·
GitHub licence files (Subtitle Edit, ffsubsync, subaligner, whisperX, Aeneas, AppTek/SubER) ·
arXiv 2303.00747 (WhisperX), 2609.32396 (FA-Bench), 2610.17782 (Where Words Begin and End) ·
Brannon et al. TACL 2023 · Stolcke & Droppo 2017 · NER (Romero-Fresco & Martínez 2015) ·
ITU-R BT.500 for subjective testing.
