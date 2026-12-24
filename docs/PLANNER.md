# Planning one episode

Given one frozen observation and one requested operation, explain the first necessary action, why, what the viewer has now, the cost category and whether planning itself produced score evidence. The [decision table](../captionarr/planner.py) and [test vectors](../tests/test_planner_contract.py) specify behavior for the [architecture](ARCHITECTURE.md#planning-and-scheduling). They run on invented values. [`explain()`](#on-the-store) asks the same table about recorded videos.

## Identities

The example uses short opaque IDs. In an implementation each revision must resolve to immutable evidence, including its parents. Compare from the top down. A matching child label cannot erase an upstream difference.

| Layer | What establishes identity | What changes first |
| --- | --- | --- |
| Source | The cut and selected performance, including stream evidence, offset and time base. A locator can change independently. | A changed cut or dub invalidates the prior words. Preserve the previous export separately. |
| Recognition | Source, model, effective recognition hints, preprocessing and inference settings | A changed hint, model or setting makes newer recognition available; stored words stay valid until an explicit fresh request. |
| Transcript | One production event with immutable word IDs, speech times and recognition evidence | A reset invalidates reuse. Byte-identical output from a new decode still has its own event. |
| Correction | Transcript, approved spelling and glossary snapshot, anchored edits and repair version | A display spelling change can reuse words. Ambiguous edits require review before publication. |
| Render | Corrected revision, layout and display timing choices, renderer, format and artifact digest | A layout change can reuse the same corrected words. |
| Publication | Owned destination, generation, prior and intended digest, independently observed installed digest and recovery state | Moving the locator alone proves nothing about the destination. Recheck the installed bytes. |

The table models one prior publication and its associated caches. `desired` names the requested revision chain. Unknown source identity is `None`. `words_available` and `corrections_available` report only whether a cached artifact exists; neither is a reset. `source_state` records an unusable observation — `incomplete_video` for a video still being copied, `no_english_audio`, `no_audio` — and is `complete` otherwise. `ready` names the furthest stage that is finished and verified for `desired` but was never delivered: `nothing`, `words` or `text`. `saved_render` is the digest of a separately verified copy. `installed` is the independently read digest or `None` for absence. An unsuccessful read sets `readable=False` even if no digest was obtained. `owned` includes a verified reservation for a new destination. Generation zero means no prior publication. A positive generation with missing history needs verification; a negative generation is invalid input.

## Which decision wins

1. Inspect pending publication evidence before taking new work, including forced requests and a destination whose ownership or readability is uncertain. Recovery only inspects: it never writes, finishes or rolls back an attempt, and it preserves outside edits.
2. Wait on an incomplete video. Hold when the file has no English performance or no audio. Then verify uncertain identity, superseded generations and unreadable destinations, and hold for missing ownership, unexplained existing bytes or outside changes. A changed cut cannot make an outside edit safe to replace.
3. Require a decode for a new source, changed performance or explicit fresh request, unless `ready` shows that this work is already done. Then go on after it: `words` need a correction and `text` needs a render, with the reason kept. A `fresh` request ignores `ready`, and a `rebuild` uses finished words but corrects them again. Neither can tell its own result from an older one. So **after each step the caller names the revision it has just made in `desired`**, a new transcript or a new correction, and sets `ready`. It then asks with `ensure`: after a `fresh` request once the new words are stored, and after a `rebuild` once the new text is stored. Without the new name, the plan would keep or restore the old file.
4. A changed recognition identity never starts recognition. `ensure` and `rebuild` keep the stored words, do only the correction or render work that is due, and add the note `recognition_update_available`. Only a `fresh` request decodes.
5. A lost cache is not a reset. With a verified current delivery, missing cached words give `skip` with the note `words_cache_missing`; a later correction, rebuild or text change then needs a decode. A transcript reset decodes with `words_missing`.
6. For ordinary `ensure`, restore a missing owned sidecar directly when the deliverable revision — cut, performance, transcript, correction and render — matches the saved verified bytes, even if a cache was cleared. No model is needed for that action, and a recognition identity difference alone does not prevent a restore.
7. Otherwise take the first invalid stage. A `rebuild` reuses compatible words and starts at correction. A `fresh` request requires a new decode. Skip only a verified current delivery. Recheck after every action and immediately before publication.

| Observation | First work | Reason | Viewer now |
| --- | --- | --- | --- |
| Verified move with matching output | Skip | `current` | Current |
| Same path, different English performance | Decode | `source_changed` | Incompatible |
| Recognition identity changed, delivery verified | Skip | `current`, note `recognition_update_available` | Current |
| New source, words already stored, never delivered | Correct | `new` or `source_changed` | Nothing, or incompatible |
| Newer words stored, not delivered | Correct | `words_changed` | Previous |
| Words reset, old sidecar intact | Decode | `words_missing` | Previous |
| Word cache lost, verified delivery current | Skip | `current`, note `words_cache_missing` | Current |
| New spelling policy | Correct | `text_changed` | Previous |
| New cue layout | Render | `layout_changed` | Previous |
| Owned sidecar missing, saved bytes verified | Restore | `missing` | Nothing |
| Missing without a valid saved copy, corrected words available | Render | `render_unavailable` | Nothing |
| Outside edit | Hold | `changed_outside` | Unknown |
| Destination read failed | Verify | `unverifiable` | Unknown |
| Interrupted write, earlier delivery intact | Recover | `interrupted` | Previous |
| Incomplete video, still copying | Wait | `incomplete_video` | Nothing |
| No English performance in the file | Hold | `no_english_audio` | Nothing |
| No audio in the file | Hold | `no_audio` | Nothing |

A plan may also carry `notes`, which do not change the action: `recognition_update_available` when the configured recognition identity differs while stored words were kept, and `words_cache_missing` when a verified delivery's cached words are gone so a later change will need a decode. Most plans have no notes. Rows describe a first observation; an existing verified delivery is still reported as current, previous, incompatible or unknown by the same rules.

## On the store

`explain(store, track, wanted, published, ...)` in [`planner.py`](../captionarr/planner.py) is the only entry for callers. They name an audio stream by source and position, as [recorded](ARCHITECTURE.md#what-identifies-an-episode), and never compare cuts or dubs themselves. It reads one moment of the store on a connection that cannot write.

| The stream compared with the published one | Treated as |
| --- | --- |
| The same recording at the same times, also when the picture was encoded again | The same source |
| Another mix that a verdict calls the same dub, with its start within 0.1 seconds and its end within 1 second | The same source |
| Another dub, the same dub with other times, or another mix under another picture | `source_changed` |
| No verdict yet | Verify, with the reason `performance_unknown`. A `fresh` request goes on, because it needs new speech either way |

`performance_unknown` replaces `source_unknown` only, so every stronger reason still comes first. A verdict always ends it.

“Current” and “previous” describe compatible installed bytes. Player discovery requires separate evidence. The cost field describes only the next step. `none` means no paid processing, `local` means local artifact work, and `unknown` means recognition or correction needs an independent estimate. No plan grants permission to spend.

A prospective decision always returns `score_eligible=False`. Even a requested fresh decode has no completed receipt yet. Evaluate actual paired receipts separately under the [benchmark protocol](benchmarks/2026-12-23-v2.md#split-and-comparison-rules). The planner cannot publish, schedule a job, call a model or create a benchmark result.

## Reproduce

```sh
python3 -B -m unittest -v tests.test_planner_contract tests.test_planner tests.test_planner_steps
```

The test reads the [episode matrix](../tests/fixtures/episodes/matrix.json) viewer expectations for the five delivery states and the three unusable sources, then evaluates the planner on frozen snapshots. It also checks the notes for a changed recognition identity and a lost cache, moves, resets, rebuilds and forced requests, a missing publication record, negative generations and repeated planning with file access, subprocess creation and sockets blocked. The [store tests](../tests/test_planner.py) repeat every request of that suite on real records, twice each, and compare the database and the video files before and after. The [step tests](../tests/test_planner_steps.py) do what each plan says and ask again, until nothing is left. The planner makes no decisions about real library paths, storage layout, concurrency or provider selection.
