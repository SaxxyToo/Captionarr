# Install from source

How to get a working development installation on a Linux machine, and how to tell that it works. Nothing here
creates a release: there is no image, no service unit and no upgrade path yet, and [the roadmap](ROADMAP.md)
carries those under C41. This page is the part that exists today.

Every command and every number below was run on 24 and 25 December 2026, on a Linux host with Python 3.13.5 and
FFmpeg 7.1.6. The two model entries marked **loaded and heard** were fetched, verified, loaded through
`captionarr/whisper.py` and given audio; the third was fetched and verified but not loaded here.

## What has to be there

| Thing | Why | Checked by |
| --- | --- | --- |
| Python 3.11 or later | the package uses `strict=` and `hashlib.file_digest` | `python3 --version` |
| `ffmpeg` and `ffprobe` | the episode suite and every audio decode | `tools/check_install.py` |
| `requirements-speech.txt` | speech recognition only; everything else is the standard library | `tools/check_install.py` |
| a model folder | `captionarr/whisper.py` reads a local folder and never downloads | `tools/check_install.py` |

A model is optional for everything except speech: the store, the repair replay, the layout, the exports and the
publication all run without one.

## 1. The programs

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r requirements-speech.txt      # faster-whisper and ctranslate2 (MIT), tokenizers (Apache 2.0)
```

On an NVIDIA card, `requirements-speech.txt` names what CTranslate2 also needs — the CUDA 12 cuBLAS and cuDNN
libraries — and that they have to be findable. A machine without a card needs nothing extra: the CPU path uses
`int8_float32`.

## 2. A model

`provision_model.py` is the only code in this project that opens a network connection, and it does so only when
a model is named. It fetches at a **pinned commit**, checks every file against the **size and SHA-256 in the
catalogue**, writes only files the library reads, and puts the record of the fetch beside the folder as
`<name>.json`. Nothing half-built becomes the model: files land in a folder beside the target and move into
place once every one of them has been proven.

```sh
python3 -B tools/provision_model.py --list
python3 -B tools/provision_model.py small --into models
```

| Name | Size | Files | Source | Licence | Loaded here |
| --- | ---: | ---: | --- | --- | --- |
| `small` | 464 MiB | 4 | `Systran/faster-whisper-small` | MIT, as Whisper is | **yes, and heard** |
| `large-v3-turbo` | 1.5 GiB | 5 | `dropbox-dash/faster-whisper-large-v3-turbo` | MIT | **yes, and heard** |
| `large-v3` | 2.9 GiB | 5 | `Systran/faster-whisper-large-v3` | MIT, as Whisper is | fetched and verified, not loaded here |

Two notes on that table, both from mistakes worth keeping:

- **`large-v3` needs five files, not three.** It serves `vocabulary.json` and `preprocessor_config.json` and has
  no `vocabulary.txt`; without the first the library cannot build a tokenizer, and without the second it reads
  80 mel bands where the model wants 128. `small` is the other way round: it has `vocabulary.txt` and needs no
  `preprocessor_config.json`. A test pins both lists so neither can be trimmed back.
- **Turbo is not a Systran repository.** `faster_whisper/utils.py` names
  `mobiuslabsgmbh/faster-whisper-large-v3-turbo` for `large-v3-turbo` and `turbo`, and that address now leads to
  `dropbox-dash/faster-whisper-large-v3-turbo`. `Systran/faster-whisper-large-v3-turbo` answers 401 and is not
  used. Whether an installation offers turbo by default is the owner's decision, not this page's.

```console
$ python3 -B tools/provision_model.py small --into state/models
8d64e4da7ad18a60c68a4616ddc7c5ffb3ea4a405ed2c003a2222016952db2c9
$ python3 -B tools/provision_model.py --check small --into state/models
8d64e4da7ad18a60c68a4616ddc7c5ffb3ea4a405ed2c003a2222016952db2c9
```

The digest is computed the way `captionarr/whisper.py` computes it — the names and bytes of the files, sorted,
never the location — so both sides say the same thing. That is checked rather than asserted: with the folder in
place, `whisper.Whisper(folder).request().revision` begins `8d64e4da…` for `small` and `3745925472e9…` for
`large-v3-turbo`, exactly the digests the provisioner printed. A test compares the two functions directly.

**After this step nothing in the project goes to the network.** `whisper.py` loads with `local_files_only`, and a
missing file is an error before anything is loaded rather than a quiet download.

A failed fetch says which file and why — a wrong length, a wrong digest, an HTTP status — and leaves nothing
behind, so the same command run again is the remedy rather than being refused as "already there". With `--force`,
the old model and its record stay until the new ones are in place, and come back if that fails.

## 3. Say whether it works

```console
$ python3 -B tools/check_install.py --model models/small --state state
ok  ffprobe and ffmpeg are on the path
ok  a model of 464 MiB, all 4 files there
ok  faster-whisper, ctranslate2 and tokenizers are installed
ok  the state folder can be written
```

The exit status is 0 when every line says `ok` and 1 when any says `missing`, which is what a container health
check reads. It loads no model and hashes nothing: it answers "is it there", not "is it any good".

Which files a model needs comes from the record beside its folder, with their sizes, or else from the catalogue
if the folder has a name from there. For any other folder the line says that only three files were looked at.

| Line | What it means | What to do |
| --- | --- | --- |
| `missing: ffmpeg` | a program is not on `PATH` | install FFmpeg, or fix `PATH` |
| `the model has no tokenizer.json` | not a model folder the library accepts | provision it again, or point `--model` at the right folder |
| `the model's model.bin has … bytes where its record says …` | the file was changed or cut short | provision it again with `--force` |
| `the record of … cannot be read` | the file `<name>.json` beside the folder is damaged | provision it again with `--force` |
| `the model's model.bin is empty` | a download that did not finish | provision it again with the same name |
| `faster_whisper is not installed` | a model was asked for, so speech is expected | `python3 -m pip install -r requirements-speech.txt` |
| `the state folder cannot be written` | a run could not keep anything | give the folder to the user that runs Captionarr |

