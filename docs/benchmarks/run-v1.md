# Run accounting v1 · 23 December 2026

The [report command](../../tools/reconcile_run.py) checks whether both sides of each scheduled comparison have compatible build evidence. It reads a locked [v2 registration](2026-12-23-v2.md) and a run manifest. It does no scoring, media inspection or publication. Use synthetic examples in public. Keep real receipts, output digests and the mapping from opaque IDs to media private.

## Reproduce the mixed run

From the repository root, run the following with Python 3.11 or newer.

```sh
python3 -B tools/reconcile_run.py docs/benchmarks/examples/synthetic-v2.json docs/benchmarks/examples/run-v1.json --expect 6cbae758233db417e284ddc98eaf276c355265ddd3575cd7f10f2cbfec6a355a --run mock-01
```

Expect **exit 1** with a valid incomplete report. The [synthetic manifest](examples/run-v1.json) contains five observations and ten requests. Two deliveries completed on each arm. One pair qualifies as fresh and four pairs are excluded. No accuracy measurement follows from these counts.

| ID | Baseline | Candidate | Decision |
| --- | --- | --- | --- |
| u1 | Delivered | Delivered | One fresh headline pair, even with identical output |
| u2 | Delivered | Reused | Retained subtitle contributes zero new pairs |
| u3 | Held | Failed | Exclude from audio only |
| u4 | Skipped | Cancelled | Exclude from originals |
| u5 | Pending | Delivered | Missing reference and pending baseline are both visible |

Run the failure and recovery checks separately.

```sh
python3 -B -m unittest -v tests.test_reconcile_run
```

The reset test keeps the [fixture](../../tests/fixtures/episodes/README.md) delivery digest fixed. Set the u1 candidate outcome to `reused` and remove its delivery receipt. This leaves zero fresh pairs. Restore the verified receipt from the example and the count returns to one. Remove the entire candidate result instead and the command exits 2 with `missing_result`. The fixture supplies the earlier subtitle bytes. All build and verification events are simulated.

## Evidence from the producer

Schedule a unique opaque run ID and freeze the registration digest independently before execution. Supply those values as `--run` and `--expect`. Never take the expected values from the result being audited. Do not reuse a run ID after a reset.

Use schema `captionarr-run-v1` with `registration_sha256`, `run` and `results`. The registration determines the requests. Every member of the evaluation split needs one result per arm, including originals, audio-only cases and items without a reference. Collapse attempts into one current outcome per request. Represent work still in progress explicitly.

Each result contains `id` (registered observation), `arm` (baseline or candidate) and `outcome` (delivered, reused, held, failed, skipped, cancelled or pending). Only delivered results include a `delivery` object. A retained file, old stamp or unknown historical origin cannot supply a new delivery. Use the actual outcome, such as reused for a retained output or held when verification prevents publication. Never invent missing evidence.

| Receipt fields | Required meaning |
| --- | --- |
| `published_for` | Successful verified publication for the exact request, encoded as `run/arm/id` |
| `profile`, `hardware` | Actual resolved arm profile and hardware ID matching the registration |
| `source`, `dub`, `condition` | Registered cut, performance and input condition for this observation |
| `input_sha256` | SHA-256 of `episode.mkv` in the isolated input package before arm-specific processing; the same file field the packager records for that input |
| `mode`, `decoded_for` | Fresh speech recognition for this exact request, or replay of recorded words with a null decode request |
| `transcript`, `words_sha256` | Immutable production event ID and digest of the recorded word evidence |
| `published_sha256`, `installed_sha256` | Digest of bytes published and independent read-back from the destination, which must match |

Use lowercase 64-digit hexadecimal digests. Record each arm from its own evidence. The producer must verify origin, isolation, publication and installed bytes before issuing receipts. This checker tests consistency of supplied records. It cannot authenticate a producer, discover false claims about execution, or reconstruct missing provenance. Keep reference lookups on the scorer side.

Receipts must not share evidence between different episodes or conditions. An `input_sha256` belongs to exactly one `source`, `dub` and `condition`, so the two arms of one request may share it and two conditions of one source may not. A `words_sha256` or output digest may appear for two conditions of one source and dub, never for two different sources or for two dubs of one source. A words or output digest equal to its own `input_sha256` is impossible evidence. Any of these exits 2 with `input_reused`, `words_reused`, `output_reused` or `digest_reused`, including for an unreferenced observation or a pair whose other arm was not delivered. An empty delivered subtitle still needs its own output bytes; if two episodes could produce identical empty bytes, report them as not delivered rather than reusing a digest.

An episode the candidate holds, fails, skips, cancels or leaves pending is excluded from its pair and, for a referenced observation, makes the run incomplete. Do not drop it from the manifest: removing a hard episode would flatter the candidate.

Fresh comparisons require two separate decode events for that run. Text replay requires the same transcript revision and recorded words on both sides. In either mode, an arm that used the other mode is excluded. A conflicting source, output or transcript invalidates the report. Timing, presentation, annotation and statistical requirements remain separate checks under the protocol.

## Reading the report

- **Exit 0** means every referenced pair qualifies and no request remains pending. A terminal unreferenced observation remains diagnostic. This status grants no quality verdict.
- **Exit 1** means the ledger reconciles but a referenced pair is excluded or work remains pending. Keep the report and investigate each reason before comparing results.
- **Exit 2** means invalid input. No partial report is emitted. Standard error gives a code such as `duplicate_result`, `unexpected_result`, `decode_mismatch`, `input_mismatch`, `output_mismatch`, `input_reused`, `words_reused`, `output_reused` or `digest_reused`. Correct the export from independent evidence and retain the original for audit.

In `captionarr-report-v1`, each arm's outcome counts sum to its requested count. Completed counts verified deliveries only. Each pair has both outcomes, its pool, condition, eligibility and all exclusion reasons. In each summary, eligible plus excluded equals requested, and fresh plus replay equals eligible. Use `by_pool.headline` for the planned translated comparison. The totals cover all pools and cannot be used as the headline population.

This format adds no storage migration. The archived registration example remains available through [preflight](../../tools/check_protocol.py) only. Preserve the exact registration, manifest and report together with the reviewed revision for any authorized run.
