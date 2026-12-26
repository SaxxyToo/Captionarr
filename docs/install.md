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
python3 -B tools/provision_model.py large-v3-turbo --into models
```

| Name | Size | Files | Source | Licence | Loaded here |
| --- | ---: | ---: | --- | --- | --- |
| `large-v3-turbo` | 1.5 GiB | 5 | `dropbox-dash/faster-whisper-large-v3-turbo` | MIT | **yes, and heard — the default** |
| `small` | 464 MiB | 4 | `Systran/faster-whisper-small` | MIT, as Whisper is | **yes, and heard — offered as a choice** |
| `large-v3` | 2.9 GiB | 5 | `Systran/faster-whisper-large-v3` | MIT, as Whisper is | fetched and verified, not loaded here — offered as a choice |

Two notes on that table, both from mistakes worth keeping:

- **`large-v3` needs five files, not three.** It serves `vocabulary.json` and `preprocessor_config.json` and has
  no `vocabulary.txt`; without the first the library cannot build a tokenizer, and without the second it reads
  80 mel bands where the model wants 128. `small` is the other way round: it has `vocabulary.txt` and needs no
  `preprocessor_config.json`. A test pins both lists so neither can be trimmed back.
- **Turbo is not a Systran repository.** `faster_whisper/utils.py` names
  `mobiuslabsgmbh/faster-whisper-large-v3-turbo` for `large-v3-turbo` and `turbo`, and that address now leads to
  `dropbox-dash/faster-whisper-large-v3-turbo`. `Systran/faster-whisper-large-v3-turbo` answers 401 and is not
  used.

The owner's decisions of 25 December: **`large-v3-turbo` is the default model**, `small` and `large-v3` are
offered as a choice, and nothing is fetched until the user names a model.

```console
$ python3 -B tools/provision_model.py large-v3-turbo --into state/models
3745925472e9eda37ed5cdfc6779b8ed9fe1d95f1508354612eae61120c759d1
$ python3 -B tools/provision_model.py --check large-v3-turbo --into state/models
3745925472e9eda37ed5cdfc6779b8ed9fe1d95f1508354612eae61120c759d1
```

The digest is computed the way `captionarr/whisper.py` computes it — the names and bytes of the files, sorted,
never the location — so both sides say the same thing. That is checked rather than asserted: with the folder in
place, `whisper.Whisper(folder).request().revision` begins `3745925472e9…` for `large-v3-turbo` and `8d64e4da…`
for `small`, exactly the digests the provisioner printed. A test compares the two functions directly.

**After this step nothing in the project goes to the network.** `whisper.py` loads with `local_files_only`, and a
missing file is an error before anything is loaded rather than a quiet download.

A failed fetch says which file and why — a wrong length, a wrong digest, an HTTP status — and leaves nothing
behind, so the same command run again is the remedy rather than being refused as "already there". With `--force`,
the old model and its record stay until the new ones are in place, and come back if that fails.

## 3. Say whether it works

```console
$ python3 -B tools/check_install.py --model models/large-v3-turbo --state state
ok  ffprobe and ffmpeg are on the path
ok  a model of 1547 MiB, all 5 files there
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
| `a file cannot be used: record.db: …` | the record or the login is damaged, and nothing sensitive is done without them | move the named file away; without `access.db` the login has to be set up again |
| `the state folder cannot be written` | a run could not keep anything | give the folder to the user that runs Captionarr |

The library line appears only when a model is named. An installation without speech is a valid installation and
should not be told it is broken.

## 4. Prove the whole thing runs

The checks above say the parts are there. This says they work together: one made-up episode, through the whole
pipeline, with the model just fetched. The episode without a translation track goes the whole way and publishes
a subtitle:

```sh
python3 -m tests.fixtures.episodes.generate /tmp/episodes
python3 -B tools/demonstrate_episode.py /tmp/episodes/no-translation/episode.mkv /tmp/run --model models/large-v3-turbo
```

