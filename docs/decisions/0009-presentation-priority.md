# 0009 · Signs, songs and secondary text priority

Proposed with #80 (early decision) · 24 December 2026

**Context.** The first watchable episode (M2) needs dialogue subtitles that can be played and judged. Signs and translated lyrics are a later, presentation-heavy step: the roadmap gives them to C36 ("Show signs and lyrics as plain text at the top without covering dialogue", requiring C33 and C35) and C37 (position and styling). Without a stated boundary the first renderer would grow ad-hoc exceptions for top-positioned lines, or later secondary text would be allowed to move dialogue.

**Decision.**

- **Scope for M2.** C23 and the first episode render dialogue only. Nothing in `captionarr/render.py` reserves fields, cue types or styles for signs, lyrics or effects; adding them is C36's PR on top of the same timing and line code. Signs and lyrics are explicitly deferred to C36/C37 — not carried silently in M2.
- **Collision priority (locked now for C36 and later).** Dialogue always wins. Secondary text (signs, translated lyrics) is drawn top-aligned in its own style; if its rendered box would overlap any active dialogue cue in the same frame, the secondary event is **dropped** for that frame. Dialogue is never moved, shrunk or shifted to make room, and a secondary event never replaces or splits a dialogue cue.
- **At most one secondary event at a time.** Two secondary events that overlap: the one already showing stays and the later one is dropped. There is no stacking or merging of secondary text.
- **Songs and lyrics in M2.** A performed song is ordinary speech input to the recognizer and appears as dialogue where it is recognized; no special handler or no-lyrics rule exists yet. Distinguishing lyrics that translate the performance from translated Japanese lyrics (secondary) belongs to C36.
- **No ad-hoc exceptions.** The renderer takes one dialogue stream; C36 adds a separate secondary stream that passes through the priority rule above before rendering. Any event that is not dialogue is type-tagged by its producer, never guessed from text or position in the renderer.

**Why not in M2.** Basic top-positioned passthrough would need its own source of sign text and translated lyrics (none exists in C13/C21 words), its own placement/collision testing, and would complicate the C23 cue map and the C24/C25 exports before a single dialogue episode is proven. Adding it early risks ad-hoc exceptions and rework that #80 exists to avoid.

| Option | For | Against |
| --- | --- | --- |
| **Dialogue only in M2; C36 owns signs/lyrics with the rule above** | Small, proven first episode; clear owner; no rework of C23 | M2 shows no on-screen sign meaning in the rare scene that depends on it |
| Basic top-aligned sign passthrough in M2 | More complete first episode | No producer for sign/lyric text yet; placement policy and tests would land before C33/C35 measurements; invites exceptions |
| Let secondary text share dialogue's style/collisions | Least code | Can move or crowd dialogue, the exact outcome this rule forbids |

**Risks.** A viewer of an M2 episode may miss a sign that matters to the plot; subtitles still cover all dialogue heard. Songs recognized as speech will appear as ordinary dialogue lines until C36 classifies them. The collision rule is set before C36 has measured real sign boxes; if C36 finds top placement cannot guarantee non-overlap, the drop rule stays and only the placement geometry may change in a superseding record.

**Going back.** No code or migration. Reverting the note leaves C23 as delivered; a later decision can admit signs/lyrics earlier only by superseding this record and naming who owns the producer.
