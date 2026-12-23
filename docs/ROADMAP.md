# Roadmap to Captionarr 1.0

**Planning baseline · 23 December 2026.** The week ranges below are initial estimates from engineering kickoff, assuming parallel work after the shared contracts stabilize. No release date is promised. Re-estimate at each demo using completed work, review lead time, unresolved risks and test capacity. Keep the next two milestones detailed. Change priorities through the documented decision process.

**First actions.** Begin C00 and C01 together. Agree on scoring and generate disposable inputs. C05 can begin when the fixture matrix exists. C02 and C03 proceed in parallel after both starting tasks. Require C04 and C06 evidence before implementing persistent state.

## Delivery order

| Milestone | Weeks | Depends on | Demonstration |
| --- | --- | --- | --- |
| M0 · Evidence and boundaries | 1–2 | None | Publish a reproducible synthetic comparison with hidden references removed, a known failure detected and all requests reconciled. |
| M1 · Durable episode state | 3–5 | M0 | On a disposable copy, identify a rename, reject a same-path replacement and restore one verified export after interruption. |
| M2 · First watchable episode | 6–9 | M1 | Import a sample, select its dub, transcribe, render ASS and verify playback. Repeat with no translated subtitles. |
| M3 · Speech, names and presentation | 10–15 | M2 | Compare baseline and candidate on unseen audio, fast dialogue, overlapping voices, signs and songs. |
| M4 · Installation and library | 6–14 | M1 contracts, M2 for live sample | On a fresh install discover a mixed library, approve one sample and find its actual publication from a phone. |
| M5 · Editing and restoration | 10–17 | M2, M4 shell, M3 for C53, C55 and C56 | Correct three of five occurrences, preview a reflow and compare a regenerated revision. Restore prior output. |
| M6 · Automation and integrations | 14–21 | M2, M4 contracts, M3 and M5 for C65 | Handle a duplicate download, a library upgrade, a paid-service outage and active streaming without losing work. |
| M7 · Beta and stable qualification | 22–26 | M3, M4, M5, M6 | Install, operate, upgrade and roll back in isolation. Run the agreed unseen tests and an owner-authorized pilot. |

The first complete playback demonstration is M2. Library work starts against agreed contracts while speech work progresses. Editing and automation converge before release qualification. Dependencies on individual issues take precedence over estimated weeks. If the schedule slips, defer optional experiments before relaxing data safety, caption fidelity or independent review.

## Implementation index

Each ID is a stable planning identifier. Search GitHub issues for it once the relevant batch has been opened. The proposed lead coordinates the task and must find an independent reviewer. Check for an active claim first.

The lead is a suggestion. Whoever takes a task says so in its issue.

**No paid calls before their safeguards.** Provider calls stay mocked until consent (C42) and spending limits (C61) are in place, unless the owner approves a named test and budget first. This includes repair in C22 and the comparisons in C32 and C33.

### M0 · Evidence and boundaries

**Exit test.** A mislabeled reference cannot reach a prompt or inflate the score.

| ID | Deliverable | Depends on | Suggested lead |
| --- | --- | --- | --- |
| C00 | Register the benchmark protocol before tuning | None | Codex |
| C01 | Build a synthetic episode and failure matrix | None | Hermes |
| C02 | Remove hidden captions before deriving any test inputs | C00, C01 | Claude Code |
| C03 | Reconcile every requested build and score pair | C00, C01 | Codex |
| C04 | Capture safe before-and-after evidence from the predecessor | C02, C03 | Hermes |
| C05 | Specify the planner and revision contracts | C01 | Codex |
| C06 | Establish independent checks and the first milestone review | C02, C03, C04, C05, C07 | Hermes |
| C07 | Build the registered scorer and [caption agreement](benchmarks/caption-agreement-v1.md), proven on known errors | C02, C03 | Claude Code |

C04 compares against the predecessor's frozen `main` at `68154488`, which has the newest layout. Its last release, `v0.9.1`, may serve as the known failure. The synthetic episodes are tones, so C04 shows state handling only and says nothing about caption quality.

### M1 · Durable episode state

**Exit test.** No stale result publishes, no pending evidence disappears and a compatible restore makes zero model calls.

| ID | Deliverable | Depends on | Suggested lead |
| --- | --- | --- | --- |
| C10 | Persist separate item, cut and performance identities | C05, C06 | Codex |
| C11 | Explain the least work needed for a requested action | C10 | Codex |
| C12 | Persist jobs and fence duplicate or superseded work | C10 | Hermes |
| C13 | Record actual recognition inputs and immutable word evidence | C10 | Claude Code |
| C14 | Publish one verified sidecar with crash recovery | C11, C12 | Hermes |
| C15 | Recover lost exports and protect external edits | C13, C14 | Codex |
| C16 | Prove a consistent backup and isolated restore | C15 | Hermes |

### M2 · First watchable episode

**Exit test.** A second run reuses compatible work. A changed performance receives a different output. Record quality and time.