```console
{"at": 0.2, "step": "observe", "source": 1, "audio": 1, "seconds": 20}
{"at": 0.2, "step": "select", "kinds": ["dub"], "outputs": 1, "question": null}
{"at": 0.2, "step": "captions", "verdicts": [], "result": "process", "reason": "no_captions"}
{"at": 1.5, "step": "plan", "output": "subtitle", "work": "decode", "reason": "new", "visible": "nothing"}
{"at": 11.4, "step": "speech", "transcript": 1, "words": 1}
{"at": 11.4, "step": "plan", "output": "subtitle", "work": "correct", "reason": "new", "visible": "nothing"}
{"at": 11.4, "step": "repair", "decisions": 0, "replaced": 0}
{"at": 11.4, "step": "plan", "output": "subtitle", "work": "render", "reason": "new", "visible": "nothing"}
{"at": 11.4, "step": "check", "work": "publish", "reason": "verified", "cues": 1, "review": 0}
{"at": 11.4, "step": "publish", "output": "subtitle", "restored": false}
{"at": 11.4, "step": "plan", "output": "subtitle", "work": "skip", "reason": "current", "visible": "current"}
{"at": 11.7, "step": "playback", "drawn": true, "clean_before": true}
{"at": 11.7, "step": "installed", "output": "subtitle", "current": true, "reason": "current"}
{"at": 11.7, "step": "result", "result": "done"}
```

The exit status is 0 on `done` and 1 otherwise. The run took about twelve seconds here, including loading the
model. It proves the wiring: the state folder is created and migrated, the audio track is seen and selected, the
sound is decoded and heard by a real model, the check accepts the output, the subtitle is published, and playback
draws it.

**Which words come out depends on the machine.** With `large-v3-turbo` this run ended `done`, with one word the
recogniser invented over the tones (one card). On some hosts — and with `small` more often — the recogniser hears
0 words in the tones and the run ends `coverage` with exit status 1. That also proves the installation, and means
**nothing was invented**; it is not a broken install.

**The published subtitle's text is invented.** The made-up episodes encode each word as a tone, so there is no
speech to hear; the recogniser still returns a card of words over the tones (one card, one word in this run).
For this step that is fine — it shows the pipeline runs end to end — but the words mean nothing. It is also a
clean example of the invented text that holds and detection are meant to catch later; nothing in the project
stops it today.

The `stereo` episode has text tracks, and one of them could already be captions of the dub. The check needs at
least 100 heard words to decide that, and these 20 seconds do not have them. So it stops with `captions_doubtful`
and exit status 1:

```console
$ python3 -B tools/demonstrate_episode.py /tmp/episodes/stereo/episode.mkv /tmp/run-stereo --model models/large-v3-turbo
{"at": 0.2, "step": "observe", "source": 1, "audio": 2, "seconds": 20}
{"at": 0.2, "step": "select", "kinds": ["other_language", "dub"], "outputs": 1, "question": null}
{"at": 12.0, "step": "captions", "verdicts": ["doubtful", "doubtful"], "result": "ask", "reason": "captions_doubtful"}
{"at": 12.0, "step": "held", "reason": "captions_doubtful"}
{"at": 12.0, "step": "installed", "output": "subtitle", "current": false, "reason": "nothing"}
{"at": 12.0, "step": "result", "result": "captions_doubtful"}
$ echo $?
1
```

That is the check refusing to guess, not an install failure; the same answer stays visible if a script reads the
exit status.

The folder given to the tool must be new or from an earlier run of the same episode. For another video, use a
new folder.

## Run in a container

