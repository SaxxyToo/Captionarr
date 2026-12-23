# 0006 · Episodes that already have dub captions

Accepted by the owner · 23 December 2026 · Details below the rule are engineering proposals

**Rule.** Skip an episode that already has official English dub captions for the selected performance. Show that reason. The user can turn Captionarr on for a show or an episode.

**Context.** Professional captions exist for some dubs. Processing those episodes costs time and rarely helps the viewer. A title does not prove what a track is: some dub captions are titled only "English", and some tracks titled as dubs are translations.

## How a track is judged

1. Take the English text tracks of the video and the subtitle files beside it. Files that Captionarr published are known from its own records and never count. A subtitle made by another tool does not count as official.
2. Recognize speech locally in a few short windows spread over the selected performance. Compare each track with it in those windows, by words in order and by time.
3. Decide per track:

| Result | Action |
| --- | --- |
| The words match and the track covers the speech in the windows | Skip, reason `official_captions` |
| Neither clearly matching nor clearly different, or a matching file of unknown origin | Ask once, and wait with that episode |
| Clearly different, or signs and songs only | Process |

The limits between these results are fixed in C20, on development tracks, before any other show is tried. Picture-based tracks cannot be compared, so they are doubtful.

**Cost.** A few minutes of local recognition instead of a whole episode. It works offline and never calls a paid service. If no speech model is installed, the result is doubtful.

## Reach of a choice

- A choice for a show covers its later episodes and seasons. A choice for one episode wins over it.
- A new cut or a changed track is judged again. The user's choice stays.
- Captions of another dub do not cause a skip.

## Quality tests

No exception is needed. The input made by C02 holds no caption track, so there is nothing to find. There is no switch that could be left on.

## Acceptance

C20 judges the tracks, C43 shows the reason and keeps the choice. Fixtures supply the recognized words, because the synthetic episodes are tones.

- [ ] Dub captions titled "English" are skipped. A translation titled "English Dub" is processed.
- [ ] A signs-only track, captions of another dub and Captionarr's own file do not cause a skip.
- [ ] A doubtful track asks once and starts no work. Turning a show on processes a later episode without asking again.
- [ ] The same episode packaged by C02 is processed.

**Tradeoff and reversal.** Mistakes in official captions stay unless the user turns Captionarr on. The owner can replace this record. Removing the rule only makes more episodes eligible.
