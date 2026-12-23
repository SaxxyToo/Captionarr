# Made-up episodes

Fourteen small cases for testing without real media, downloads or a speech model. [`matrix.json`](matrix.json) lists them, with every word, its exact time and the expected outcome. [`generate.py`](generate.py) builds them and measures them again.

```sh
python3 -m tests.fixtures.episodes.generate EMPTY_FOLDER   # build them to look at
python3 -m unittest -v tests.test_episode_fixtures         # build, measure and check them
```

You need Python 3.11 or newer and FFmpeg. Nothing is installed or downloaded.

## The cases

| Case | What it is for |
| --- | --- |
| `stereo`, `surround` | The same words in both. In surround they are in the centre channel only, with a tone like music in the others |
| `uppercase-extension` | `EPISODE.MKV` is an episode too |
| `hardlink` | The same file under a second name, which must stay untouched |
| `silent-interval` | Nobody speaks from 6.5 to 12.0 seconds |
| `no-translation`, `no-english-audio`, `no-audio` | A missing track |
| `video-cut-off` | Half a video, as during a copy. FFmpeg reads it without an error. It only shows in the length |
| `delivered` | An earlier subtitle that is still what was written |
| `sidecar-absent`, `sidecar-edited` | The delivered subtitle is gone, or somebody changed it |
| `write-interrupted` | A half-written new subtitle beside the whole earlier one |
| `changed-cut` | Another cut at the same path, with the same name and length. The Japanese audio did not change |

## How it works

Each word is a tone whose pitch is its place in the script. `heard_words` listens to the finished file and returns every word with its start and end, so a test never has to trust the script. `evidence` describes a video by what its streams decode to, without its path, date or size.

Two episodes carry a `reference` subtitle with terms that appear nowhere else, listed under `planted_in_reference_only`. They are for proving that hidden captions never reach an input.

## Limits

- Tones are not speech. These files cannot say anything about accuracy.
- Nobody talks over anybody else, and there is no commentary track or second dub yet.
- `reason` in the expected outcome is a working name. The real ones come with the planner contract, C05.

Add a case to `matrix.json`, teach `observe` in the test to recognise it, and add a row here.
