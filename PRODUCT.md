# Captionarr · Product specification

**Primary user.** A self-hoster wants each English dub in a media library to have readable subtitles matching the performance. They can review unusual terms once per show and fix an occasional scene. They should never need to inspect every proposal. A single local administrator is the default.

## From import to playback

1. **Set up.** Choose a library, verify mounts, write destination, storage, model availability and hardware. Explain each external connection and the data it sends. Offer a fully offline path and separate choices for metadata, text, speech and diagnostics. Show estimated time and spend before processing one sample. Let the operator see and hear the result before activating a wider run.
2. **Discover.** Reconcile filesystem events, scheduled scans, manual imports and webhooks into one library. Recognize anime TV, movies, specials, OVAs, ONAs and English-original animation. Use metadata, IDs, inclusion rules, monitoring and tags in mixed folders. Show ambiguous matches once for a decision. Preview reasons for inclusion and exclusion. Never sweep a mixed folder on a filename guess.
3. **Select.** Exclude commentary and descriptive audio. Show the selection and support an override. Distinguish alternate performances from stereo and surround mixes of the same performance. Deliver separate tracks for distinct English dubs. Verify duration, audio identity and time alignment on upgrades. Explain reuse, realignment or new transcription. Skip an episode that already has official English dub captions for the selected performance, show that reason, and let the user turn Captionarr on for a show or an episode. Judge a track by its words, never by its title alone, and ask once about a doubtful one. See [how a track is judged](docs/decisions/0006-existing-captions.md).
4. **Prepare names.** Apply verified community entries and high-confidence local drafts immediately. Request review of doubtful entries and proposed mishearings. Leave disputed terms unchanged while safe work proceeds. One unresolved suggestion should rarely hold a show.
5. **Listen and render.** Capture speech, investigate weak spans, repair with evidence, lay out the cues, and check the finished output. Publish ASS automatically after passing. Support optional SRT and an optional newly created video containing the track. Never modify the original video or a linked copy.
6. **Verify.** Distinguish rendered, installed and visible in a player. Show the reason for a hold and the last compatible publication. Offer an action such as retrying a span, fixing a cue or reviewing a track choice. Never label a missing export as delivered.

## What viewers see

Use English dub audio for wording. Keep slang, profanity, meaningful stutters, hesitation and repetition. Remove incidental filler cautiously and suppress recognition artifacts. Translated Japanese subtitles can suggest context, terms, signs and lyrics. Require audio support for dialogue. Embedded official dub captions can contribute spelling and speaker changes only. For evaluation hide them before extracting any inputs. Keep English-original scores separate.

Present each speaker separately where possible. If they share a cue, use anonymous dashes. Preserve overlapping intelligible speech on synchronized separate lines. A pause alone cannot prove a turn. Recover doubtful spans selectively. Omit irrecoverable speech, flag it and hold the episode if the omission is serious.

Keep speech timestamps intact. Derive display starts, ends and line breaks together after repair. Consider phrasing, pauses, word times, reading load, visual balance and available space. Trial scene detection against playback evidence. Optimize timing and grouping before tolerating a fast cue. Preserve words.

Show translated signs as plain text at the top of the screen first. Keep useful sign placement and basic styling in a later step, once plain signs work. Strip complex effects. Reuse lyrics matching the performance, try transcription for unmatched English singing and keep translated Japanese lyrics. Resolve collisions by moving secondary text, with dialogue taking priority. Preview styling losses in SRT. Keep future SDH separate.

## Glossary behavior

Each entry may include canonical and alternate names, pronunciation, locations, groups, terms, relationships, descriptions, episode relevance, mishearings, sources and review state. Resolve franchise defaults with series and season context. Apply the user's most specific personal preference last. Provide reset to the inherited value.

Spelling precedence, highest first, is personal override, approved community spelling, the official English dub's spelling where several episodes agree on it, established wiki or metadata source, official English localization, translation evidence, then an unverified suggestion requiring review. A dub caption counts only with that agreement, because single mentions are often typing mistakes. Where the dub and the wiki still differ, show both in the show's glossary review and apply the default meanwhile. Resolve scope within a source class. Show the source and flag equally ranked conflicts. Local episode evidence selects terms and proposes gaps. It never silently changes the shared dictionary.

Start community distribution with versioned files in a separate GitHub repository. Validate a download before activation. Preserve personal changes during verified updates, flag conflicts and preview affected older episodes. Detect recurring corrections and suggest a show-level fix with selected occurrences. Explicit submission requires a preview, supporting evidence, chosen attribution, review and a reversible release. Exclude dialogue, audio and private library details. A dedicated site can wait.

## Where users work

| Surface | Required behavior |
| --- | --- |
| Dashboard | Coverage, current jobs, recent outcomes, system health and the few problems requiring action |
| Library | Poster grid and sortable filtered table. A show overview and tabs for artwork, metadata, seasons, quality estimates, tracks, glossary, history, selective rebuilds and editing |
| Activity | Progress by stage, costs, reasons for waiting, reprioritization, pause, cancellation, retry and clear restart behavior |
| Review | Audio with context, uncertainty and recovery evidence, glossary approval and direct repair of held episodes |
| Editor | Video with live subtitles or audio fallback, waveform, draggable boundaries, cue list, per-word evidence, repair history, glossary, reading speed and formatting warnings |
| Comparison | Synchronized revisions, text changes, timing overlays, metric differences, blind A/B playback and restoration |
| Settings and diagnostics | Recommended basics, advanced overrides, hardware and model manager, spending and retention, access controls, storage, backups, integration tests and redacted support export |

Use a dark-first design with artwork, optional light mode and system selection. Provide keyboard access, visible focus, AA contrast and reduced motion. Phone users manage the library, notifications and glossaries and make simple corrections. Precise waveform work favors a desktop with resizable and collapsible panels. Use plain explanations first and expandable evidence.

## Editing contract

Autosave drafts. Support text, timing, split, merge, forced line breaks, undo and redo. Offer selected retranscription, alternatives, timing repair and explanations. Preview every affected occurrence for bulk edits. A glossary promotion is a separate choice. Revalidate held episodes after editing. Only noncritical warnings may be explicitly overridden.

Regeneration creates a separate candidate. Carry reliable matches across reflow using word anchors. Flag ambiguous mappings when speech changes. Never replay a blind text search across a new cut. Require explicit publication of edited drafts after validation and diff preview. Compare and restore prior revisions. Detect external edits, preserve both versions and offer import. Preserve third-party subtitles and identify their source where known.

## Operations

Support read-only Sonarr, Radarr and Scryer integration. Sync metadata, tags, monitoring, upgrades and missing subtitles. Use Jellyfin, Plex and Emby capabilities for refresh, visibility verification, player links, viewing priority and playback-aware throttling. Show unsupported capabilities honestly. The filesystem path works without these services.

Provide versioned REST and OpenAPI, scoped keys, webhooks and event subscriptions. Support mounted secrets, environment variables and protected app-managed credentials. Mask credentials even on validation failures. Use in-app and Apprise notifications, severity, quiet hours and summaries. Optional diagnostics are off by default and previewable. Model providers, community sharing and telemetry have independent permissions.
