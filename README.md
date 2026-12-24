# Captionarr

**Subtitles that match the English dub.**

Captionarr is a planned self-hosted subtitle manager for anime and English-original animation. It will listen to the selected English performance, recover uncertain lines where possible and publish readable, synchronized subtitles beside your media. You should be able to approve a name once, watch a season and correct an occasional line without reprocessing the whole show.

**Status · Design and implementation planning.** There is no installable release yet. This repository defines the 1.0 scope, development rules and acceptance tests. No installation, migration or model download is required today.

## What the first working version must prove

1. A disposable episode with English audio and a translated track produces an ASS subtitle. A player can open it.
2. An interrupted job resumes without repeating completed work. A failed replacement preserves the last compatible subtitle.
3. Fixing three of five identical names changes only those three, even after the cues are rearranged. Undo restores the original bytes.
4. A new video at the same path is checked for a different cut or performance before anything is reused.

## Start here

| If you want to… | Read |
| --- | --- |
| See the planned user experience | [Product](PRODUCT.md) |
| Find a milestone and its exit criteria | [Roadmap](docs/ROADMAP.md) |
| Understand the scope and first decisions | [Plan](docs/PLAN.md) · [Decision index](docs/decisions/README.md) |
| Work on the pipeline | [Architecture](docs/ARCHITECTURE.md) · [Quality](docs/QUALITY.md) |
| Take an issue or review a change | [Development](docs/DEVELOPMENT.md) · [Agent instructions](AGENTS.md) |
| Install a development copy | [Install from source](docs/install.md) |

## Origins

Captionarr is an independent successor to [SaxxyToo/DubTitlerr](https://github.com/SaxxyToo/DubTitlerr), which began as a fork of [XenaRathon/DubTitlerr](https://github.com/XenaRathon/DubTitlerr). The earlier [rebuild proposal](https://github.com/SaxxyToo/DubTitlerr/issues/664) explains the motivation. Existing installations stay separate. This project starts with new documentation and a clean install target. Any future port must record its origin, applicable license, attribution and independent tests. Keep real media, dialogue and private deployment data outside this repository.

## License

Captionarr is licensed under the [GNU General Public License v3.0](LICENSE), the license of both projects it comes from. That allows their code to be reused here with its origin and authors recorded.
