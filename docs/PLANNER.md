# Planning one episode · C05

Given one frozen observation and one requested operation, explain the first necessary action, why, what the viewer has now, the cost category and whether planning itself produced score evidence. The [reference decisions](../tests/fixtures/planner.py) and [test vectors](../tests/test_planner_contract.py) specify behavior for the [architecture](ARCHITECTURE.md#planning-and-scheduling). They run entirely on invented values. C10 and C11 will supply persistence and a production planner.

## Identities

The example uses short opaque IDs. In an implementation each revision must resolve to immutable evidence, including its parents. Compare from the top down. A matching child label cannot erase an upstream difference.

| Layer | What establishes identity | What changes first |
| --- | --- | --- |
| Source | The cut and selected performance, including stream evidence, offset and time base. A locator can change independently. | A changed cut or dub invalidates the prior words. Preserve the previous export separately. |
| Recognition | Source, model, effective recognition hints, preprocessing and inference settings | Changing a recognition hint requires new speech recognition. |
| Transcript | One production event with immutable word IDs, speech times and recognition evidence | A reset invalidates reuse. Byte-identical output from a new decode still has its own event. |
| Correction | Transcript, approved spelling and glossary snapshot, anchored edits and repair version | A display spelling change can reuse words. Ambiguous edits require review before publication. |
| Render | Corrected revision, layout and display timing choices, renderer, format and artifact digest | A layout change can reuse the same corrected words. |
| Publication | Owned destination, generation, prior and intended digest, independently observed installed digest and recovery state | Moving the locator alone proves nothing about the destination. Recheck the installed bytes. |

The fixture models one prior publication and its associated caches. `desired` names the requested revision chain. Unknown source identity is `None`. Cache flags refer only to artifacts for the recorded chain. `saved_render` is the digest of a separately verified copy. `installed` is the independently read digest or `None` for absence. An unsuccessful read sets `readable=False` even if no digest was obtained. `owned` includes a verified reservation for a new destination. Generation zero means no prior publication. A positive generation with missing history needs verification.

## Which decision wins

1. Inspect pending publication evidence before taking new work, including forced requests. Recovery preserves outside edits. It gives no permission to finish or roll back a write.
2. Verify uncertain identity, superseded generations and unreadable destinations. Hold for missing ownership, unexplained existing bytes or outside changes. A changed cut cannot make an outside edit safe to replace.
3. Require a decode for a new source, changed performance or explicit fresh request. Preserve existing compatible output while work is pending. Never advertise an incompatible export as usable.
4. For ordinary `ensure`, restore a missing owned sidecar directly if the entire requested revision matches the saved verified bytes. No model is needed for that action, even if a cache was cleared.
5. Otherwise take the first invalid stage. A `rebuild` reuses compatible words and starts at correction. A `fresh` request requires a new decode. Skip only a verified current delivery. Recheck after every action and immediately before publication.

| Observation | First work | Reason | Viewer now |
| --- | --- | --- | --- |
| Verified move with matching output | Skip | `current` | Current |
| Same path, different English performance | Decode | `source_changed` | Incompatible |
| Words reset, old sidecar intact | Decode | `words_missing` | Previous |
| New spelling policy | Correct | `text_changed` | Previous |
| New cue layout | Render | `layout_changed` | Previous |
| Owned sidecar missing, saved bytes verified | Restore | `missing` | Nothing |
| Missing without a valid saved copy, corrected words available | Render | `render_unavailable` | Nothing |
| Outside edit | Hold | `changed_outside` | Unknown |
| Destination read failed | Verify | `unverifiable` | Unknown |
| Interrupted write, earlier delivery intact | Recover | `interrupted` | Previous |

“Current” and “previous” describe compatible installed bytes. Player discovery requires separate evidence. The cost field describes only the next step. `none` means no paid processing, `local` means local artifact work, and `unknown` means recognition or correction needs an independent estimate. No plan grants permission to spend.

A prospective decision always returns `score_eligible=False`. Even a requested fresh decode has no completed receipt yet. Evaluate actual paired receipts separately under the [benchmark protocol](benchmarks/2026-12-23-v2.md#split-and-comparison-rules). The planner cannot publish, schedule a job, call a model or create a benchmark result.

## Reproduce

```sh
python3 -B -m unittest -v tests.test_planner_contract
```

The test reads five expectations from the [episode matrix](../tests/fixtures/episodes/matrix.json), then evaluates the planner on frozen snapshots. It also checks a forced request during recovery, a missing publication record and repeated planning with file access, subprocess creation and sockets blocked. The fixture makes no decisions about real library paths, storage layout, concurrency or provider selection.
