# Remote providers

A contract for the optional remote services a caption run may use: remote speech recognition, remote text repair and remote name decisions. Local models are the default and the offline installation must work without contacting any service. Everything below applies only after an operator enables a provider, and [decision 0004](decisions/0004-evidence.md) already requires approved data categories, cost limits and a fallback order.

The rules are contracts, not vendor choices. No provider is selected here, no cap is set here, and no paid call is authorized by this page. Cap values and any named paid test remain owner decisions under [the roadmap](ROADMAP.md).

## Admission before the first request

- **Capability probe.** A speech service is admitted only after a probe on a short synthetic clip, run before any episode audio is sent, proves it returns word-level times. A service that returns segment or whole-file text only is rejected for the speech stage. Probe outcomes are cached per provider, clip digest and decoder identity, and are never written into an output, a published file or a support bundle.
- **Declared price.** A provider with no declared cost per request is refused while a spending limit is active. The estimated cost is shown before a run starts.
- **Explicit consent.** Enabling a provider is an operator action that names what leaves the machine. Toggling it on is never inferred from a missing model, a failed download or a faster estimate.
- **Identity recorded.** Provider, model, decoder or prompt version, and the requested parameters are part of the evidence for the run, not a log line only.

## What may leave the machine

Send the minimum needed for the stage:

- speech: the selected dub recording, cut into pieces;
- repair: the heard words of a doubtful range, at most the registered neighbour scope, the candidates offered, the reason for doubt, and no translation of the answer track beyond what the repair contract already allows;
- names: the term, its candidates and the show identifier.

Never send a hidden reference caption, another episode, a library identity, a hostname, a local path or an email. The reference ban is absolute and is checked before a request is built, not after.

## Cost

- **Reserve, then settle.** A reservation is written before the request and replaced by the reported cost afterwards. A failed request that may have been billed keeps its reservation; the charge is reconciled before any retry, and an uncertain charge is never retried blind.
- **Limits per episode, day and month.** Enforcement survives a restart, a concurrent worker and a resumed job. Two workers cannot both spend the last unit of a limit.
- **Refuse, do not reset.** An unreadable, corrupt or missing ledger refuses paid work rather than starting again from zero.
- **Count what was billed.** Failed requests, a setup probe and a retried piece all count when the provider bills them. A retry never turns one requested item into two settled charges.
- **Unpriced means held.** Work that cannot be priced is held, not guessed at.

## Credentials

- A key is read from a named environment variable or the vault, never from a query string, a URL, a subtitle file or a command line.
- Keys are write-only in settings, masked in diagnostics, and absent from logs, caches, crash reports, support bundles and published files. A test asserts that a failing provider cannot leak the key it was given.
- Changing the endpoint or the provider clears the stored key unless a new one is entered in the same save.
- Provider endpoints accept https, and plain http only to a loopback or private address. Link-local and cloud metadata addresses are refused.

## Failure, retry and fallback

| Class | Example | Required behaviour |
| --- | --- | --- |
| Setup | probe fails, model unknown, price undeclared | Refuse before any episode is sent; nothing is billed |
| Transient | timeout, 429, 5xx | Bounded retries with backoff; then the episode is left undone and retried on the next pass |
| Permanent | 401, 403, 404, unsupported mode | Stop the stage, keep the episode's work, show the reason, do not retry in a loop |
| Billable or uncertain | response lost after the request | Reconcile the charge first; never re-send as if the first attempt were free |

- **No silent fallback.** The arm that produced a result is recorded per episode. Falling back to a local model is a registered order that satisfies consent, budget and quality; when it runs, the episode says so.
- **Unknown is not clean.** A provider that reports no confidence yields `unknown` confidence and missing fields, not full confidence. Unknown confidence never selects a repair target as if it were confident.
- Repeated failures of one provider stop that show's stage and leave it undone, rather than stopping the whole library, and the stop is visible.

## Evidence and reuse

- A result records the engine, model revision, decoder parameters, the prompt as dispatched, and the confidence source (`word`, `partial` or `none`).
- Recognition identity is a digest of the sound **and** every input, so changing backend, model, preprocessing or prompt never reuses another engine's words. A resumed run continues only where the identity, the recording and the piece bounds still match.
- Times are stored as returned, from the start of the audio stream. Anything that decodes the audio must preserve its gaps, or every later time is wrong.
- A cached pass carries its missing fields explicitly, so a replay never silently restores a default that the original did not have.

## Text-only services and alignment

A service that cannot return word times may still support repair, but it cannot produce a transcript:

- its output is marked text-only, with no speech times;
- cues derived from it need a registered local aligner, and the alignment result is marked as such;
- the aligner is admitted only after measurement against a set with real word times, with its own error figures, before any episode uses it;
- until then, a text-only result may inform a doubtful range and may not become the transcript a render is built from.

## Offline and removal

- Disabling every provider returns the installation to local-only operation with no service contact. Work that required a provider is held with a reason, not silently rebuilt locally.
- Removing a provider removes its key, its cached probe results and its unpriced work from the queue, and leaves completed episodes untouched.
- A backup, restore or migration never carries a provider key into a log, a manifest or a published artifact.

## What the operator must see

Before a run: the estimated cost and the provider that will be used. During a run: which stage is remote. After a run: cost per episode, spend so far for the day and month, whether a fallback ran, and the reason for the last failure. Spend is reported by provider and by month, and a limit that was reached is stated as reached, not as a failure.

## Origin

These rules restate behaviour that the predecessor line built and tested: a provider seam that refuses a service without word times, a monthly limit enforced across restarts and concurrent workers, a ledger that refuses rather than resets, explicit unknown confidence, recorded backends and opt-in fallback. Source [XenaRathon/DubTitlerr](https://github.com/XenaRathon/DubTitlerr) at `563c9b1`, GPL-3.0. No code is copied; the obligations are restated against this project's own records in [the architecture](ARCHITECTURE.md).
