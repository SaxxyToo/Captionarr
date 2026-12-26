# Remote providers

A contract for the optional remote services a caption run may use: remote speech recognition, remote text repair and remote name decisions. Local models are the default and the offline installation must work without contacting any service. Everything below applies only after an operator enables a provider, and [decision 0004](decisions/0004-evidence.md) already requires approved data categories, cost limits and a fallback order.

The rules are contracts, not vendor choices. No provider is selected here, no cap is set here, and no paid call is authorized by this page. Cap values and any named paid test remain owner decisions under [the roadmap](ROADMAP.md).

## Admission before the first request

A provider is admitted in this order, and no step may be skipped or reordered:

1. **Consent.** Enabling a provider is an operator action that names what leaves the machine. It is a permission in [`captionarr/sharing.py`](../captionarr/sharing.py), one for each recipient and purpose, and it is looked up before every connection. Toggling it on is never inferred from a missing model, a failed download or a faster estimate.
2. **Declared price and a limit.** A provider whose cost per request is undeclared is refused, and so is a paid provider with **no spending limit set**. Both are required for paid work; there is no state in which a price is known and a limit is not.
3. **Reservation.** The cost is reserved before anything is sent, and the estimate is shown to the operator before the run starts.
4. **Capability probe.** A short synthetic clip is sent and the answer inspected. Only after this may episode audio follow.

Probe and capability rules:

