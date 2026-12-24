# Name lens v1 · 24 December 2026

How a paired comparison shows what happened to names. It counts the reference-name occurrences one arm **fixed**, **broke** or **inserted**, using the same occurrences, alias list, normalization and alignment that the [scorer contract](2026-12-23-v2.md#scorer-contract) already fixes. It is a lens on a comparison, never a target of its own.

Every limit here comes from the registered protocol. This page fixes the counting, so a study that reports the lens beside its primary measure adds no registration field. A study that makes it the primary measure needs a new protocol version.

The scorer reported by C07 counts exact-name share and terms outside the list. It does not yet report this lens; [the issue](https://github.com/SaxxyToo/Captionarr/issues/107) carries the implementation, which must reproduce the arithmetic identity below on synthetic data before any real comparison uses it.

## When it applies

Use it for any registered comparison whose factor can change names: `model`, `settings`, `glossary`, `preprocessing` or `revision`. It compares the two arms of one registered request on the same hidden reference, so both sides see the same occurrences in the same order.

A word error rate cannot answer this question. A correct name that differs from the reference spelling counts as an error whichever spelling it uses, so a fix and a fresh mistake move the rate in the same direction. Equal rates therefore hide swapped names, and a single total hides an arm that fixed two and broke two.

## The unit: one reference occurrence

An occurrence is one listed name, spelled exactly as the reference spells it, once per appearance in playback order, after the NFKC and whitespace normalization the scorer contract defines. Its identity is the name and its ordinal position within the episode. Occurrences are fixed by the registration; an arm cannot add one.

- The reference's own spelling is an accepted spelling by construction, since the occurrence is only listed when the reference has it. A candidate that writes a different accepted variant is not counted as carrying that occurrence; the alias list decides, and a term outside the list is reported separately as `outside_list`.
- A multi-token name counts once. It is carried only when every token aligns and spells exactly, so `Kin` for `Kin'emon` does not carry it.
- An occurrence whose aligned word the arm deleted is not carried. No separate penalty is added: the arm simply lacks it.

## What an arm carries

An arm carries an occurrence when the aligned candidate word at that position equals an accepted spelling exactly, under the scorer's case-sensitive comparison. A case-only difference does not carry it.

## The six counts

| Count | Meaning |
| --- | --- |
| Fixed | The baseline did not carry the occurrence and the candidate does |
| Broken | The baseline carried it and the candidate does not |
| Kept right | Both arms carry it |
| Kept wrong | Neither arm carries it |
| Inserted | The candidate writes an accepted spelling of a listed name where the reference has no occurrence, including in silence and in an added word |
| Net | Fixed minus broken minus inserted |

Report all six counts per show and pooled, with the occurrence denominator. A bare net is not a result.

**Insertions are their own count.** An inserted name is not a fixed occurrence and never cancels one silently; when a fix and an insertion fall on the same card, the pair is listed for reading rather than netted away. An arm that transcribes a sung name the reference omits inserts one.

## The arithmetic identity

Let `occurrences` be the reference occurrences, and `share` the exact-name measure the registered protocol already limits per show. Then, for any arm pair:

```text
(candidate share − baseline share) × occurrences = fixed − broken
```

The identity holds exactly because every occurrence is in one of the four states. It excludes insertions, which have no reference occurrence. Any implementation must reproduce it on the same inputs; a mismatch means the two arms were normalized or aligned differently, and the comparison is void rather than merely imprecise.

## Population floor

An episode with fewer than 20 reference occurrences of listed names is reported with its counts and marked narrow. Its counts still enter the pooled total, and its show row says the number rather than contributing a verdict. Without the floor, one episode with two names can drive a percentage.

## How a result may be used

- The lens never replaces the registered primary measure. Words, timing and presentation are judged elsewhere; names are judged here and by the exact-name share.
- A change may be described as improving names only when the pooled net is positive, no show breaks more occurrences than it fixes, and no show's net is worse than the registered tolerance. Otherwise the comparison is inconclusive, not favourable.
- The lens cannot justify a model, glossary or prompt change by itself. Pair it with the word result and the per-show rows that the protocol requires, and report both counts and shares.
- Never score a change against our own glossary instead. A name spelled differently in the reference is a different question (glossary agreement), and answering it here would credit a substitution the viewer does not see.

## Counted by hand

Ten reference occurrences: five kept right, two fixed, one broken, two kept wrong. The candidate also writes one name the reference does not have.

| State | Baseline | Candidate |
| --- | ---: | ---: |
| Kept right | 5 | 5 |
| Fixed | — | 2 |
| Broken | 1 | — |
| Kept wrong | 2 | 2 |
| Carried occurrences | 6 | 7 |
| Share | 60% | 70% |
| Inserted | — | 1 |

- The share rose 10 points. Ten percent of ten occurrences is one occurrence, and `fixed − broken = 2 − 1 = 1`, so the identity holds.
- The net is `2 − 1 − 1 = 0`, because the insertion is not a reference occurrence. The share and the net answer different questions, and both belong in the record.
- Reporting the net alone would call this arm a wash while it raised the visible share; reporting the share alone would hide the invented name.

## Origin

The four state counts and the insertion penalty follow the predecessor's name lens (`fixed`, `broken`, `inserted`, `missed`, `net`), and the scale of the effect is measured there: on three sources no repair arm beat no repair on word error, while pooled name nets moved by +3 to +16. Source [XenaRathon/DubTitlerr](https://github.com/XenaRathon/DubTitlerr) at `563c9b1`, GPL-3.0. No code is copied; the counting is restated against this project's scorer contract.
