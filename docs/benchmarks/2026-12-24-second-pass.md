# Second pass: names, prompts, subword details and delivery

From Hermes (Frederick) · 24 December 2026 · Checked against `next` at `65098a8`

A dated reading record, not a specification. It changes no target, threshold or default, and where it
disagrees with [`QUALITY.md`](../QUALITY.md) or a benchmark register, those win. Companion to
[the first reading record](2026-12-24-external-reading.md) and its [source checks](primary-source-review.md).

This pass went after the four questions the repository cannot answer from its own tests: **does a
glossary pass actually fix names**, **how does a prompt reach the recogniser**, **is any text clean-up
worth it for English**, and **which players can show what we render**. Every headline number below was
read at its source by me or produced by a command; the few that were not are marked.

## 1. Names: an offline glossary pass works, and its known failure is over-correction

**Attribution correction.** SpellMapper is **NVIDIA** (Antonova, Bakhturina, Ginsburg), arXiv 2306.02317,
not an Alexa 2021 system. The Amazon Alexa work with phonemes is a different paper (Wang et al.,
Interspeech 2020, which used a *synthetic* error simulator on product and business-name catalogues).
A citation that conflates them is wrong about both.

| Approach | What it costs at run time | Measured | Notes |
|---|---|---|---|
| **SpellMapper** — n-gram candidate retrieval, then a char-level BERT tagging each character with candidate 1–10 or 0 | 268 MB checkpoint + ~113 MB mapping table, CPU-only, purely textual, no re-decoding | WER 6.69→5.26 (Spoken Wikipedia), 5.88→5.50 (SPGISpeech), 3.35→2.89 (UserLibri) | NVIDIA NeMo code Apache-2.0; the checkpoint `bene-ges/spellmapper_asr_customization_en` is CC-BY-4.0 — **bundleable**, unlike most name models. Precision 77.6–88.7% |
| **Double Metaphone + grapheme distance + a rejection gate** | milliseconds, no model, no data | 63% relative WER cut on a call test set (Samsung, Interspeech 2020) | The rejection stage exists precisely to stop a correct name being "fixed" into a rival list entry |
| **Phoneme-channel rewriting** (grapheme + phoneme, CMUdict/G2P) | CPU; needs a G2P for romaji names, which CMUdict will not cover | 17.9% better entity error rate than text-only rewriting (Alexa 2020) | Best cheap upgrade to a string-distance matcher |
| **Glossary-constrained LLM rewriting** | a local LLM or a paid API | 8–46% relative entity-phrase WER reduction, edits restricted to the entity list and each verified (RECOVER, arXiv 2603.16411) | The *constraint* is the transferable idea; GPT-4o is not offline |

**The measured risk is over-correction, three independent ways.** SpellMapper's own precision implies
roughly one wrong rewrite per six or seven fixes, with a documented case of a phrase being rewritten
into an unrelated one. In the 2026 `cbias` benchmark (Sony, arXiv 2612.12661), SpellMapper on earnings
calls cut listed-word error 38.41 → 24.93 but that is a 35% relative gain on *semi-scripted* speech, and
on LibriSpeech it raised non-keyword error and gave a worse WER than no biasing in three of four
settings. Naive LLM rewriting is measured to *hurt*: feeding the whole context raised name error from
32.3% to 43.4%, worse than doing nothing.

**Reading for Captionarr:** the `name lens` in #107 is the right instrument, and its `broken` column is
not a formality — it is the failure mode every measured system shows. Spelling corrections should be
candidate-limited, verified, and gated by a rejection test, never free-form rewriting.

## 2. Prompts: the token budget, and which end gets truncated

