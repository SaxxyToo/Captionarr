# Install from source

How to get a working development installation on a Linux machine, and how to tell that it works. Nothing here
creates a release: there is no image, no service unit and no upgrade path yet, and [the roadmap](ROADMAP.md)
carries those under C41. This page is the part that exists today.

Every command and every number below was run on 24 December 2026 on a Linux host with Python 3.13.5 and
FFmpeg 7.1.6.

## What has to be there

| Thing | Why | Checked by |
| --- | --- | --- |
| Python 3.11 or later | the package uses `match`, `strict=` and `file_digest` | `python3 --version` |
| `ffmpeg` and `ffprobe` | the episode suite and every audio decode | `tools/check_install.py` |
| `requirements-speech.txt` | speech recognition only; the rest is the standard library | `pip install` |
| a model folder | `captionarr/whisper.py` reads a local folder and never downloads | `tools/check_install.py` |

A model is optional for everything except speech: the store, the repair path replay, the layout, the exports
and the publication all run without one.

## 1. The programs

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements-speech.txt      # faster-whisper and ctranslate2, both MIT
```

On an NVIDIA card, `requirements-speech.txt` notes what CTranslate2 also needs: the CUDA 12 cuBLAS and cuDNN 9
libraries, where the system can find them. On a machine without a card, the CPU path needs nothing extra.

## 2. A model

`tools/provision_model.py` is the only code in this project that opens a network connection, and it does so
only when a model is named. It writes the folder the library expects and nothing else, and it records what it
wrote beside the folder as `<name>.json`.

```sh
python3 -B tools/provision_model.py --list
python3 -B tools/provision_model.py small --into models
```

| Name | Size | Source | Licence |
| --- | ---: | --- | --- |
| `small` | 463 MiB | `Systran/faster-whisper-small` | MIT, as Whisper is |
| `large-v3` | 2.9 GiB | `Systran/faster-whisper-large-v3` | MIT, as Whisper is |

The sizes are checked against what the publisher serves, so a truncated download is refused rather than left
as a model that fails later. A file of another size is a different model or a broken one; neither is taken
quietly.

```console
$ python3 -B tools/provision_model.py small --into models
8d64e4da7ad18a60c68a4616ddc7c5ffb3ea4a405ed2c003a2222016952db2c9
$ python3 -B tools/provision_model.py --check small --into models
8d64e4da7ad18a60c68a4616ddc7c5ffb3ea4a405ed2c003a2222016952db2c9
```

The digest is computed the way `captionarr/whisper.py` computes it — the names and bytes of the files, sorted,
never the location — so the same folder gives the same answer in both places. `--check` compares a folder with
its record and names the file that differs.

**After this step nothing in the project goes to the network.** `whisper.py` loads with `local_files_only`, and
a missing file is an error before anything is loaded rather than a quiet download.

## 3. Say whether it works

```console
$ python3 -B tools/check_install.py --model models/small --state state
ok  ffprobe and ffmpeg are on the path
ok  a model of 463 MiB
ok  the state folder can be written
```

The exit status is 0 when every line says `ok` and 1 when any line says `missing`, which is what a container
health check reads. It does not load a model and does not hash one: it answers "is it there", not "is it any
good".

| Line | What it means | What to do |
| --- | --- | --- |
| `missing: ffmpeg` | a program is not on `PATH` | install FFmpeg, or fix `PATH` |
| `the model has no tokenizer.json` | the folder is not a model the library accepts | provision it again, or point `--model` at the right folder |
| `the model's model.bin is empty` | a download that did not finish | provision it again with the same name |
| `the state folder cannot be written` | the run cannot keep anything | give the folder to the user that runs Captionarr |

## Where things live

| Path | Holds | Written to? |
| --- | --- | --- |
| `models/<name>/` | what the publisher served, unchanged | only by `provision_model.py --force` |
| `models/<name>.json` | the record of that fetch | only by the provisioner |
| `state/` | the database, the cache and the spending ledger | yes, throughout a run |
| the media folder | the episodes being read | never; media is opened for reading |

## Not here yet

An image, a compose file and an Unraid template are C41's next slice, and two owner decisions come first: which
models an installation offers by default, and whether a GPU image is published at all. Nothing on this page
depends on either.