The repository carries a `Dockerfile` with three targets — `cpu` (the default, and the last stage), `gpu` and
[`web`](#the-web-interface) — and a `compose.yaml`. No image is published yet, so build it from a clone. No model is in any image: models live in
the `/models` volume, and `provision_model.py` is still the only code that uses the network.

```sh
docker build -t captionarr:cpu .
mkdir -p models config media
python3 -B tools/provision_model.py large-v3-turbo --into models
docker compose up -d
docker compose ps
```

The healthcheck runs `python3 -B tools/check_install.py --state /config/state --model /models/$CAPTIONARR_MODEL`,
with `CAPTIONARR_MODEL=large-v3-turbo` by default; set it to the model you provisioned. The compose file mounts
`./models` read-only, `./config` writable and `./media` read-only (change these with `CAPTIONARR_MODELS`,
`CAPTIONARR_CONFIG` and `CAPTIONARR_MEDIA`) and sets `network_mode: none`.

Nothing works through a library by itself yet, so the container keeps a
`sleep infinity` command alive for the healthcheck and for `docker compose exec`:

```sh
docker compose exec captionarr python3 -B tools/check_install.py --model /models/large-v3-turbo --state /config/state
docker compose exec captionarr python3 -m tests.fixtures.episodes.generate /config/episodes
docker compose exec captionarr python3 -B tools/demonstrate_episode.py \
    /config/episodes/no-translation/episode.mkv /config/run --model /models/large-v3-turbo
```

The last command ends `done` (exit 0) or, if the recogniser hears no word in the tones, `coverage` (exit 1) —
both prove the installation, as step 4 explains. For an NVIDIA machine, the owner has decided on two images, the
standard (CPU) one and an NVIDIA one: `docker build -t captionarr:gpu --target gpu .` adds `nvidia-cublas-cu12`
and `nvidia-cudnn-cu12` (CUDA 12 and cuDNN 9), and the commented lines in `compose.yaml` show how to select it.
Publishing either image is still the owner's separate decision.

The container runs as root for now, so the host's `config` folder is written as root; a non-root user is still to
come. The base image digest and the direct requirements are pinned; transitive packages and Debian's `ffmpeg`
are not pinned yet.

**What leaves the machine: nothing, until a provider is enabled.** The only network step on this page is
`provision_model.py` fetching a model; the container that works on episodes runs with `network_mode: none`, and no
telemetry, update check or remote call exists in the code. The container of the web interface needs a network to be
reached. Nothing in its code connects to anywhere, but Docker does not prevent it. A remote speech provider (C61) is a separate, explicit opt-in and is off.

## The web interface

It shows a library and changes nothing in it. It is a container of its own, without media, models or speech, and it
starts only when it is asked for:

```sh
docker compose --profile web up -d web
docker compose logs web          # shows the setup code
```

Open <http://127.0.0.1:8686/> on the same computer, type the code and choose a password. A code works once and for an
hour; `docker compose restart web` prints a new one until there is a password.

- **Which library.** It shows `/config/state`. A run of `demonstrate_episode.py` keeps its library in a folder of its
  own; for the example above, start with `CAPTIONARR_STATE=/config/run/state`. If the folder has no library, or one of
  another version, the log says so and the container tries again.
- **Its login** is `access.db` in the same folder. It is not in a backup, so set it up again after a restore.
- **What was done** with the login and with sharing is in `record.db`, and on the page Access. A backup takes it along.
- **Sharing** with other services is off, and there is none to share with yet.
- **A forgotten password:** `docker compose exec web python3 -m captionarr.access /config/state reset` ends every
  session and prints a new code.
- **Another port:** `CAPTIONARR_WEB_PORT`.

**From another device.** Do not take `127.0.0.1` out of `compose.yaml`: the password would then go through the network
readable. Two ways are encrypted:

- `ssh -L 8686:127.0.0.1:8686 SERVER`, and then the same address on the other device.
- A proxy with HTTPS on the same computer that passes requests to `127.0.0.1:8686`. Name its address with
  `--address=https://captions.example` in `compose.yaml`, with the port if the browser shows one. The proxy has to pass on the `Host` that was asked for, as
  Caddy does by itself; nginx needs `proxy_set_header Host $http_host;` and `proxy_buffering off;`. A proxy in another
  container cannot reach `127.0.0.1` of the computer.

Without a container: `pip install -r requirements-web.txt`, build the pages as [Development](DEVELOPMENT.md) says, and
run `python3 -m captionarr.web --state FOLDER`.

## Where things live

| Path | Holds | Written to? |
| --- | --- | --- |
| `models/<name>/` | what the publisher served, unchanged | only by `provision_model.py`, once, in full |
| `models/<name>.json` | the record: repo, commit, digest, each file's size and hash | only by the provisioner |
| `state/` | the database, the cache and the spending ledger | yes, throughout a run |
| `state/access.db` | the login of the web interface, as hashes, and what may be shared | only by the web interface |
| `state/record.db` | what was done with the login and with sharing | only by the web interface, and lines are only added |
| the media folder | the episodes being read | never; media is opened for reading |

## Not here yet

A published image, an Unraid template, releases and an upgrade path are still C41's work. The owner decided on 25
December that `large-v3-turbo` is the default model (`small` and `large-v3` offered as a choice) and that there
are two images, a standard (CPU) one and an NVIDIA one; publishing and releasing either is still a separate
decision. The CPU image above was built and run on a host with Docker 29.10.2; the GPU target was built here and
was run on an NVIDIA card in independent review.