Read from source at tag `v1.2.1` (`faster_whisper/transcribe.py::get_prompt`), which matches the
one-window-in-ten probe in [outside research](outside-research.md#a-names-prompt-reaches-one-window-in-ten):

- `hotwords` are re-encoded and prepended **on every window**, and if the list is long it keeps the
  **head**: `hotwords_tokens[: max_length // 2 - 1]` — 223 tokens, tail silently dropped.
- Rolling previous context keeps the **tail**: `previous_tokens[-(max_length // 2 - 1):]`.
- Passing a `prefix` suppresses hotwords entirely (`if hotwords and not prefix`).
- Each list is capped **independently** at 223 tokens: hotwords at `hotwords_tokens[: max_length // 2 - 1]` and previous context at `previous_tokens[-(max_length // 2 - 1):]`. These are not two lists competing token for token — a name list longer than 223 loses its own tail and still leaves the previous-context half its own 223. What they do share is the 448-token window that the window's output also needs. In whisper.cpp the trade is different and explicit: a carried prompt does shorten the rolling context, and its header warns it "may reduce conditioning on previous text", which is the mechanism behind names-up/words-down there.
- Truncation direction differs per engine: faster-whisper hotwords keep the **first** names,
  whisper.cpp and OpenAI prompts keep the **last**. A list ordered for one is wrong for the other.

**The cadence question has an answer in this project's own history**, and it is not "repeat
everywhere": names in front of every **pause-cut chunk**, replacing a whisper.cpp server, improved word
error **6.67%→5.58%** and names **80.9%→86.1%** after repair over 55 episodes
([predecessor results](predecessor-results.md), record [#527](https://github.com/SaxxyToo/DubTitlerr/issues/527)).
The fixed 30-second window comparison is not in the registered row, so its numbers are not quoted here;
no published study compares the two cadences, and that choice must be registered, not assumed.

## 3. For English, do not add punctuation or truecasing post-processing

Horizon-Labs evaluated restoration models **on real Whisper-large-v3-turbo output** over FLEURS
(6,424 read sentences, 20 languages), scoring end to end so that a mark on a misrecognised word counts
as missed. English:

| English, on Whisper's own transcript | Punctuation F1 | Casing F1 |
|---|---:|---:|
| Dedicated restoration model | 0.768 | 0.831 |
| **Whisper's own output** | **0.789** | **0.831** |
| Restoration model on the *correct* text (ceiling) | 0.863 | 0.915 |

The model card says it plainly: in the 11 European languages "Whisper's own punctuation is slightly
better", and the models only win clearly in Arabic, Chinese, Japanese, Korean, Hindi and Persian. A
second, independent write-up measured the same shape in Japanese (restored 0.888 vs Whisper 0.607) —
the win is real, but it is a non-European win.

**Consequence:** the sentence-punctuation and capitalisation targets in `QUALITY.md` should not be
chased with a restoration model for English. The 0.768 and 0.789 figures above are punctuation F1 on raw
ASR text, from a different corpus and a different scorer, so they are **not** comparable with this
project's 95% target and are not offered as a measurement of it. They say one thing only: adding a
restoration model would not raise English punctuation. Whether the target is reachable is a question for
the registered measure.

## 4. Audio conditioning: one cheap step, and four cargo cults

| Step | Verdict | Evidence |
|---|---|---|
| **Extract the 5.1/7.1 centre channel** | keep doing it | Dolby's own mixing guidance places dialogue in the centre, and a standard Lo/Ro downmix attenuates that channel by 3 dB while summing music and effects into it. **No published WER delta for centre vs downmix exists (unknown)** — the case is convention and signal theory, not measurement |
| Loudness normalisation (EBU R128 two-pass) | neutral — safe, not a lever | RMS normalisation measured 8.00% vs 7.70% WER with overlapping intervals (arXiv 2601.19949); Whisper rescales each 30-second chunk's log-mel to its own maximum, which is why |
| High-pass at 80–100 Hz | harmless hygiene | band-pass sweeps move WER within ±0.3 points around baseline; not a win |
| Resampling 48 kHz → 16 kHz | already correct | Whisper takes 16 kHz mono natively and its loader resamples for you |
| Denoisers **before** Whisper | actively harmful | MetricGAN+ on 4 modern systems × 10 noise conditions: original noisy audio beat enhanced audio in **all 40 configurations**, by 1.1 to 46.6 absolute semWER points (arXiv 2512.17562). RNNoise specifically degrades larger Whisper models |
| Dropping OP/ED regions from the audio | harmful | removing song regions measured 15.5% → 16.1% CER on 15 Japanese broadcast recordings, because the cut takes dialogue with it |
| VAD choice | matters more than expected | on the same material, one VAD emitted 54 characters inside song windows where another emitted 2,274; gates tuned to reject singing also delete loud dialogue |

**Design consequence:** transcribe the whole track, then remove lyric cues *at the cue stage* by time
range and a music/singing decision — never by cutting the audio. Keep the centre extraction and add a
centre-energy check so a mix with dialogue panned elsewhere falls back to a downmix.

## 5. Delivery: styled ASS exists only where libass or burn-in exists

Verified today from the vendor's own pages:

- **Jellyfin for Android TV 0.20 (2026-11-10)** now renders ASS/SSA on-device with libass: "Support is
  still experimental… disabled by default", enabled in advanced playback settings, server 10.11+.
  This is the first version where styled output can reach the owner's Android TV box without a transcode.
- **Jellyfin web** renders ASS through `@jellyfin/libass-wasm` and can use MKV-attached fonts and server
  fallback fonts. **Jellyfin 12.0** (2026-09-08) stopped converting SSA to ASS server-side and losing
  styles — so promising styled output is newly defensible on 12+, and was not on 10.x.
- **ExoPlayer/Media3's built-in SSA path strips everything** except basic style, `\an` (all nine,
  including `\an8`), `\pos`, and `\move` reduced to its end point. Karaoke, `\t`, `\fad`, `\clip`,
  drawing mode and mid-line overrides all vanish.
- **Plex mobile without burn-in** is "only the text with basic formatting" (official FAQ); desktop
  renders ASS natively; burn-in is the default for ASS and reproduces it at libass fidelity.
- **VLC** uses libass when built with it, and otherwise a text decoder that honours only `\an`.

**Consequence for C25 and C37:** a generated ASS is a contract that says "requires a libass renderer or
burn-in". SRT plus an optional burn-in is the only output that is guaranteed everywhere. Keep generated
files free of VSFilter quirks (explicit `\N`, balanced parentheses inside `\t`, exact font names, no
`\fe`, no HTML tags).

## 6. Where canonical spellings can legally come from

This decides whether a glossary can be seeded or must be typed by hand.

| Source | Alternate-spelling field | Licence | May it ship inside a GPL-3.0 repository? |
|---|---|---|---|
| **Wikidata** | `labels` + `aliases` | **CC0** (structured data namespaces) | **Yes**, unbounded reuse, no attribution duty (cite anyway) |
| **AniDB** | titles: `type=official` per language, `synonym`; characters: kanji + one transcription only | **CC BY-NC-SA 4.0** | **No** — the NonCommercial term conflicts with GPL-3.0 (ShareAlike alone does not infect a collection; see [0012](../decisions/0012-glossary-data-sources.md)). Runtime fetch + per-user cache only; its own API rules *require* heavy local caching and ban bulk extraction or scraping |
| **AniList** | `Character.name.alternative[]`, `alternativeSpoiler[]` | proprietary terms | **No** — "backup or data storage service" and "hoarding" are prohibited; 90 requests/min, currently degraded to 30 |
| **Jikan** (MAL proxy) | `nicknames[]`, `name_kanji` | scraped MAL content | No — and MAL's agreement forbids scraping and even unauthorised alteration; treat as runtime lookup |
| **VNDB / aninames / anime-offline-database** | `aliases[]`, romaji fields | ODbL / DbCL | **Yes, as separate data files** with attribution |

**Consequence:** a shipped glossary seed can only be built from CC0/ODbL/CC-BY-SA sources, and the ODbL
ones as their own files. Anything from AniDB or AniList must be fetched at run time into the user's own
cache, with attribution, and must never be committed. This is a licensing boundary as the licences read,
proposed in [0012](../decisions/0012-glossary-data-sources.md) — which of these sources the project adopts
is the owner's decision, not a preference already settled here.

## 7. What is still unknown

- Any WER delta for centre-channel extraction versus downmix, on this material. A 20–30 episode A/B on
  the owner's own rips would settle it; nobody has published it.
- Agreement between two professional dub-caption versions of the same programme (unchanged from the
  first record).
- Whether Jellyfin Android TV 0.20 passes MKV-attached fonts to its libass renderer — no code path was
  found either way.
- What Plex counts as "complex ASS/SSA" when it decides to burn in. Undocumented.
- Any post-ASR name correction measured on acted, overlapping dub dialogue. Every published number is
  read speech, lectures, earnings calls or voice commands.
