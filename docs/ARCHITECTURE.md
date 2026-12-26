# Architecture and implementation contracts

One self-contained application manages a local library. Start with a CPU image and an NVIDIA image. A remote speech server is optional. An offline installation with provisioned models and glossary data must work without contacting a service. Keep the coordinator and SQLite state on local persistent storage. A media share can hold videos and published outputs.

## Candidate stack

Evaluate Python, FastAPI, Pydantic, SQLite, Alembic, Svelte 5, TypeScript, FFmpeg, MKVToolNix, modular speech providers and server-sent events or WebSockets. Favor the simplest option meeting the tests. Record significant framework decisions, dependency costs and alternatives. No mandatory external database, broker or paid provider. Build a new visual system. Port individual components only with evidence.

## Ownership and sequence

```mermaid
flowchart TD
  A["Scan or webhook"] --> B{"Eligible and identified?"}
  B -->|Unclear| C["Explain or ask"]
  B -->|Yes| D{"Compare source and revisions"}
  D -->|Current| E["Verify installed export"]
  D -->|New audio| F["Transcribe and recover"]
  D -->|Reuse words| G["Apply edits and render"]
  F --> G
  E -->|Missing and restorable| H["Stage verified bytes"]
  E -->|External edit| C
  G --> I{"Validation passed?"}
  I -->|No| C
  I -->|Yes| H
  H --> J["Publish and verify"]
  J --> K["Refresh player and report"]
```

| Record | Stable meaning and invalidation |
| --- | --- |
| Library item | Work, episode and external IDs. A path is a locator. A rename may keep identity. |
| Source | Cut, performance, selected stream, offset, duration and fingerprints. A track index alone is insufficient. Incompatible audio invalidates recognition. |
| Transcript | Immutable word IDs scoped to one transcript, speech times, confidence, chunk boundaries, effective prompt, selected model, preprocessing and source identity. Keep raw evidence private. |
| Glossary snapshot | Revisions, source priority, selected entries and local overrides. A display-only spelling correction can replay text. A changed recognition hint requires a separate decoding decision. |
| Edit | Transcript ID, anchored word range, neighbor evidence, intent, scope, author, revision and predecessor. Block ambiguous transfers and retain a reviewable candidate. |
| Render | Input revisions, renderer version, cue-to-word map, display times, layout decisions, format and bytes or verified artifact reference. A layout change reuses speech. |
| Publication | Destination ownership, prior and intended digest, verified installed digest, generation, recovery marker and player visibility. Missing or altered files invalidate delivery status. |
| Job and cost | Requested action, stage, attempt, checkpoint, input revision, cancel state, reservation, settlement and evidence. A held budget cannot invalidate completed work. |

### What identifies an episode

[`captionarr/store.py`](../captionarr/store.py) keeps four things apart, because each changes on its own. The [decision and its alternatives](decisions/0007-identity-store.md) are recorded.

| Record | What it is | What changes it |
| --- | --- | --- |
| `item` | The work and episode a person means, with external IDs | Nothing about a file |
| `cut` | One picture, by a fingerprint of its packets and when they play | Another cut, or the picture encoded again |
| `recording` | One audio stream, by a fingerprint of its packets | Another mix, another dub, or the sound encoded again |
| `source` | One cut with its audio streams, their order, languages, offsets and packet times | Any of these |

A path is only a dated sighting of a source. A renamed video keeps its item, and another video at a known path becomes a new source of the same item. A picture that is already known always decides over the path, and a caller that names another item for it gets a conflict. A file that is still being copied or cannot be read to its end is refused and recorded nowhere.

A **performance** is the group of recordings that verdicts call the same spoken dub. Comparing two recordings gives `same`, `other` or `unknown`. Without a verdict the answer is `unknown`, except that recordings whose files name different languages are `other`. Language tags are brought to one form first, and a tag nobody can read counts as none. `unknown` means ask, never reuse. A verdict that contradicts an earlier one is refused, and every verdict can be taken back.

Later records refer to a **recording**, never to a performance number, and ask for the performance when they compare. The planner's source is the cut and the performance of the chosen stream.

### Which videos of a library

[`captionarr/library.py`](../captionarr/library.py) finds the videos of the operator's folders and says for each why it is in or out. [`captionarr/naming.py`](../captionarr/naming.py) reads which episode or film a file is from its folders, its name and the `.nfo` file of the show. Neither changes anything in a media folder, and neither starts work. No page calls them yet, and the only command is the preview below.