- **Speech needs word-level times.** A speech service is admitted only when the probe proves it returns word-level times. A service that returns segment or whole-file text only is refused **for the speech stage** — unless it is paired with a registered local aligner, which is its own admission with its own measurement ([below](#text-only-services-and-alignment)). This matches [the architecture](ARCHITECTURE.md): "word times or a registered aligner".
- **The probe is a real call, and that is what the order above is for.** It needs consent, a declared price and a limit, then a reservation, and whatever the provider bills for it counts in the ledger. An earlier draft of this page said the probe bills nothing while the cost section counted it; the cost section was right.
- **Probe reuse is bound to a configuration identity**, not to the provider name. The identity covers the endpoint, the model revision, the timing mode (word-level or segment-only), and every request setting that can change the answer. Reusing a cached probe across any change in those fields is refused: switching a provider from a word-time model to a text-only one, or changing its endpoint or timestamp mode, leaves the old probe's key unchanged while the service is different, and the next episode would be sent on an unprobed configuration. A change means a fresh probe, in the order above.
- **Probe outcomes are cached** per configuration identity and never written into an output, a published file or a support bundle.
- **Identity recorded.** Provider, model, decoder or prompt version, the configuration identity and the requested parameters are part of the evidence for the run, not a log line only.

## What may leave the machine

Send the minimum needed for the stage:

- **speech:** the selected dub recording, cut into pieces;
- **repair:** the heard words of a doubtful range — at most the registered neighbour scope, 12 words each side and never past the end of the sentence (`repair.py`, `AROUND = 12`) — the candidates offered, the reason for doubt, and **at most two lines of a translated subtitle, the ones shown at the same moment as the doubtful words** (`repair.py`, `LINES = 2`). That is subtitle text leaving the machine — never a line of a reference caption, which is banned absolutely below — and operator consent names it. Nothing further is translated or sent.
- **names:** the term, its candidates and a **public catalogue identifier** for the show (for example an AniDB, AniList or Wikidata id).

Never send a hidden reference caption, another episode, a local library identity — a path, an item id, a file name, a hostname or an email. The reference ban is absolute and is checked before a request is built, not after. The distinction that matters for names: a public identifier that anyone can look up is allowed; anything that identifies *this* installation or *this* file is not.

## Cost

- **Reserve, then settle.** A reservation is written before the request and replaced by the reported cost afterwards. A failed request that may have been billed keeps its reservation; the charge is reconciled before any retry, and an uncertain charge is never retried blind.
- **Limits per episode, day and month.** Enforcement survives a restart, a concurrent worker and a resumed job. Two workers cannot both spend the last unit of a limit.
- **The first ledger is created on purpose.** Enabling a provider creates its ledger as an explicit, visible step. After that, a missing, unreadable or corrupt ledger is a **fault**: paid work is refused, and nothing is reset to zero. Without this, either a new installation can never spend or the only way out is a silent reset, which is the thing the rule forbids.
- **Count what was billed.** Failed requests, a setup probe and a retried piece all count when the provider bills them. If a provider bills both attempts, both charges are recorded; the rule is that one charge is never recorded twice, not that a retry is free.
- **Unpriced means held.** Work that cannot be priced, or that has no limit covering it, is held — never guessed at, never sent on the assumption that it is cheap.

## Credentials

- A key is read from a named environment variable or the vault, never from a query string, a URL, a subtitle file or a command line.
- Keys are write-only in settings, masked in diagnostics, and absent from logs, caches, crash reports, support bundles and published files. A test asserts that a failing provider cannot leak the key it was given.
- Changing the endpoint or the provider clears the stored key unless a new one is entered in the same save.
- Provider endpoints accept https, and plain http only to a loopback or private address. Link-local and cloud metadata addresses are refused.

## Failure, retry and fallback

| Class | Example | Required behaviour |
| --- | --- | --- |
| Setup | probe fails or is missing, model unknown, price or limit undeclared | Refuse before any episode is sent. A probe that was sent and billed is still a probe charge |
| Transient — known not to be billed | connection refused, DNS failure, TLS failure before dispatch, 429 where the provider states it does not charge | Bounded retries with backoff; then the episode is left undone and retried on the next pass |
| Permanent | 401, 403, 404, unsupported mode | Stop the stage, keep the episode's work, show the reason, do not retry in a loop |
| Billable or uncertain | response lost after dispatch, including a timeout, a 5xx, or a dropped connection once the request was sent | Reconcile the charge first; never re-send as if the first attempt were free |

**A timeout is not transient.** The request was sent and the answer may exist and be billed; the outcome is unknown, not absent. Only failures that provably happened **before** the request reached the provider may be retried as free, which is why the transient row is limited to those. This is [AGENTS.md](../AGENTS.md)'s "no silent retry of an uncertain charge", made specific.

- **No silent fallback.** The arm that produced a result is recorded per episode. Falling back to a local model is a registered order that satisfies consent, budget and quality; when it runs, the episode says so.
- **Unknown is not clean.** A provider that reports no confidence yields `unknown` confidence and missing fields, not full confidence. Unknown confidence never selects a repair target as if it were confident.
- Repeated failures of one provider stop that show's stage and leave it undone, rather than stopping the whole library, and the stop is visible.

## Evidence and reuse

- A result records the engine, model revision, the configuration identity, decoder parameters, the prompt as dispatched, and the confidence source (`word`, `partial` or `none`).
- Recognition identity is a digest of the sound **and** every input, so changing backend, model, preprocessing or prompt never reuses another engine's words. A resumed run continues only where the identity, the recording and the piece bounds still match.
- Times are stored as returned, from the start of the audio stream. Anything that decodes the audio must preserve its gaps, or every later time is wrong.
- A cached pass carries its missing fields explicitly, so a replay never silently restores a default that the original did not have.

## Text-only services and alignment

A service that cannot return word times may still support repair, but it cannot produce a transcript:

- its output is marked text-only, with no speech times;
- cues derived from it need a registered local aligner, and the alignment result is marked as such;
- the aligner is admitted only after measurement against a set with real word times, with its own error figures, before any episode uses it;
- until then, a text-only result may inform a doubtful range and may not become the transcript a render is built from.

The same rule is stated in the admission section above and in the architecture, and all three say one thing: **word times, or a registered measured aligner.**

## Offline and removal

- Disabling every provider returns the installation to local-only operation with no service contact. Work that required a provider is held with a reason, not silently rebuilt locally.
- Removing a provider removes its key, its cached probe results and its unpriced work from the queue, and leaves completed episodes untouched. **Its cost records and any open reservation are kept until they are settled** — a removal is not a way to forget a charge, and a reservation that is still open is reconciled or released explicitly, never discarded.
- A backup, restore or migration never carries a provider key into a log, a manifest or a published artifact.

## What the operator must see

Before a run: the estimated cost and the provider that will be used. During a run: which stage is remote. After a run: cost per episode, spend so far for the day and month, whether a fallback ran, and the reason for the last failure. Spend is reported by provider and by month, and a limit that was reached is stated as reached, not as a failure. Enabling a provider creates and shows its ledger, so the first limit is visible before it is spent.

## Origin

These rules restate behaviour that the predecessor line built and tested: a provider seam that refuses a service without word times, a monthly limit enforced across restarts and concurrent workers, a ledger that refuses rather than resets, explicit unknown confidence, recorded backends and opt-in fallback. Source [XenaRathon/DubTitlerr](https://github.com/XenaRathon/DubTitlerr) at `563c9b1`, GPL-3.0. No code is copied; the obligations are restated against this project's own records in [the architecture](ARCHITECTURE.md).
