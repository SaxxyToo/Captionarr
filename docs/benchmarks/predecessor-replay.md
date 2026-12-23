# Replaying the predecessor · C04

Two pinned versions of [DubTitlerr](https://github.com/SaxxyToo/DubTitlerr) get the same made-up episodes. Each one delivers them, then something changes, then it merges again. The replay shows what each version claims, what a viewer has, and what [run accounting](run-v1.md) counts.

**It says nothing about the quality of captions.** The episodes are tones, the words are given, and no speech or language model runs.

## Result · 23 December 2026

| Case | v0.9.1 (`fbb3e452`) | `main` when frozen (`68154488`) |
| --- | --- | --- |
| Nothing changed | Delivered, earlier subtitle | The same |
| Video replaced by another cut | **Says delivered, still shows the earlier subtitle** | Not delivered, earlier subtitle stays for viewers |
| Record reset, subtitle left behind | **Says delivered, still shows the earlier subtitle** | Not delivered, earlier subtitle stays |
| Subtitle deleted | **Says delivered, shows nothing** | Not delivered, shows nothing |
| Video replaced and transcribed again | Delivers a new subtitle | The same |

The replaced video is the known failure from [#666](https://github.com/SaxxyToo/DubTitlerr/issues/666), and [#674](https://github.com/SaxxyToo/DubTitlerr/pull/674) fixed it. Captionarr has to give the right-hand column, and rebuild what is missing.

**Counted:** 5 requests, 1 eligible pair, 4 excluded. Only the last case has new bytes from both versions. An earlier subtitle counts as `reused` and a claim without a file as `failed`, whatever the version says about itself. Work that a version knows it still owes is `pending`.

## Run it

You need Git, Docker and FFmpeg. Building downloads packages. The replay itself has no network.

```sh
git clone https://github.com/SaxxyToo/DubTitlerr predecessor
for commit in fbb3e4526e1d129beac1b9d2a5d62f0104fb3576 68154488933fb327eab5aaccfe1c67d1a603dff3; do
  git -C predecessor checkout --quiet "$commit"
  docker build --target app --build-arg VCS_REF="$commit" -t "predecessor:$commit" predecessor
done
python3 -m tools.replay_predecessor --out NEW_DIR \
  --baseline predecessor:fbb3e4526e1d129beac1b9d2a5d62f0104fb3576 \
  --candidate predecessor:68154488933fb327eab5aaccfe1c67d1a603dff3
```

Exit 0 means both versions did what the table says, 1 that something differs, and 2 that the replay did not work. `NEW_DIR` gets the report with its registration and receipts, and each version's own log.

## How it works

1. **Videos.** [The generator](../../tests/fixtures/episodes/README.md) builds seven videos for five cases. Each has its own word times, so no two share a video, words or subtitle.
2. **Hidden references.** [The packager](../../tools/package_inputs.py) takes them out. The containers get only the packaged copies.
3. **Delivery.** Each version stores the given words and runs its own text steps and its real merge pass, up to the published file.
4. **Same input.** Afterwards the digest of every video in both containers is compared with the packaged one.
5. **Counting.** [Run accounting](../../tools/reconcile_run.py) reads a registration and receipts made from what was seen. The mode is `replay`, since nothing was transcribed.

## Limits

- Only the merge pass runs. The loop that finds and transcribes episodes does not, so a case that ends as `pending` is not followed any further.
- A sidecar beside the video, one episode a show, one filesystem. No mux mode, signs, glossary or repair.
- The registration needs limits for a word score, which are never used here.