- **Two steps:** `sweep` lists the folders, and `arrived` does the same for one file that somebody told about. `look` then reads one video to its end, with the steps below, and is repeated only if the file, its name or a subtitle beside it changed. `files` works out the state from what is noted, so an answer counts at once.
- **Mixed folders:** only the genre or tag in a `.nfo` file says that a show is anime. Another genre leaves it out. Animation, or no information, is one question for the show, and none of its videos is opened before the answer.
- **Waiting:** a file has to look the same for 60 seconds by our own clock. A copy that stopped halfway is then refused by `observe` and waits for the next change.
- **Time:** reading a video is stopped after two minutes and a second for every MiB, and it is then held as `too_slow`. The steps after the look have the same limit and the same word: decoding the sound, comparing two mixes, and building and checking an [embedded video](#optional-srt-and-an-embedded-video-c25). A network drive that stops answering altogether can still hold up the program, because the system does not let it go.
- **Gone:** a library folder that is missing, empty or unreadable changes nothing. The same goes for a folder within it that cannot be read. A drive that comes back with only a part of its files cannot be told from one where the others were deleted. Their items stay, and are found again by the picture.
- **Renamed:** if a known picture has a new name and its old file is gone, the item takes the new name. If the old file is still there, its drive is away, or the new name already belongs to another item, it is a question.

| State | Reasons |
| --- | --- |
| `ready` | `no_captions`, `chosen` |
| `waiting` | `still_copying`, `not_read`, `incomplete_video` |
| `skipped` | `extra`, `not_anime`, `chosen`, `official_captions`, `no_audio`, `no_english_audio` |
| `asks` | `which_episode`, `which_show`, `is_it_anime`, `other_episode`, and the questions about the sound and the captions |
| `held` | `unreadable`, `no_picture`, `too_slow` |

An answer is `belongs`, `on` (also with official captions), `off` or `open`, which takes it back. The newest one counts. One for an episode wins over that of its show.

The names were tested only with made-up folders. [`tools/preview_library.py`](../tools/preview_library.py) shows what would be made of real ones before a video is opened:

```sh
python3 -B tools/preview_library.py --anime /media/anime --mixed /media/films --names preview.txt
```

It reads names, sizes and dates, and `.nfo` files only with `--nfo`. The printed counts hold no names, and a name that was not understood appears as a shape such as `a/a a 0.a`. The file from `--names` lists the shows and episodes as understood. It is private, and only its owner can read it.

### Which sound gets subtitles

[`captionarr/selection.py`](../captionarr/selection.py) answers this for a recorded source. `observe(video)` reads the titles and marks of the audio streams together with their sound, and `select(store, source, seen)` returns the outputs or one question. If what was seen is not that source, because the file was replaced, it is refused. Otherwise the title of a commentary could land on the dub.

| Stream | Class |
| --- | --- |
| Marked as commentary, or titled so | `commentary` |
| Marked for the visually impaired, or titled as audio description | `descriptive` |
| English by its tag | `dub` |
| Another language by its tag | `other_language` |
| No readable language, a title that contradicts the tag, or a title that says there is no speech | `unclear` |

- The default mark and the order of the streams never decide. They are only shown.
- One performance is one output with every mix of it in the file. Distinct dubs get an output each: `.eng` for the one known first, `.dub-<number>.eng` for the others.
- Questions, each without outputs: `performance_unknown` with the pairs that need a verdict, `audio_unclear`, `chosen_dub_missing`, `no_english_audio` and `no_audio`. An unclear stream beside a dub is shown and does not stop the dub.
- A choice made with `Store.choose` wins over every class. If a later file does not carry that dub, or it is not known, that is a question and never another dub.
- Titles are read with every observation and not stored. They identify nothing.

**Two mixes of one dub.** [`captionarr/sound.py`](../captionarr/sound.py) answers `performance_unknown` where the sound is clear. `settle(store, source, video, seen)` compares the levels in the band of voices over six minutes, in windows of ten seconds, at the shift of up to two seconds that fits best. Music is the same in every language, so the tenth of the windows that agree least decides.

| Pairs from real files | Compared | From 0.80 |
| --- | ---: | ---: |
| Two English streams | 74 | 53 |
| Another language and the English dub | 75, highest 0.71 | 0 |

- From 0.80 the two are kept as `same`, given by `sound`, with the value as evidence. Everything else stays a question. A low value never means `other`. No real example of two different English dubs was available to test.
- A pair that anybody ever answered is not compared, also if the answer was taken back. An answer that arrives while the sound is compared wins too: this is checked again in the transaction that writes the result.
- The file has to be the one that was observed (`Observation.state`), before and after listening.

### Episodes that already have captions

[`captionarr/captions.py`](../captionarr/captions.py) applies [decision 0006](decisions/0006-existing-captions.md). The caller recognizes speech of the selected dub in `windows(length)`. `inside(video)` and `beside(store, video)` read the text tracks, and `judge(heard, tracks, windows, choice)` answers `process`, `skip` or `ask` with a verdict for each track.

- **Tracks:** the subtitle streams and files that are English or do not say. Picture-based ones cannot be compared. Files that Captionarr published, by their bytes, and tracks with the mark of a generator never count.
- **Score of a window:** the smaller of two shares, heard words found in the track and words of the track that were heard. Only runs of at least 4 words count, within 3 seconds.
- **Score of a track:** the middle one of 12 windows of 30 seconds, so songs may spoil a few. From 0.80 it matches. Up to 0.74 is clearly different, but only if few of the heard words are in the track. If they are there and much of the shown text was not heard, the recognizer missed speech. That is a question, and so are values between the limits, fewer than 100 heard words in all, and speech in fewer than half of the windows.
- **Captions for another cut** have the right words at other times. They are a question, because they do not fit this video.
- **Origin of the limits:** 65 development episodes with 217 text tracks. [The measurement](https://github.com/saxlabdev/Captionarr/issues/69) is on the issue. Shows with other dubs still have to confirm them. On 44 other episodes, all originally English, [the first version](https://github.com/saxlabdev/Captionarr/pull/85) of the rule missed or doubted 8 of 44 official captions, and matched none of the captions of another episode. [The present one](https://github.com/saxlabdev/Captionarr/pull/87) still recognizes 36 and asks about the other 8.

Nothing is stored here. `library.choose` keeps the user's choice.

### What was asked and what was heard

[`captionarr/recognition.py`](../captionarr/recognition.py) writes a **run** before the recogniser is called and its **transcript** afterwards, whole or not at all. A run without a transcript never finished and is not offered for reuse. The database refuses to change, delete or extend these rows.

| Record | What it holds |
| --- | --- |
| `run` | The audio stream of one source, its offset, and the inputs as sent: engine, model and its revision, language, prompt, preprocessing and settings |
| `transcript` | One production of words. Running again makes another, even with identical words |
| `chunk` | Where the audio was cut, or not known |
| `word` | The text as heard, when it was spoken, confidence and chunk. Its number in the transcript is its ID |

- **Recognition identity:** a digest of the sound and every input. One unknown input means no identity, and such a run matches nothing. An empty prompt is known, a missing one is not.
- **Reuse** needs the same identity, the same recording and the same packet times. `Store.fits()` decides this for the words and for the [planner](PLANNER.md#on-the-store) alike. A new file name, a new language tag or a picture that was encoded again keeps the words. A gap or another offset does not.
- **Times** are stored as the recogniser gave them, from the start of the audio stream, and read from the start of the picture. Whoever decodes the audio must keep its gaps, or every time after a gap is wrong.
- **Private:** the prompt and the words stay in the database. Errors and printed objects never hold them.

### A speech pass that goes on where it stopped

[`captionarr/speech.py`](../captionarr/speech.py) decodes one stream, cuts it into pieces and gives them to a recogniser one by one. The recogniser is a small interface: samples in, words with times out.

| Step | Rule |
| --- | --- |
| Sound | 16 kHz, one channel, in a temporary folder. A gap becomes silence, and so do the samples that an encoder put in front and a decoder skips. In surround only the centre is heard. A file that is not the observed one, or a sound that is not as long as its stream, is refused |
| Pieces | At most five minutes, cut at the quietest half second of the last minute. The same sound is always cut in the same way. Given windows must not overlap. One that is partly outside the sound is cut to it, and one without any sound is refused |
| Checkpoint | A `piece` row holds the words of one piece, its bounds and a digest of its samples. No words is an answer too. It is written before the next piece starts and never changes. Its `signals` column says how sure the recogniser was of each passage: the chance that nobody speaks, how repetitive the text is, the average token probability, and whether it had to try again. **Nothing acts on them yet.** They are not part of the identity, so older transcripts stay usable, with their signals unknown. `speech.passages_of` reads them. No signal does not mean a good one: faster-whisper leaves out a passage without text and says nothing about it. The `limits` column holds the limits at which the recogniser tried again or left a passage out, and who chose them. They are not part of the identity either, and `speech.limits_of` reads them. Older pieces have none. The `silence` column says how long each word is quiet at its beginning, as described below. **Migration:** step 9 adds `signals`, step 10 `limits` and step 12 `silence`; going back drops them |
| Going on | The newest unfinished run with the same recognition identity continues at its first missing piece, if `Store.fits()` agrees and every kept piece has the bounds and samples of today. Otherwise a new run starts. An unknown input is never continued |
| Stopping | `go_on` is called before decoding, before each piece and before the end. If `jobs.renew()` raises there, nothing more is heard and no transcript is written. A piece that was being heard at that moment is still kept, because it is evidence and not a delivery |
| Finish | All pieces become one transcript in one transaction, with times from the start of the stream |

[`captionarr/whisper.py`](../captionarr/whisper.py) is the first recogniser: faster-whisper on this computer, as an optional install with [`requirements-speech.txt`](../requirements-speech.txt).

- **The model is a local folder** and nothing is ever downloaded. A missing file is named before anything is loaded. The revision is a digest of the names and bytes of its files, so the same model in another folder is the same model. Before and after every load the files are checked against the request. If they changed, the run stops before the piece is kept, and goes on when the same bytes are back.
- **The processor or graphics card, the way of calculating and the seed** are part of the request, because each can change the words. If the library would calculate in another way than asked, the run stops.
- **Every piece is heard for itself,** by a freshly loaded model with the same seed. A hard passage is decoded by chance, and that chance goes on inside a loaded model. With one model for all pieces, a run that went on differed by a few words from one that never stopped.
- **A recogniser often starts a word in the pause before it.** While the sound of a piece is there, `speech` measures how long each word stays at least 10 dB below its loudest 50 ms, in steps of 10 ms. Under 100 ms it is 0. `speech.silence_of` reads it. The heard times are never changed, and the measuring is not part of the identity, so older speech stays usable with its silence unknown.
- **The renderer skips that silence by default.** A word starts where it is heard, but never earlier than its heard time, past the last 80 ms of the word, or past the next heard start. A word shorter than 80 ms keeps its heard start. The heard times stay in the store, and `render.Layout(skip_silence=False)` shows them as they are. Unknown silence moves nothing. The layout is part of the revision, and `validation` makes the same file again to compare. It [passed on two unused shows](benchmarks/2026-12-25-sound-starts.md). The owner chose it as the default on 25 December 2026, after stopping the blind playback without a verdict. A file from before is rendered again from the stored words. Words from before the silence was stored need a new hearing to gain from it, and nothing starts one for that alone.
- **Names can be given to the recogniser,** and nothing does so yet. `Whisper(names=...)` sends them as `hotwords`, which reach every window of 30 seconds. A `prompt` reaches only the first window with speech. The library cuts a list over 223 tokens without a word, so names from the first one without room on are left out here, and the request holds what was sent. Sending them for the hearing that becomes the subtitle [did not pass](benchmarks/2026-12-25-names-first.md): it corrects many names and invents others. Taking only the corrections at names from such a second hearing [passed on two shows](benchmarks/2026-12-25-name-corrections.md). `captionarr/second.py` does that, [described below](#a-second-hearing-with-names), and it is off by default.
- **Three limits are left to the library:** `log_prob_threshold`, `compression_ratio_threshold` and `no_speech_threshold`. What it really used is recorded with every piece. A test keeps them out of `SETTINGS`. Setting one would make it part of the request, and all stored speech would be heard again.

### How a doubtful place is settled

[`captionarr/repair.py`](../captionarr/repair.py) takes ranges of heard words with one or more things they could be instead, and lets a chooser pick one of them or keep what was heard. It never writes text of its own, because free rewriting put more wrong names in than it repaired ([evidence](https://github.com/SaxxyToo/DubTitlerr/issues/622)).

| Part | Rule |
| --- | --- |
| Candidate | Comes from the glossary or from another hearing. A translation says what was meant and not what this dub says, so nothing can come from it |
| What the chooser sees | The heard words, the rest of their sentence up to 12 words on each side, the candidates of this place, the reason for the doubt, and at most two translated lines of the same moment |
| Answer | The place of one candidate, or keep. Anything else counts as keep and is stored as refused |
| No chooser, or one that is away | Everything stays as heard and the subtitle is still made. A chooser that was away is asked again next time |
| No candidate | No question. A stammer, a repeated word or informal spelling is never touched |
| Marks | Quotes, commas and full stops around the words stay |
| `decision` | One row for each question: everything that was shown, who chose, the result, the text and the explanation. It never changes. A chooser is not asked again once it chose or kept. If two workers ask at the same moment, the first stored choice or keep counts for both. A refused answer, or none, is asked again |

`repair.readings()` names the ranges that are to be read differently. The heard words and their times stay as they are, and every range still points to them. A word that was never heard cannot be repaired here. That needs a second listen.

### A second hearing with names

[`captionarr/second.py`](../captionarr/second.py) compares the words with those of a second hearing that was given the names of the episode. **It is off by default.** The rule comes from [a test on two shows](benchmarks/2026-12-25-name-corrections.md).

| Part | Rule |
| --- | --- |
| Doubt | The second hearing has a sent name in place of one to four heard words, and is at most one word longer. Nothing is added where nothing was heard, and nothing is deleted |
| Already right | A name that the first hearing has too is no doubt, also behind a stammer: `O-Orrin` stays |
| Taken without a person | `second.Names` is a chooser without a model. It takes one word for one word, and pieces of a word count as one |
| Left open | Everything else stays as heard and is listed for review, because a name says nothing about the words beside it: `no Orange` must not become `yes Orrin` |
| Stored | Both hearings, each under its own request. The first one's words and times never change |

This is stricter than what was tested, where every such place was taken. On the 37 episodes of that test, counted afterwards by the captions, it takes 408 corrections that lower the word errors, 7 that change nothing and none that raise them. It leaves 58 open: 45, 11 and 2. The kept ones together still meet every limit of that test. It was written knowing those episodes, so this is a description and no new test.

A failed second hearing stops the output, so that a subtitle without the corrections is never published as if they had been tried. A subtitle that is there already is left alone.

### Which spelling of a name holds

[`captionarr/glossary.py`](../captionarr/glossary.py) answers this for one episode, from spellings and personal choices that are given to it. It keeps the personal choices and changes no dialogue. The rules are those of the [product](../PRODUCT.md#glossary-behavior) and of decisions [0011](decisions/0011-community-glossary-files.md) and [0012](decisions/0012-glossary-data-sources.md).

| Part | Rule |
| --- | --- |
| Order | The class of the source decides, and within a class the narrower scope: a season before its show, a show before its franchise. A scope that names something the episode does not is left out, and nothing unknown is guessed |
| Personal choice | Wins at every scope, and the narrower choice wins over the wider one. It follows its entry through changed spellings and replaced entries, and stays when the entry is gone, which is flagged. `inherited` is what holds without it, so a reset only removes the choice. `inherited_flags` says what is open there |
| Keeping choices | `choose()` adds a row to `spelling_choice` and `reset()` adds one that takes a choice back. The newest row of a name or term in a scope counts, and an older choice never returns. Rows never change, so a spelling that was taken back stays in the private database and its backups. A choice that was changed since it was shown is not reset. A screen has to say that a reset does not erase the old text, show every scope it affects, and read the choices again after a restore |
| Dub captions | Count from two episodes that agree. The product says "several", and two is this module's reading. With one they are a suggestion |
| Scored episodes | Their captions are left out completely, also as a suggestion. The caller has to name them as `withheld` |
| Equal sources that differ | Flagged as a conflict. Equal means the same class and equally narrow, also if one names the show and the other its community. Dub captions of more episodes go first. Otherwise the order of the alphabet decides, only so that the answer is the same every time |
| Dub and wiki differ | Both are given and flagged. A personal choice or an approved community entry has settled it |
| Suggestion | Shown as unverified and never proposed for dialogue. Neither is a spelling that rests on a translation only |
| Mishearing | Kept with the name, together with every weaker or replaced spelling. The next part looks for them |

**Not here yet:** a screen or command for personal choices, and reading a release file. The caller has to say which spellings are about the same name. In a release file the [shared `name`](decisions/0011-community-glossary-files.md#one-name-several-entries) of its entries says so, and `successors` takes the way from an entry to it.

### Which names are in an episode

[`captionarr/names.py`](../captionarr/names.py) looks for the spellings that hold for an episode in the words that were heard. It reads only what it is given, so the same words and spellings always give the same answer, without a network. It changes nothing.

| Part | Rule |
| --- | --- |
| Found | Every name that is in the words, with its source, its flags and its places. The others are left out |
| Doubt | A known mishearing becomes a doubt for the chooser above, with every name it could be. Without a chooser the words stay as heard. A name that is only a suggestion is never offered |
| Right | What is spelled right for any name is left alone. That comes first, so no doubt holds a part of it, also not a longer known mishearing |
| Longest match | A part of a longer name is not taken for another one. Words do not join across a comma or the end of a sentence, and a mark that stands alone is not part of a name |
| Endings | A possessive is matched and kept: `Orin's` becomes `Orrin's`. So is a plural of a word with a capital, but not where the name ends in a hissing sound. The words as they are go first: `Kessas` is not also the plural of `Kessa` where both are names |
| Capitals | A small letter does not match a form with a capital: an orange is a fruit, also if `Orange` is a mishearing. A difference in capitals alone is never a doubt |
| Unknown | Words with a capital inside a sentence that no spelling knows and that are never written small, the most frequent first. They stay as heard and wait for a person |

**The names for a second hearing** come from `names.hint`. It takes the spellings that hold for the episode and the lines of its translation, and gives the names to send, the most frequent first, each with the entries and sources it comes from. Given the translations of the show's other episodes too, it uses the rules by which the [test on two shows](benchmarks/2026-12-25-name-corrections.md) chose its names. On the 37 episodes of that test it then sends 381 names in place of 363, and without them 398. Most of the 19 that remain stand only in capitals there, which that test did not count. One name is missed. What the difference does to the words is not measured.

| Part | Rule |
| --- | --- |
| Who may be sent | Only what `select` may propose too. A name that rests on a translation or a suggestion alone is never sent |
| What the translation says | Which names are in the episode, and never how one is spelled. If it has the spelling of another source for the same name, the one that holds for the dub is sent. Without a translation no name is sent, and there is no second hearing |
| Parts | A part of a longer name that stands alone, such as a first name, is sent alone, from three letters on. The whole name goes first |
| Accepted forms | A form that a source accepts is sent as it stands in the translation: `Quill` and not `Quillon` |
| Other episodes | `others` brings no name into this episode. A single word that any of them writes small is not sent. A longer name is, also if one of its words is an ordinary one: `Mira Vale` stays when another episode has `vale`. The order is that of the whole show. They have to be translations. Captions of the dub never go in, because they are what a result is measured by |
| Signs | A name that is only on a sign counts too |
| Capitals | Every word needs its capital. A single word that a translation also writes small, such as `Hope`, is not sent. It is given in `common` |
| Hyphens | Count as spaces here, so `Orrin-san` has `Orrin` |

**Limits:** a name on two subtitle lines is not found as one, and neither is a name that the translation writes in a way no source knows. A word that no given translation writes small is taken for the name. For `select`, a name that is wrong in a new way is not a doubt, because only known mishearings are. If it has a capital, it is listed as unknown. A name that only ever starts a sentence is not listed, and a form of address such as `Orin-san` is not taken apart.

Store structured records in SQLite and large immutable assets in an application-managed store. Commit durable asset bytes before making a record reachable. Repair orphaned files conservatively. Persist human intent independently of cache cleanup.

## Planning and scheduling

See the [episode planning contract](PLANNER.md) for revision identities, recovery precedence and executable examples.

Derive a read-only plan from the requested action, revision evidence and observed destination. Return the reason, work needed, expected cost, viewer-visible result and score eligibility independently. Treat unknown origin as unknown. Fresh scoring needs a successful run on the requested sources even when the bytes happen to match.

Deduplicate requests by item, performance, action and desired revision. Record a monotonic publication generation. A worker finishing late may retain useful evidence but cannot replace a newer result. Limit concurrency by stage, explicit maxima, VRAM, storage, provider capacity and playback. Prefer manual and newly arriving work, consider missing tracks and viewing, then age work to avoid starvation. Support reordering. Default to active processing after activation, honor quiet windows and reduce contention during streaming, especially transcoding. Use conservative limits if telemetry is missing.

Checkpoint transcription chunks and repair batches. Pause at a safe boundary. Cancellation must fence old workers and protect an in-flight delivery. Resume only compatible checkpoints. Use estimates and reservations per episode, day and month across providers. Hold unpriced paid work when a cap cannot be honored. Reconcile unknown charges before retry. Continue independent jobs. A fallback must satisfy consent, approved provider order, budget and quality requirements.

### Quiet windows and playback signals (C60 and C63)

For each competing stage, evaluate the following rules in order before admitting work and at safe checkpoints.
Keep the queue and checkpoints intact. Never interrupt a publication or release a reservation by guessing that work stopped.

1. Respect pauses, consent, budget, capacity and resource limits first. Priority cannot bypass them.
2. During an explicit processing quiet window, defer even a new episode. Use the configured local time zone,
   including the start and excluding the end. A window crossing midnight continues into the next day.
   Notification quiet hours are independent.
3. With no player integration, use only the quiet window and normal configured limits. Do not infer activity
   from a process name or poll for players. With integration enabled, use fresh aggregate playback and
   transcoding counts. Any transcode takes precedence over direct play. Treat stale, unavailable or
   inconsistent readings as unknown and display that state.
4. Apply the table to stages that compete for playback resources. Other work remains eligible under steps 1 and 2.
   A single slot means one competing stage across the instance, including work already running.

| Playback signal | Ordinary queue | Newly arrived high-priority episode |
|---|---|---|
| Not configured or fresh idle | Normal limits | Normal limits |
| Unknown | At most one slot | At most one slot |
| Direct play only | Defer | Use one free slot and record `new_episode_during_playback` |
| Transcoding | Defer | Defer |

Show the decision and reason on the job. Log a priority exception once per admission with the internal job ID,
stage, time and aggregate playback state. Omit player identities, titles and paths. Reevaluate when a window,
signal or available capacity changes. Age deferred work when normal admission resumes.

## Speech and text

Choose a measured model for the hardware with an advanced override. A remote speech or text service is admitted only under the [provider contract](PROVIDERS.md): word times or a registered aligner, a declared price, recorded consent, a reserved and reconciled cost, and no silent fallback. Record the actual prompt dispatched. Start with one primary pass. Combine detected speech, confidence, gaps, abrupt endings, disagreement and translation cues. Retry only supported spans with bounded additional work. Compare channel selection, normalization and isolation to untreated audio before admission. Models can evaluate candidates, flag conflicts, repair supported wording and request another listen. Never grant a language model authority to invent dialogue.

Render after repair. Persist speech time separately from screen time. Generate distinct output identities per performance, language and format. Preserve earlier bytes for comparison. The publisher owns writes. Neither the editor nor a worker can publish through a separate path.

`captionarr/render.py` (C23) is that step. It takes the heard words, with the readings that the repair step chose, and keeps the numbers and times of the transcript words that each piece of text stands for. It groups the text into cues in one pass, times them in one pass and returns the ASS bytes. It writes nothing. `render.revision(layout, duration=duration)` names the renderer, its break weights and the layout, and is the `render` stage of an export revision. Dialogue, signs and validation use the same last whole hundredth of the picture. The revision includes that limit only when the old calculation gave a different result. Those files render again from stored words. Other files keep their previous revision and can still be restored. A recognizer can split a word, such as "five" and "-star". It stores the second piece without a leading space, and `recognition.joined` finds it. Such pieces are shown as one word, up to the width of a line and seven seconds. Another width gives other cues from the same words and speech times. The cue-to-word map comes back with every cue; storing it follows when the editor needs it.

### Signs and lyrics

`captionarr/signs.py` (C36) shows the signs and lyrics of a translated track as plain text at the top, by [decision 0009](decisions/0009-presentation-priority.md). **It is off by default** until real episodes were measured (#195). The [episode demo](../tools/demonstrate_episode.py) turns it on with `--signs`.

- **Which track.** `captions.translated` gives the English text tracks inside the video that the comparison with the speech called different. One without a language is not used, and neither are pictures or files beside the video. `choose` takes the track with the most signs and lyrics, and never mixes two. If a track cannot be read again, the step stops and the installed file stays.
- **Which lines.** `read` takes a track as FFmpeg writes it. A style named for songs, such as "OP", a music note or marked syllables mean a lyric. After that a style named for signs or an exact place means a sign, but a place says nothing if at least half of the texts have one. A line that is only at the top can be dialogue, so it is counted as doubtful and not shown. Romaji and Japanese lines, drawings and the single letters of typeset text are left out and counted. Copies of a sign, for its shadow or each frame, become one if each copy is marked as a sign itself. A copy without a mark counts as dialogue.
- **Where.** `place` has four rows of 42 characters at the top, and dialogue keeps two lines at the bottom, so they cannot meet. Signs go first, then lyrics. A line takes the highest rows that are free for its whole time. If there are none it loses time at one end, but keeps at least a second. Otherwise it is left out. A line that begins or ends outside the picture is cut there. Every such change is returned with its reason, and one line can have several.
- **Lyrics that were heard.** If at least half the words of a lyric are in the dialogue at that moment, in order, only the dialogue is shown.
- **What is stored.** `keep` adds what was read to `sign_set`, with the number of lines that were not taken, by reason. A row never changes and belongs to one source. The lines are part of the `render` stage of the revision, so new signs render the file again without listening, and a video without signs keeps its file.
- **The check.** `validation.check` gets the number of the row as `top`, places the lines again and compares the whole file. The playback check draws dialogue and signs apart, so that neither hides that the other is missing.
- **The file.** `ass` adds two styles and the new events on a second layer, in order of time. The dialogue lines stay byte for byte the same, and without signs so does the whole file.
- **Without a translation** there is nothing at the top. **SRT** has no place for a second text, so it holds dialogue only, and the check refuses an SRT with signs.

**Limits.** The words that decide on a style are a guess from common names and are not measured on real tracks. A sign without any of these marks is taken for dialogue of the translation. The demo prints how many lines were, as `as_dialogue`. An episode that already has captions of its dub is skipped as before, so it gets no signs either.

### Before offering ASS to the publisher (C24)

Call `validation.check` with the selected track, finished transcript and repair IDs, layout, voices, picture duration, candidate bytes and a fresh planner decision for that revision. Only a render plan can advance. An interrupted write goes through reconciliation and a missing restorable export through restore. A hold leaves the destination and recovery evidence intact. Show the planner’s visibility separately so an incompatible or unknown file is never offered as a verified fallback.

The check compares stored performance and timing, reproduces the ASS and checks ordered word coverage and display spans. Equal bytes already show that every cue is where the renderer puts it, which may be a little after a short word. Sound that starts before the picture or ends after it is normal, up to 7.6 seconds in 30 files, so single words out there are no reason to stop. More than one in 50 wholly outside the picture is. That share is a choice and not calibrated. Independently, every timed word must fit the recording that produced the transcript. Use its picture offset and final packet mark, allowing the same end tolerance as decoded speech (`speech.GAP`). A violation follows bounded sync recovery even for one word. Terms that no chooser settled and words longer than the renderer’s longest cue give optional review locations. A repeated phrase alone proves nothing about the speech. Supply the completed speech assessment as a tuple of significant findings (`coverage`, `repetition`, `hallucination`, `sync`) or an empty tuple when clear. These are evidence from the caller. Byte agreement cannot detect missing speech in the transcript.

The coordinator carries the recovery count for the whole job across restarts and changed findings. Allow one targeted repair, then hold persistent failures for manual repair. Reassess from scratch after repair. A publish decision permits submitting those exact bytes to the sole writer, which must still check ownership, generation and installed bytes. No change to storage or recovery transactions.

### Optional SRT and an embedded video (C25)

`formats.srt(cues)` turns the same validated cue sequence into plain-text SRT: UTF-8 without BOM, LF only, numbered blocks, `HH:MM:SS,mmm` from the cue centiseconds (times ten), cue text written exactly as recognized (two voices stay two lines), no ASS override markup. Known limit: SRT has no standard escape; a spoken line that literally looks like markup (e.g. `<i>`) may be treated as a tag by some players. Escaping entities would damage ordinary text such as `R&B` because many players and FFmpeg do not decode them, so the text is left as it is. `validation.check(..., format="ass"|"srt")` recomputes the chosen format byte-for-byte from the validated cues, words, readings and layout; wrong bytes, wrong format or control characters hold `invalid_output`, an unknown format holds `invalid_format`. **Presentation losses:** SRT carries text and display times only — no font, position, colours or override tags; line breaks follow the same layout and players style it themselves. A separate SRT is published through the ordinary sidecar path (`.srt`).

`embed.build(source, ass_data)` runs FFmpeg once with `-c copy -fflags +bitexact` (the same input gives the same bytes) into a temporary Matroska file outside the destination folder: video and audio streams are copied without re-encoding, data streams are dropped (`-map -0:d`, so an MP4's chapter data stream does not break Matroska muxing and chapters are kept as chapter metadata), and one ASS subtitle stream is added (language and Captionarr title, not default). All existing subtitle streams are kept as well, so a player may need the added track selected; an existing subtitle codec Matroska cannot copy (for example `mov_text` in an MP4) is held with a clear reason before muxing. It reopens the result and refuses unless the video/audio codec lists match the source, the subtitle count is exactly one more, the added stream is ASS with the requested language/title and default 0, the decoded dialogue lines equal the validated ASS events, and the picture decodes. Every step has the time limit of a [look](#which-videos-of-a-library) and raises `too_slow`. Decoding the picture depends on the length and the processor, so it gets ten times the length of the video on top. The temporary folder is `workspace=` or `CAPTIONARR_EMBED_WORKSPACE`, falling back to the system temporary folder; free space is checked there and at the destination before building. The source video is opened read-only and must be the source of `track`, the one `validation.check` accepted the subtitle for, before the build and again after it (the same sound in another source can start at another time); that track must carry the job's recording; the source and its path are stored on the delivery (`source_ref`, `source_path`) and checked again at that path right before the swap and during recovery, so another copy of the video neither excuses nor blocks it, and a replaced source, a new sighting at the path, or a change while staging preserves the prior delivery and refuses the publish. `embed.embed(...)` refuses a non-`.mkv` destination and a destination equal to the source (path or same file), then hands the temporary file to `publish.publish(source=...)` — the same claim, reservation, ownership, staging (`O_EXCL` marker in the destination folder, streamed digest copy, swap, verification, recovery) as subtitles. `.mkv` is accepted only with `source=`, `.ass`/`.srt` only with `data=`. An unrelated file already at the destination is refused untouched; a failed build, stage, swap or source-recheck preserves the prior verified delivery and its bytes; temporary files are removed either way. The `delivery` row records the digests of all 1 MiB blocks of the file. A half-written staged copy is removed only when every byte of it is proven ours: a retry compares it with the video built again, and recovery, which has only the digests, needs whole blocks. Anything else at that path is preserved and marked `unresolved`. A killed process often stops inside a block; the next publication of the same bytes to that destination then proves and removes the leftover. If the subtitle has changed by then, it stays. The deterministic build makes a same-attempt retry after an interruption match the pending digest. The embedded video is a separate output, never a replacement for the source video, and its bytes are not kept in `export_copy` — rebuild from the source and validated subtitle if it is lost; `restore_from` is refused for it. **No video is read while the database is locked**, because every other worker waits 10 seconds at most and reading one can take longer. The publisher reads files over 1 MiB before the transaction and compares only device, inode, size and modification time inside it. A video that changed in between decides nothing: the attempt fails like an unreadable file, and a retry or recovery reads it again. **Migration:** step 8 adds `source_ref`, `source_path` and `source_blocks` to `delivery` (rolled back by dropping the columns).

### One episode from import to playback (C26)

[`tools/demonstrate_episode.py`](../tools/demonstrate_episode.py) joins the parts above on a copy of one video: observe, select the dub, look for existing captions, plan, listen, repair, render, check, publish, and draw the installed subtitle with libass. It does what `planner.explain` says and asks again until the answer is `skip`. Every step prints one line with numbers of the database and fixed words, never a title, path or text. It is a demonstration, and the coordinator of M4 is not bound to it. [Its test](../tests/test_demonstrate_episode.py) goes the same way with tones and a stand-in for the speech model.

Two connections were missing and are now part of the package. `exports.published` gives the planner the last verified delivery at a path. `speech.known` tells whether the words are already there, without decoding.

| Case | What happens |
| --- | --- |
| Again | The stored speech answers, no sound is decoded and no file is written |
| Another layout | The stored words are rendered again |
| Lost subtitle | The saved bytes are restored |
| A new cut, and the work fails | The old files stay in place, are reported as `incompatible` and `revision_changed`, and never count as the new build |
| Captions of the dub inside the video | It stops before the full speech pass |

The [episode demo](../tools/demonstrate_episode.py) uses the average frame rate that [observation](../captionarr/observe.py) reads from the picture stream. If the rate is missing or invalid, the layout falls back to 24000/1001 fps. An explicit layout passed to `run` takes precedence. The same layout determines the render revision, cue timing and validation. Changing it can trigger a new render while reusing the stored words.

The option `--names` hears the episode once more with a list of names and passes the [doubts of that hearing](#a-second-hearing-with-names) to repair. With `--glossary` the names come from a glossary file and the personal choices instead, [chosen by the translation](#which-names-are-in-an-episode). `--others` takes the translations of the show's other episodes as subtitle files. Each known mishearing that the [name selector](../captionarr/names.py) finds in the words is left open and listed for review. It changes no word, because it says that a word can be wrong and not that it is wrong here. Where the second hearing doubts the same word, only that doubt counts. One step still needs connecting. The demo passes `findings=()` to `validation.check` without assessing the speech (C32). A verified subtitle can therefore still omit speech that the recogniser missed.

## The web interface (C40)

[Decision 0013](decisions/0013-web-interface.md) chose FastAPI and Svelte. There are four pages to look at, dashboard, library, review and appearance, and one to sign out. Nothing in the library can be changed yet. [`captionarr/views.py`](../captionarr/views.py) says what may be known about the store, needs no package and cannot write. [`captionarr/web.py`](../captionarr/web.py) serves that. Its [login](#administrator-access-c42) is not reviewed yet, so it serves only the library that [`captionarr/demo.py`](../captionarr/demo.py) makes up, on this computer only:

```sh
pip install -r requirements-web.txt
(cd web && npm ci && npm run build)
python3 -m captionarr.web
```

Node.js 22.12 or newer is needed for the second line only. Without it the addresses work and `/` says what is missing.

| Address | What it answers |
| --- | --- |
| `/api/v1/jobs` | Pieces of work, newest first. `before` continues a long list |
| `/api/v1/library` | Every episode: `working`, `attention`, `waiting` or `idle`, whether a subtitle was verified, and how many places are open. `after` continues |
| `/api/v1/review` | Failed work that was not asked for again, and the places that [the check](#before-offering-ass-to-the-publisher-c24) marks |
| `/api/v1/events` | Every change of a job once, as server-sent events |
| `/api/v1/themes` | The themes, their creators and licences |
| `/api/v1/access` | `setup`, `sign_in` or `in`, and the key for changes. `POST` to `/setup` or `/session` lets a person in, `DELETE` of `/session` or `/sessions` signs out |
| `/api/v1/openapi.json` | The description of all of these |

- **From a list to the changes.** Every list names its `last_event`. A page asks for `events?after=` that number and misses nothing in between. After a lost connection the browser sends the last number it saw. A change carries the job as it is now, so a page that replaces the job by its number never shows one twice.
- **`reset`** is sent when that number is newer than the store, as after a restored backup, or more than 1,000 behind. The page then reads the lists again.
- **What never goes out:** a path, a worker's name, the words of an episode apart from a place to review, or the text of an error. A reason that is not one plain word becomes `other`.
- **Titles and words come from files.** They go out unchanged as JSON, and the pages show them as text.
- **The pages** are in [`web/`](../web/src/App.svelte). This is how they looked on 26 December 2026, with made-up data: [dashboard](images/web/dashboard.png), [library](images/web/library.png), [review](images/web/review.png), [appearance](images/web/appearance.png) and [phone](images/web/phone.png). They keep every job by its number, take changes from the events, and say when the connection is lost. They load nothing from another site, and the headers forbid it.
- **Themes.** [`captionarr/themes.py`](../captionarr/themes.py) reads the `colors.toml` of [Omarchy](https://omarchy.org) and takes colours only. Text, states and edges are moved towards white or black where their contrast is below AA, so no theme can make a page unreadable. [`captionarr/palettes`](../captionarr/palettes/index.toml) holds the ones that come along, with the colours, the name and the licence of each creator. The choice, one for dark and one for light, stays in the browser. Adding a file of one's own through a page has to wait for the login.

## Administrator access (C42)

[Decision 0014](decisions/0014-administrator-access.md) says who may open Captionarr. [`captionarr/access.py`](../captionarr/access.py) holds the setup code, the password and the sessions in `access.db`, beside `state.db` and outside every backup. The interface asks for it. What is done with it goes into `record.db` first ([`captionarr/record.py`](../captionarr/record.py)).

- `invite` and `set_up` make the one administrator. `sign_in` gives the secret of a session, and `check` says whether one is still good.
- `prove` takes the password once more before a sensitive change, and `may_change` looks at the key that has to come along with any change.
- **Every address needs a session** except those in `OPEN` in [`captionarr/web.py`](../captionarr/web.py): the empty page with its files, and the three ways in. A new address is closed from the start. The page itself holds nothing about the library; it asks for that after signing in.
- **Which library.** Without an option `captionarr.web` makes one up. `--state` opens a real one read-only, and only if it has the same version. It never makes or upgrades one.
- **From where.** `127.0.0.1`, or also the `https://` name in `--address`, which a proxy has to pass on as `Host`. Headers such as `X-Forwarded-For` are never believed. With `https` the cookie is called `__Host-captionarr` and is `Secure`.
- A change needs the session, the `Origin` of the page and the key. What was typed never comes back in an answer, also not when it could not be read.
- Opening a page, coming back to it and any change are a use of the session. Reading the lists again is none. An open page is told when its session ends, and it then forgets what it showed.
- **Sending something out** has to go through `Sharing.sending(share)` before each connection, a repeated one included. Without a permission it raises `Refused("permission")` and nothing is connected. A service is added to `KNOWN` in [`captionarr/sharing.py`](../captionarr/sharing.py); the list is empty today. `/api/v1/sharing` shows and changes the permissions, and `/api/v1/record` shows the record.
- A refusal is `Refused` with one of a few fixed words and, if it helps, the seconds to wait. It never holds what was typed.

## Commit, interruption and restore

1. Check the active generation, destination ownership, observed prior digest, free space, validation and explicit approval when editing. Hold on conflicts. A missing verified export may be restored only when compatible and ownership is known.
2. Stage and verify bytes on the destination filesystem. Record a recoverable intent with previous and desired digests. Protect linked media. Embed only into a new, explicitly selected file.
3. Recheck the generation under the publication lock. Replace atomically, verify installed bytes and persist the outcome. Refresh players separately. Keep pending evidence until reconciliation succeeds.
4. On restart compare observed bytes with both digests. Finalize confirmed new bytes, resume safely from the prior state, or preserve unexpected content and ask. Never infer success from file existence. Never erase pending recovery during reset. Remove a half-written staged copy only when it is the beginning of the saved text; keep and report anything else at that name.

## Installation and retention

Model management covers fit, download, verification, pins, local import and removal. Docker Compose and Unraid get tested paths, with guides for TrueNAS, Synology and generic Docker. The host replaces containers. Announce updates, outline compatibility and obsolete stages, snapshot before migration, verify and explain rollback. Regeneration is selective, with opt-in automation for validated low-risk changes.

Keep original words, personal edits, important revisions, current and rollback exports and unresolved evidence. Expire temporary audio, disposable caches and superseded intermediates using configurable quotas. Expose projected recovery and reclaimed space. Verify scheduled backups of a consistent database and the referenced assets, settings, glossaries and edits. Preview restores in isolation. External backup destinations require explicit configuration.

## Renamed sidecars

A library manager often renames a video and its subtitle together. The publisher treats a file at a new place as its own only if its bytes equal the last verified delivery somewhere else for the same item, and that file is gone from there. The recording may differ, because a better release often brings a new name and new audio at once. It must also be newer than our last delivery of the same recording at this place, so an older text never comes back as the current one. It may then be replaced like any other owned sidecar. An edited file, a copy whose original is still in place, the text of another item, and an old place that cannot be read all stay refused.

`exports.inspect` follows the same rename, and asks one thing more: the video must be gone from its old place too. A file with our text under another name, while the video stayed, is somebody's copy. A renamed subtitle is then `skip`, or `restore` if it was lost after the rename, under the rules of the next section.

## Missing sidecars (C15)

After recording the current video, use `exports.revision(store, video, position, stages)` as the render job's
`desired_revision`. The key includes the earliest sighting ID for the current path and source, audio stream position and all four planner stages.
It contains no path or subtitle bytes. The same source returning to the same path after an outage keeps its
key. A copy elsewhere cannot authorize a write for an absent or replaced source at this path.
A job must always name the video that is there now. The delivered subtitle may have been made for an earlier
one: it still counts when all four stages are equal and `Store.fits` calls the two audio streams the same, for
example after a smaller encode or a changed language tag. This is the rule of `planner.explain`, so both give the
same answer, and the publisher checks it again before it records a restore.
On `revision_changed`, refresh the observation and ask `planner.explain` which work can be reused.
A hold alone never requests a new decode.
A reset must change the transcript ID and supersede the render lane. Clearing disposable
caches leaves the key unchanged.

For an ensure request call `exports.inspect(store, destination, key)` before enqueuing work. This read-only
check returns a planner decision, never a transcript or a score pair. Skip an intact current file. Hold on
outside edits, unknown ownership, uncertain publication, incompatible evidence or missing private bytes.
Resolve interrupted publications through `publish.recover` first.
A newer verified delivery settles older conflicts. After an interrupted restore leaves an unresolved marker,
retry with a new reservation only when the destination is still absent and the interrupted intent had no
prior file and matches the verified digest, revision and action. Keep the marker and history for inspection.
Never use inspection to adopt an outside file.

Only for a restore decision, claim a new job for the current recording, with the original action and that key, and reserve the absolute destination
through `jobs.request_publication`. Call `exports.restore` with that job, worker, attempt and destination.
It checks again, requires the exact last verified digest and delegates all file writes to the publisher.
Finish the job separately. A missing or replaced source blocks installation even on restart. The caller is responsible
for refreshing observations and selecting the intended stream before inspection.

Schema 5 saves private subtitle bytes in `export_copy`, keyed by digest, with each versioned publication intent.
Only verified deliveries authorize reuse. A failed candidate cannot evict a different digest. Copies count toward
private database and backup size, including candidates that never verified. This step does not prune them.
Upgrading does not import files or infer missing copies. Downgrading drops the copy table after the store's
pre-migration backup and preserves delivery history. Restore the backup to recover the saved bytes.

## Backup and restore (C16)

`backup.snapshot(store, destination)` writes a new or empty directory outside the store containing a consistent
`state.db` copy (SQLite's backup API, then `journal_mode=DELETE`), `record.db` if there is one, every regular file under `assets/`, and
`manifest.json` with the schema version, table list, byte sizes and sha256 digests. The database is copied first and
the assets are listed afterwards, so an asset added while the copy runs is included rather than dropped; a symbolic
link in `assets/` is refused. If root makes a copy or restores one, it goes to the owner of the folder around it. Files, directories, the manifest (written under a temporary name and renamed) and the
archive directory are flushed to disk.

`backup.validate(archive)` reads only the archive and writes nothing: manifest format and fields, database and asset
digests and sizes, `PRAGMA integrity_check`, schema/table agreement and compatibility, unique normalised asset paths,
unlisted files and symbolic links. It reports `problems` and `missing` separately.

`backup.apply(archive, target)` validates once and copies only what that validated manifest lists, failing closed if
anything disappears or changes, into a temporary directory that is renamed onto a clean target outside the archive
and outside any active store. A restored copy is left inactive (`RESTORE_PENDING`) and `publish`/`recover` refuse to
touch anything until `backup.activate(target)` is called. **Stop the old installation before calling `activate`**:
from that moment the restored copy may finish or clean up pending deliveries at the real library paths. Personal
spellings are in the database copy. There is no record type for personal edits of captions in the schema yet. Pending delivery markers
stay at their library paths; their state, path and digests are in the restored `delivery` rows.
