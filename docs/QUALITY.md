# How Captionarr earns a release

Aim to match professional timing and readability and exceed professional captions in fidelity to the actual English performance. The following are targets. Captionarr has no measured baseline yet.

| Primary measure | First milestone | Long-term research |
| --- | ---: | ---: |
| Word error rate by ear, lower is better | ≤3% | ≤2% |
| Exact names | ≥98% | ≥99% |
| Sentence-ending punctuation F1 | ≥95% | ≥97% |
| Comma F1 | ≥90% | Maintain or improve |
| Capitalization on aligned words | ≥98% | Maintain or improve |
| Eligible speaker changes shown separately | ≥95% | ≥98% |
| Presentation compliance | 100% | 100% |
| Subtitle starts within 0.25 s of the caption | ≥80% | Not set |
| Subtitle ends within 0.25 s of the caption | ≥65% | Not set |
| Card breaks in the right place, F1 | ≥89 | Not set |
| One-word cards, a range | 5.5–7.5% | Not set |
| Cards on screen under 1 s | ≤4% | Not set |

The first column is a set of quality milestones. Before candidate testing, the owner approves the release thresholds and material regression tolerances. No numeric target alone authorizes a release. Keep failures visible, including material omitted from a score.

**The targets apply to the setup with AI repair** (owner decision, 24 December 2026). Working fully offline may mean no repair model, so measure and report that setup separately, by the same rules, and promise no numbers for it. Presentation compliance stays 100% in both. Name the setup beside every result and never pool the two.

**Timing and card breaks have targets** (approved by the owner, 23 December 2026). The goal is that a viewer cannot tell these subtitles from professional ones. The last five rows compare with hidden official dub captions, on shows not used for tuning, and are counted by [caption agreement v1](benchmarks/caption-agreement-v1.md). Presentation compliance is a safety check and says nothing about likeness.

They are a judgment, a clear step above the [predecessor](benchmarks/caption-agreement-v1.md#the-predecessor-by-these-rules), which reached 77.1%, 59.8%, 85.3, 6.4% and 4.4% by the same rules on shows it was tuned on. The captions themselves had 7.1% one-word cards and 3.6% under a second. How closely two professional versions agree is unknown. If that is measured, bring it to the owner before changing a target.

**Words are measured in two ways** (owner decision, 23 December 2026). The word targets above are judged by ear, by checking a private set of clips against the audio. Versions are compared by scoring them against hidden reference captions. That is automatic, but it counts the captions' own mistakes against us. Name the method beside every number and never compare one with the other.

## Evaluation protocol

1. Register input population, scoring version, reference provenance, normalization, thresholds, hardware, preprocessing, model versions, glossary snapshots and hypothesis. Split development, validation and unseen shows by franchise where practical. Include genres, studios, eras, speech densities, stereo and surround, material with and without translations, originals, multiple dubs and unusual cuts.
   - **Layout may learn from the official dub captions of development shows:** where cards break, how lines wrap and how long a card stays. Words, names and speakers never may. Captions of validation and unseen shows never train anything.
   - A score on a show that layout learned from is a development result. Say so beside the number.
2. Isolate the answer track before probing for names, voices, timings or any other derived inputs. The headline run sees English dub audio and an English translation of the Japanese audio. Score other conditions separately. Keep reference-free production estimates out of gold results.
3. Count every requested item once as delivered, reused, held, failed, skipped, cancelled or pending. Report eligible pairs and exclusions separately. Compare like for like, including a fresh decode versus text replay. A reset, old stamp or unchanged bytes alone cannot establish a build. Compare historic and new evidence independently.
4. Publish aggregate and per-show paired changes, sample sizes, uncertainty and exclusions. Require meaningful improvement in the declared objective. Investigate individual regressions, reject material harm and repeat uncertain comparisons. Do not remove outliers after viewing the results. Report disputed reference errors separately and audit by ear on a private set.
5. Evaluate new timing and layout against speech boundaries, professional references and randomized blind playback. Include fast jokes, interruptions, overlapping speakers, scene cuts, silent signs and competing lyrics. Hide version labels until the preference and reason are recorded. A formatting score cannot substitute for listening.

## Metric definitions

Word error is substitutions plus deletions plus insertions divided by reference words after shared case and punctuation normalization. Count every displayed dialogue word, including invented words in silence. The reference is the audio for the targets and the hidden captions for comparing versions. Report deletions and insertions separately, then verify suspected missing speech and hallucinations by ear. An insertion alone does not prove invention. Measure exact reference-name occurrences using a fixed, disclosed alias list. Report unknown terms separately. Decompose a paired comparison into [fixed, broken and kept occurrences](benchmarks/name-lens-v1.md), with insertions counted in each arm; the net equals the change in the exact-name share, and the insertion counts are what the share cannot show.

Measure sentence and comma placement on aligned words with precision, recall and F1. For speaker separation, count reference changes where both sides have recognized speech. Report the denominator, false dashes among proposed dashes and missing sides separately. Use the earlier 10% false-dash bound as a diagnostic starting point pending release calibration.

Record median and tail onset and offset errors, drift over runtime, segmentation agreement, one-word cards, reading-speed distribution, collisions, overlaps and cue validity. Start with the inherited checks of at most two lines, 42 characters per line, 20 frames to seven seconds and two-frame gaps at the source frame rate. Track cues above 20 characters per second. Record unavoidable exceptions and preserve the actual words. Establish timing and segmentation thresholds in the first benchmark protocol before selecting winners.

Measure corrections, review time, holds, runtime by stage, storage growth, peak resources, retries, provider calls and cost. Without a reference, report explained estimates of speech confidence, completeness, glossary consistency, timing and readability. Allow unknown. Avoid an unsupported accuracy percentage.

## Publication decisions

| Case | Required response |
| --- | --- |
| Complete compatible output with minor doubt | Publish and expose the specific optional review |
| Significant omissions, repetitions, hallucinations or drift | Attempt bounded evidence-based recovery. Hold persistent failures. |
| Bad format, wrong dub, incomplete processing or conflicting edits | Block publication and show corrective action. An editor can repair and resubmit. |
| Missing owned export | Restore verified compatible bytes when available. Otherwise explain the minimum rebuild. |
| Outside modification or uncertain delivery | Preserve observed bytes and pending evidence. Compare before reconciliation. |

A hold keeps the last verified compatible output available. For a changed cut, preserve old bytes separately and make the incompatibility visible. Never treat them as a valid new delivery. An override can dismiss only a noncritical warning.

## Release evidence

Require the agreed 1.0 scope, approved thresholds, unseen-program results, real installations, fault injection, a verified isolated restore, blind playback, inspection of the first-run and editor flows and owner approval. For an authorized pilot, start with the legacy safeguard of fewer than 2% held and no show worse on words or names. Resolve all requested episodes, disclose unscoreable items and stop on integrity failure. Release evaluation and permission to operate any real library are separate decisions.

[Dated comparison protocol](benchmarks/2026-12-23-v2.md) · [Benchmark register](benchmarks/README.md) · [Milestones](ROADMAP.md)
