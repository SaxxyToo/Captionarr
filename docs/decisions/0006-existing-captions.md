# 0006 · Episodes that already have dub captions

Accepted by the owner · 23 December 2026 · Details below the rule are engineering proposals

**Rule.** Skip an episode that already has official English dub captions for the selected performance. Show that reason. The user can turn Captionarr on for a show or an episode.

**Context.** Professional captions exist for some dubs. Processing those episodes costs time and rarely helps the viewer. A title does not prove what a track is: some dub captions are titled only "English", and some tracks titled as dubs are translations.

## How a track is judged

1. Take the English text tracks inside the video and the subtitle files beside it. Two kinds never count: a file that Captionarr's own records say it published, and a track whose title is the mark a subtitle generator writes. The marks are a short list in the code. It starts with Captionarr's own and `Dubtitles`, which the predecessor writes. A title can rule a track out this way, but never prove that it is official.
2. Recognize speech locally in a few short windows spread over the selected performance. Compare each track with it in those windows, by words in order and by time.
3. Decide per track:

| Result | Action |
| --- | --- |
| A track **inside the video** matches the words and covers the speech in the windows | Skip, reason `official_captions` |
| A file **beside the video** matches | Ask once, and wait with that episode. Anybody can have put it there |
| Neither clearly matching nor clearly different | Ask once, and wait with that episode |
| Clearly different, or signs and songs only | Process |

A track that came with the video is taken as official. That is an assumption: a generator without a known mark would be believed, and the shown reason lets the user correct it.

The limits between these results are fixed in C20, on development tracks, before any other show is tried. Picture-based tracks cannot be compared, so they are doubtful.

**Cost.** A few minutes of local recognition instead of a whole episode. It works offline and never calls a paid service. If no speech model is installed, the result is doubtful.

## Reach of a choice

- A choice for a show covers its later episodes and seasons. A choice for one episode wins over it.
- A new cut or a changed track is judged again. The user's choice stays.
- Captions of another dub do not cause a skip.

## Quality tests

No exception is needed, and there is no switch that could be left on. The input made by C02 never holds the reference or another caption track. It can hold the translation the test names, which has to come out as clearly different. Translations can come close: the [C02 measurements](https://github.com/saxlabdev/Captionarr/pull/27) found up to 73% of the wording shared with the captions. The limits must leave room for that. A test episode that comes out as doubtful counts as held, and is never dropped without a trace.

## Acceptance

C20 judges the tracks, C43 shows the reason and keeps the choice. Fixtures supply the recognized words, because the synthetic episodes are tones.

- [ ] Dub captions titled "English" are skipped. A translation titled "English Dub" is processed.
- [ ] A signs-only track, captions of another dub, Captionarr's own file and an embedded track titled `Dubtitles` do not cause a skip.
- [ ] An episode with both a `Dubtitles` track and matching official captions is skipped. Each track is judged alone.
- [ ] The same matching captions are skipped inside the video and asked about beside it.
- [ ] A doubtful track asks once and starts no work. Turning a show on processes a later episode without asking again.
- [ ] The same episode packaged by C02 is processed, also with a translation that shares 73% of its wording with the captions.

**Tradeoff and reversal.** Mistakes in official captions stay unless the user turns Captionarr on. The owner can replace this record. Removing the rule only makes more episodes eligible.
