# Name lens v1 · 24 December 2026

How a paired comparison shows what happened to names. It counts the reference-name occurrences one arm **fixed**, **broke** or **inserted**, using the same occurrences, alias list, normalization and alignment that the [scorer contract](2026-12-23-v2.md#scorer-contract) already fixes. It is a lens on a comparison, never a target of its own.

The protocol fixes the occurrences, the alignment and the exact-name share; this page fixes the counting, so a study that reports the lens beside its primary metric adds no registration field. **Two rules here are not from the protocol:** the 20-occurrence population floor and the interval on the pooled net are choices made on this page, and it says so where they appear. A study that makes the lens the primary metric needs a new protocol version.

[The scorer](../../tools/score_captions.py) computes the counts for one episode with its `names` command, and a study's totals, intervals and show decisions with `pool-names`. Its tests reproduce the arithmetic identity below on synthetic data.

**Corrected on 24 December 2026** ([#127](https://github.com/saxlabdev/Captionarr/issues/127)): this page first called the interval on the pooled net the protocol's own test. The protocol defines its pooled interval for word error only. The counting rules did not change.

## When it applies

Use it for any registered comparison whose factor can change names: `model`, `settings`, `glossary`, `preprocessing` or `revision`. It compares the two arms of one registered request on the same hidden reference, so both sides see the same occurrences in the same order.

A word error rate cannot answer this question, for three reasons visible in the scorer's own normalization: it mixes names with every other word, so one name is one error among hundreds; it compares lowercased text with punctuation stripped, so a capitalisation fix is invisible and an apostrophe **style** change (curly against straight) is too — though adding or removing an apostrophe changes the word and does move word error, since the scorer reads `Kin'emon` and `Kinemon` as different words; and it counts an accepted variant as an error whenever the reference chose the other spelling. A fix that matches the reference does lower word error by one, but a fix that uses a different accepted spelling leaves it unchanged, and a fresh mistake cancels it. The rate therefore hides both a swap (one fixed, one broken) and an arm that fixed two and broke two.

## The unit: one reference occurrence

An occurrence is found exactly as [`score_names`](../../tools/score_captions.py) finds it, not by a separate rule of this page. Its identity is the name and its ordinal position, and the registration fixes the set; an arm cannot add one.

- **Matching the reference.** The reference's words are scanned left to right and tried against the alias list **longest span first**, and the first size that matches is taken; the matched words are consumed so one name cannot count twice. Any accepted spelling matches, canonical or alias, so a reference that writes an alias still creates an occurrence of that canonical name.
- **Carrying it.** The candidate side is the scorer's aligned span: **every candidate word from the first to the last alignment entry of the reference match**, in order. Reference words that align to nothing contribute nothing, and candidate words the arm added **between** those entries are **included**. The span may therefore be shorter or longer in words than the reference's. The occurrence is carried when the joined candidate text equals an accepted spelling of **the same** name.
- **An added word inside a name breaks the carry.** With `{"Mira Vale": ["Mira"]}`, the candidate `We saw Mira uh Vale today` has a span joining to `Mira uh Vale`, which is no accepted spelling, so the occurrence is not carried — the scorer reports it as not exact. This is recorded because reading the rule as "the words the reference points at" would claim a carry the scorer does not give, and the identity would break.
- **Unequal lengths are carried.** With `{"Mira Vale": ["Mira"]}`, a reference `We saw Mira Vale today` against a candidate `We saw Mira today` counts one occurrence and carries it, and the reverse does too, because `Mira` is a listed accepted spelling and the span joins to it. This is the scorer's measured behaviour, and the identity below depends on it.
- **Case and possessives.** Comparison is case-sensitive on the spelling as the list gives it, after the contract's NFKC and whitespace normalization, with a possessive ending stripped. A case-only difference does not carry an occurrence.
- **Deletions.** An occurrence whose aligned span is empty is not carried. No separate penalty is added: the arm simply lacks it.
- **Words outside the list.** A capitalised reference word that starts no listed occurrence is the scorer's `outside_list`. It is not an occurrence of this lens.

## What an arm carries

An arm carries an occurrence when the aligned candidate text of that occurrence's span equals **any** accepted spelling of the name — canonical or alias — under the case-sensitive comparison above. There is one rule, not two: a candidate writing a different accepted variant does carry the occurrence, and the alias list decides.

## The counts

Report every count per show and pooled, with the occurrence denominator and **both** insertion counts. A bare net is not a result.

| Count | Meaning |
| --- | --- |
| Fixed | The baseline did not carry the occurrence and the candidate does |
| Broken | The baseline carried it and the candidate does not |
| Kept right | Both arms carry it |
| Kept wrong | Neither arm carries it |
| Inserted — baseline | A match for a listed name in the baseline that realizes no reference occurrence (rule below) |
| Inserted — candidate | The same, for the candidate |
| Net | Fixed minus broken |

**How an insertion is found.** The scorer counts no insertions, so this is a rule of this page and it is written to mirror the scan the reference gets:

1. Scan that arm's words left to right over the accepted spellings, **longest span first**, exactly as the reference is scanned, and consume each match.
2. A match **realizes an occurrence** when any of its words lies inside the aligned span of a reference occurrence of the same name. The first match to do so takes that occurrence; one reference occurrence can be realized once.
3. Every other match of a listed name is an **insertion for that arm**. That covers a name the reference never has, a second match of a name whose occurrence was already realized, and a match in silence.
4. Words outside the list are never insertions; they are the scorer's `outside_list`.

**Insertions are counted in both arms and never enter the net.** An insertion has no reference occurrence, so folding it into the net breaks the identity below and gives absurd results: two identical arms that each insert one name would net −1, and an arm that removes the baseline's invented name would get no credit. Reporting both counts and their difference beside the net gives the credit without touching the identity. An arm that transcribes a sung name the reference omits inserts one.

## The arithmetic identity

Let `occurrences` be the reference occurrences, and `share` the exact-name measure the registered protocol already limits per show. Then, for any arm pair:

```text
(candidate share − baseline share) × occurrences = fixed − broken
```

The identity holds exactly because every occurrence is in one of the four carried states, and because "carried" uses the same accepted-spelling rule the share uses. Insertions are outside it by construction. Any implementation must reproduce it on the same inputs; a mismatch means the two arms were normalized or aligned differently — or that the implementation re-aligned independently of the scorer, which is refused — and the comparison is void rather than merely imprecise.

## Population floor

**A choice made on this page, not a registered rule.** An episode with fewer than 20 reference occurrences of listed names is reported with its counts and marked narrow: its counts still enter the pooled total, and its show row says the number. It gives no verdict of its own, but a show is judged twice against the same tolerance: without its narrow episodes, and with all of them. **A show is clear only if both are clear.** It is worse if either shows a loss, and inconclusive otherwise. Without the first, a gain in a few names could hide a loss in the rest of the show. Without the second, a loss could hide in the narrow episodes. A show with fewer than two sources outside its narrow episodes stays inconclusive. The figure is a judgement to stop one episode with two names driving a percentage, and a reviewer may prefer to derive it from the registered per-show uncertainty instead.

## How a result may be used

- The lens never replaces the registered primary metric. Words, timing and presentation are judged elsewhere; names are judged here and by the exact-name share.
- **A change may be described as improving names only when two tests pass.** The first is a choice made on this page: a pooled net that is positive **with a franchise-resampling interval that excludes zero**; an interval that crosses zero, or cannot be computed, is **inconclusive**, not favourable. The second is the protocol's: no show is worse **on the share**, measured in percentage points against the registered per-show tolerance through the protocol's per-show decision — never by comparing a net count with a tolerance expressed in points. `pool-names` applies both tests and reports `passes`. Both intervals are drawn as [protocol v2](2026-12-23-v2.md#research-decisions) says: whole franchises for the net, whole sources for one show's loss. A show whose loss cannot be cleared, or an episode without a report, blocks a pass. It also gives the change of the pooled share in points, `gain_pp`, with its interval. That is for reading only and decides nothing.
- The lens cannot justify a model, glossary or prompt change by itself. Pair it with the word result and the per-show rows the protocol requires, and report both counts and shares.
- Never score a change against our own glossary instead. A name spelled differently in the reference is a different question (glossary agreement), and answering it here would credit a substitution the viewer does not see.

## Counted by hand

Ten reference occurrences: five kept right, two fixed, one broken, two kept wrong. Each arm writes one name the reference does not have; the baseline's is removed by the candidate, which adds its own.

| State | Baseline | Candidate |
| --- | ---: | ---: |
| Kept right | 5 | 5 |
| Fixed | — | 2 |
| Broken | 1 | — |
| Kept wrong | 2 | 2 |
| Carried occurrences | 6 | 7 |
| Share | 60% | 70% |
| Inserted | 1 | 1 |

- The share rose 10 points. Ten percent of ten occurrences is one occurrence, and `fixed − broken = 2 − 1 = 1`, so the identity holds.
- The net is `2 − 1 = 1`. The insertions are reported beside it, one each side, so an arm that removed an invented name and added another is credited for neither and penalised for neither.
- Reporting the net alone would hide both invented names; reporting the share alone would hide them too. The insertion row is what shows them.

## Origin

The four carried-state counts follow the predecessor's name lens (`fixed`, `broken`, `inserted`, `missed`, `net`), and the scale of the effect is measured there: on three sources no repair arm beat no repair on word error, while pooled name nets moved by +3 to +16. Source [XenaRathon/DubTitlerr](https://github.com/XenaRathon/DubTitlerr) at `563c9b1`, GPL-3.0. No code is copied; the counting is restated against this project's scorer contract. **Insertions are the one deliberate divergence:** the predecessor netted them, this page reports them per arm and keeps the identity exact.
