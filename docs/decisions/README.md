# Architecture decisions

Accepted direction from the December 2026 owner interview. The choices below guide implementation. Supporting measurements remain the responsibility of each change.

1. [Independent project and clean installation](0001-transition.md)
2. [Versioned speech, edits and delivery](0002-revisions.md)
3. [Single coordinator and optional providers](0003-processing.md)
4. [Evidence and privacy](0004-evidence.md)
5. [Who may review whom](0005-independent-review.md)
6. [Episodes that already have dub captions](0006-existing-captions.md)
7. [How an episode is identified and stored](0007-identity-store.md)
8. [How a sidecar is staged, replaced and recovered](0008-publication-atomicity.md)
9. [Signs, songs and secondary text priority](0009-presentation-priority.md)
10. [Threat model for the local web UI and API](0010-web-ui-threat-model.md)
11. [Community glossary release files and personal overrides](0011-community-glossary-files.md)

**Proposed — awaiting the owner's decision**

- [Glossary spellings: what may be looked up, cached and shipped](0012-glossary-data-sources.md) — proposed 24 December 2026; three owner calls remain: whether runtime fetch (Route C) exists at all, whether Routes A and B are accepted as the shipped default, and where an ODbL seed lives.

To supersede a record, add a dated proposal with status, context, considered options, measurements, risks, tradeoffs, reversal plan, approver and link to the prior record. Preserve the history. Changes to strategy or protected decisions go to the owner.