The library line appears only when a model is named. An installation without speech is a valid installation and
should not be told it is broken.

## 4. Prove the whole thing runs

The checks above say the parts are there. This says they work together: one made-up episode, through the whole
pipeline, with the model just fetched. The episode without a translation track goes the whole way and publishes
a subtitle:

```sh
python3 -m tests.fixtures.episodes.generate /tmp/episodes
python3 -B tools/demonstrate_episode.py /tmp/episodes/no-translation/episode.mkv /tmp/run --model models/small
```

```console
{"at": 0.2, "step": "observe", "source": 1, "audio": 1, "seconds": 20}
{"at": 0.2, "step": "select", "kinds": ["dub"], "outputs": 1, "question": null}
{"at": 0.3, "step": "captions", "verdicts": [], "result": "process", "reason": "no_captions"}
{"at": 0.9, "step": "plan", "output": "subtitle", "work": "decode", "reason": "new", "visible": "nothing"}
{"at": 3.8, "step": "speech", "transcript": 1, "words": 15}
{"at": 3.8, "step": "plan", "output": "subtitle", "work": "correct", "reason": "new", "visible": "nothing"}
{"at": 3.8, "step": "repair", "decisions": 0}
{"at": 3.8, "step": "plan", "output": "subtitle", "work": "render", "reason": "new", "visible": "nothing"}
{"at": 3.8, "step": "check", "work": "publish", "reason": "verified", "cues": 1, "review": 0}
{"at": 3.8, "step": "publish", "output": "subtitle", "restored": false}
{"at": 3.8, "step": "plan", "output": "subtitle", "work": "skip", "reason": "current", "visible": "current"}
{"at": 4.0, "step": "playback", "drawn": true, "clean_before": true}
{"at": 4.0, "step": "installed", "output": "subtitle", "current": true, "reason": "current"}
{"at": 4.0, "step": "result", "result": "done"}
```

The exit status is 0 (the tool returns 0 only when the result is `done`). On this host the run takes about four
seconds, including loading the model. It proves the wiring: the state folder is created and migrated, the audio
track is seen and selected, the sound is decoded and heard by a real model, the check accepts the output, the
subtitle is published, and playback draws it.

**The published subtitle's text is invented.** The made-up episodes encode each word as a tone, so there is no
speech to hear; the recogniser still returns a card of words over the tones (one card, 15 words in this run).
For this step that is fine — it shows the pipeline runs end to end — but the words mean nothing. It is also a
clean example of the invented text that holds and detection are meant to catch later; nothing in the project
stops it today.

The `stereo` episode behaves differently, and not because of the tones. It has **two text tracks**, so the
captions check cannot decide whether one of them already holds captions of the dub; it stops with `captions_doubtful`
and exit status 1:

```console
$ python3 -B tools/demonstrate_episode.py /tmp/episodes/stereo/episode.mkv /tmp/run-stereo --model models/small
{"at": 0.2, "step": "observe", "source": 1, "audio": 2, "seconds": 20}
{"at": 0.2, "step": "select", "kinds": ["other_language", "dub"], "outputs": 1, "question": null}
{"at": 3.6, "step": "captions", "verdicts": ["doubtful", "doubtful"], "result": "ask", "reason": "captions_doubtful"}
{"at": 3.6, "step": "held", "reason": "captions_doubtful"}
{"at": 3.6, "step": "installed", "output": "subtitle", "current": false, "reason": "nothing"}
{"at": 3.6, "step": "result", "result": "captions_doubtful"}
$ echo $?
1
```

That is the check refusing to guess, not an install failure; the same answer stays visible if a script reads the
exit status.

The folder given to the tool must be new or from an earlier run of the same episode. A second try with another
video, or a fresh start, needs its own folder.

## Where things live

| Path | Holds | Written to? |
| --- | --- | --- |
| `models/<name>/` | what the publisher served, unchanged | only by `provision_model.py`, once, in full |
| `models/<name>.json` | the record: repo, commit, digest, each file's size and hash | only by the provisioner |
| `state/` | the database, the cache and the spending ledger | yes, throughout a run |
| the media folder | the episodes being read | never; media is opened for reading |

## Not here yet

An image, a compose file and an Unraid template are C41's next slice, and two owner decisions come first: which
models an installation offers by default, and whether a GPU image is published at all. Nothing on this page
depends on either. The host this page was written on has no container runtime, so an image written there could
not have been built or run — which is why there is not one.
