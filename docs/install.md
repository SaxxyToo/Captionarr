# Install from source and in a container

How to get a working development installation on a Linux machine, from source or from the local container image,
and how to tell that it works. Nothing here creates a release: no image is published, and there is no service unit
or upgrade path yet; [the roadmap](ROADMAP.md) carries those under C41. This page is the part that exists today.

Every source command and every number below was run on 24 and 25 December 2026, on a Linux host with Python 3.13.5
and FFmpeg 7.1.6. The container section was built and run on 25 December 2026 in a one-shot container with no
network and the model mounted read-only. The two model entries marked **loaded and heard** were fetched, verified,
loaded through `captionarr/whisper.py` and given audio; the third was fetched and verified but not loaded here.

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
{"at": 3.8, "step": "repair", "decisions": 0, "replaced": 0}
{"at": 3.8, "step": "plan", "output": "subtitle", "work": "render", "reason": "new", "visible": "nothing"}
{"at": 3.8, "step": "check", "work": "publish", "reason": "verified", "cues": 1, "review": 0}
{"at": 3.8, "step": "publish", "output": "subtitle", "restored": false}
{"at": 3.8, "step": "plan", "output": "subtitle", "work": "skip", "reason": "current", "visible": "current"}
{"at": 4.1, "step": "playback", "drawn": true, "clean_before": true}
{"at": 4.1, "step": "installed", "output": "subtitle", "current": true, "reason": "current"}
{"at": 4.1, "step": "result", "result": "done"}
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

The `stereo` episode has text tracks, and one of them could already be captions of the dub. The check needs at
least 100 heard words to decide that, and these 20 seconds do not have them. So it stops with `captions_doubtful`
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

The folder given to the tool must be new or from an earlier run of the same episode. For another video, use a
new folder.

## Run in a container

The repository carries a `Dockerfile` with two targets — `cpu` (the default, and the last stage) and `gpu` — and
a `compose.yaml`. No image is published yet, so build it from a clone. No model is in any image: models live in
the `/models` volume, and `provision_model.py` is still the only code that uses the network.

```sh
docker build -t captionarr:cpu .
mkdir -p models config media
python3 -B tools/provision_model.py small --into models
docker compose up -d
docker compose ps
```

The healthcheck runs `python3 -B tools/check_install.py --state /config/state --model /models/$CAPTIONARR_MODEL`,
with `CAPTIONARR_MODEL=small` by default; set it to the model you provisioned. The compose file mounts `./models`
read-only, `./config` writable and `./media` read-only (change these with `CAPTIONARR_MODELS`, `CAPTIONARR_CONFIG`
and `CAPTIONARR_MEDIA`) and sets `network_mode: none`.

There is no long-running application service yet — C40 owns the API and UI — so the container keeps a
`sleep infinity` command alive for the healthcheck and for `docker compose exec`:

```sh
docker compose exec captionarr python3 -B tools/check_install.py --model /models/small --state /config/state
docker compose exec captionarr python3 -m tests.fixtures.episodes.generate /config/episodes
docker compose exec captionarr python3 -B tools/demonstrate_episode.py \
    /config/episodes/no-translation/episode.mkv /config/run --model /models/small
```

The last command ends `done`, exit status 0, on the same made-up episode as step 4. For a GPU machine,
`docker build -t captionarr:gpu --target gpu .` adds `nvidia-cublas-cu12` and `nvidia-cudnn-cu12` (CUDA 12 and
cuDNN 9); whether a GPU image is published is the owner's decision, and the commented lines in `compose.yaml`
show how to select it.

**What leaves the machine: nothing, until a provider is enabled.** The only network step on this page is
`provision_model.py` fetching a model; the container runs with `network_mode: none`, and no telemetry, update
check or remote call exists in the code. A remote speech provider (C61) is a separate, explicit opt-in and is off.

## Where things live

| Path | Holds | Written to? |
| --- | --- | --- |
| `models/<name>/` | what the publisher served, unchanged | only by `provision_model.py`, once, in full |
| `models/<name>.json` | the record: repo, commit, digest, each file's size and hash | only by the provisioner |
| `state/` | the database, the cache and the spending ledger | yes, throughout a run |
| the media folder | the episodes being read | never; media is opened for reading |

## Not here yet

A published image, an Unraid template, releases and an upgrade path are still C41's work. Two decisions remain the
owner's: which models an installation offers by default, and whether a GPU image is published at all. Nothing on
this page depends on either. The CPU image above was built and run on a host with Docker 29.10.2; the GPU target
is not run here, because that host has no GPU.