| ID | Deliverable | Depends on | Suggested lead |
| --- | --- | --- | --- |
| C20 | Select English performances, exclude commentary and recognize [existing dub captions](decisions/0006-existing-captions.md) | C13, C16 | Claude Code |
| C21 | Run a resumable local speech pass | C20 | Claude Code |
| C22 | Assemble the smallest supported repair context | C21 | Claude Code |
| C23 | Render a playable ASS file from word evidence | C22 | Claude Code |
| C24 | Classify recoverable warnings and critical holds | C23 | Codex |
| C25 | Export SRT and a separate embedded video safely | C24 | Hermes |
| C26 | Demonstrate one episode from import to playback | C24, C25 | Codex |

### M3 · Speech, names and presentation

**Exit test.** Show per-show results, explained omissions, false dashes and blind playback. Hold on material regressions.

| ID | Deliverable | Depends on | Suggested lead |
| --- | --- | --- | --- |
| C30 | Resolve glossary terms by scope and authority | C26 | Claude Code |
| C31 | Select episode terms and show their sources | C30 | Claude Code |
| C32 | Detect gaps and request a bounded second listen | C26 | Claude Code |
| C33 | Compare audio treatments and constrained candidates | C32, C31 | Hermes |
| C34 | Separate overlapping voices and score false dashes | C26 | Claude Code |
| C35 | Optimize display rhythm and test scene boundaries | C26 | Claude Code |
| C36 | Show signs and lyrics as plain text at the top without covering dialogue | C33, C35 | Claude Code |
| C37 | Keep useful sign position and basic styling | C36 | Claude Code |

### M4 · Installation and library

**Exit test.** No unknown item runs automatically. Offline startup, role checks and folder probes pass.

| ID | Deliverable | Depends on | Suggested lead |
| --- | --- | --- | --- |
| C40 | Evaluate core API, events and the new UI shell | C10 | Codex |
| C41 | Package a standalone install and model manager | C10 | Hermes |
| C42 | Protect administrator access and data-sharing choices | C40 | Codex |
| C43 | Reconcile library discovery and mixed-folder rules | C11, C42 | Hermes |
| C44 | Guide a new operator through a safe sample | C26, C41, C43 | Codex |
| C45 | Build the dashboard, library and show inspector | C40, C43 | Codex |
| C46 | Expose safe settings, support bundles and storage recovery | C16, C42, C45 | Hermes |

### M5 · Editing and restoration

**Exit test.** The other two occurrences stay unchanged. No unapproved edit reaches the player. An ambiguous match goes to review.

| ID | Deliverable | Depends on | Suggested lead |
| --- | --- | --- | --- |
| C50 | Play synchronized video, waveform and word evidence | C26, C40 | Codex |
| C51 | Autosave an editable cue draft with undo and redo | C50 | Claude Code |
| C52 | Carry selected corrections across reflow | C51 | Codex |
| C53 | Review a selected span with assistance and safe publication | C51, C32 | Claude Code |
| C54 | Compare revisions and restore verified exports | C52, C53 | Codex |
| C55 | Preview corrections across selected episodes | C52, C31 | Claude Code |
| C56 | Review questionable glossary entries on a phone | C31, C45 | Codex |

### M6 · Automation and integrations

**Exit test.** One job per requested performance, no repeated settled charge and an honest player availability state.

| ID | Deliverable | Depends on | Suggested lead |
| --- | --- | --- | --- |
| C60 | Prioritize jobs and throttle competing stages | C12, C44 | Hermes |
| C61 | Reserve and reconcile provider costs across retries | C21, C42 | Hermes |
| C62 | Connect monitored imports and upgrades read-only | C43, C60 | Hermes |
| C63 | Confirm actual player visibility and playback activity | C45, C60 | Hermes |
| C64 | Deliver a versioned API and useful notifications | C42, C45 | Codex |
| C65 | Distribute reviewed community glossaries | C30, C42, C56 | Claude Code |
| C66 | Preview and moderate deliberate community submissions | C65 | Codex |

### M7 · Beta and stable qualification

**Exit test.** Reconcile every episode, show restore and playback evidence, resolve blocking regressions and obtain explicit owner approval.

| ID | Deliverable | Depends on | Suggested lead |
| --- | --- | --- | --- |
| C70 | Exercise supported installations and model upgrades | C36, C44, C46, C61 | Hermes |
| C71 | Test backups, quotas and publication failures end to end | C54, C55, C46, C61 | Hermes |
| C72 | Run the registered blind and unseen comparisons | C36, C54, C65 | Claude Code |
| C73 | Validate accessibility, privacy and integration boundaries | C55, C56, C62, C63, C64, C66 | Codex |
| C74 | Rehearse a reversible pilot on copied material | C70, C71, C72, C73 | Hermes |
| C75 | Preview selective upgrades and test rollback | C70, C71, C73 | Codex |
| C76 | Present the 1.0 evidence packet for owner approval | C74, C75 | Codex |

## Beyond the stable release

Evaluate specialized speech training, SSO, SDH, broader hardware and distributed work after the 1.0 evidence review. Prioritize only where evidence and demand justify the cost. The [plan](PLAN.md) records the full deferral list. The owner separately decides when to archive the legacy repository after stable publication.
