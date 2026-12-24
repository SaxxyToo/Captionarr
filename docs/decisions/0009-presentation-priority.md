# 0009 · Signs, songs and secondary text priority

Proposed with #80 (early decision) · 24 December 2026

**Context.** The first watchable episode (M2) needs dialogue subtitles that can be played and judged. Signs and translated lyrics are a later, presentation-heavy step: [`PRODUCT.md`](../../PRODUCT.md) says to show translated signs as plain text at the top first, reuse lyrics matching the performance, try transcription for unmatched English singing and keep translated Japanese lyrics, and to "resolve collisions by moving secondary text, with dialogue taking priority". The roadmap gives signs and lyrics to C36 and C37 after C33/C35. This record takes the M2 scope decision and states only the priority rule needed now, leaving placement numbers and geometry to C36 where there are printed boxes to measure — and never contradicting `PRODUCT.md`, which remains the owner's authority.

**Decision.**

- **Scope for M2.** C23 and the first watchable episode render dialogue only. Nothing in `captionarr/render.py` reserves fields, cue types or styles for signs, lyrics or effects; adding them is C36's PR on top of the same timing and line code. Signs and lyrics are explicitly deferred to C36/C37 — not carried silently in M2.
- **Dialogue never moves.** Dialogue cue timing, position and wording always take priority; no secondary text may move, shrink or split a dialogue cue.
- **Secondary text moves first when it collides with dialogue.** In C36, secondary text (signs, translated lyrics) starts top-aligned in its own style; if it would collide with dialogue it is **moved** to a free place, then shortened at one end if that resolves the collision, and **left out only when no free place or shortened form exists**. This follows `PRODUCT.md`; dropping is a last resort, not the first rule.
- **Whole events, not frames.** An ASS event has one start and one end. C36 changes a secondary event as a whole (move, shorten at one end, or omit it for the whole event); it must never be hidden only in the colliding frames, which would cut it into pieces and make it blink.
- **Nothing is lost silently.** Any secondary event left out, shortened or moved must be counted with its reason (and per-event record) so C24's classification and the scorer can show it; a lost sign is never silent.
- **How many secondary events.** No fixed number is locked here. Signs and song lines can share the top area when they fit; C36 decides how many may be shown at once after measuring real boxes.
- **Songs and lyrics in M2.** A performed song is ordinary speech input to the recognizer and appears as dialogue where it is recognized; no special handler or no-lyrics rule exists yet. Distinguishing performance lyrics from translated Japanese lyrics (secondary) belongs to C36.
- **No ad-hoc exceptions.** The renderer takes one dialogue stream; C36 adds a separate secondary stream that passes through the move/shorten/omit rule above before rendering. Any event that is not dialogue is type-tagged by its producer, never guessed from text or position in the renderer.

**Why not in M2.** Basic top-positioned passthrough would need its own source of sign text and translated lyrics (none exists in C13/C21 words), its own placement/collision testing, and would complicate the C23 cue map and the C24/C25 exports before a single dialogue episode is proven. Adding it early risks ad-hoc exceptions and rework that #80 exists to avoid.

| Option | For | Against |
| --- | --- | --- |
| **Dialogue only in M2; C36 owns signs/lyrics following PRODUCT.md (move first, omit only when no place)** | Small, proven first episode; clear owner; no rework of C23; consistent with the owner's specification | M2 shows no on-screen sign meaning in the rare scene that depends on it |
| Basic top-aligned sign passthrough in M2 | More complete first episode | No producer for sign/lyric text yet; placement policy and tests would land before C33/C35 measurements; invites exceptions |
| Lock dropping or a one-event limit here | Simple rule now | Contradicts `PRODUCT.md`'s "moving secondary text" and loses signs that could be shown; geometry belongs to C36 |

**Risks.** A viewer of an M2 episode may miss a sign that matters to the plot; subtitles still cover all dialogue heard. Songs recognized as speech will appear as ordinary dialogue lines until C36 classifies them. C36 may find that some collisions cannot be solved by moving or shortening within safe areas; the rule then allows omission only as the last resort, counted and reported.

**Going back.** No code or migration. Reverting the note leaves C23 as delivered; a later decision can admit signs/lyrics earlier only by superseding this record and naming who owns the producer, and nothing here overrides `PRODUCT.md`.
