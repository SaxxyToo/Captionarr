# Benchmark register

No Captionarr benchmark has been run. A predecessor result or a test with mocks cannot establish speech quality. Review the [quality requirements](../QUALITY.md) and register the experiment before tuning.

## Registered protocols

- [23 December 2026 · v2](2026-12-23-v2.md) defines the comparison design and the [separate listening study](2026-12-23-v2.md#separate-listening-study).
- [Synthetic example v2](examples/synthetic-v2.json) · registration `synthetic-002` · SHA-256 `6cbae758233db417e284ddc98eaf276c355265ddd3575cd7f10f2cbfec6a355a`. This pins a preflight exercise only. No measured result or owner approval is implied.
- [Caption agreement v1](caption-agreement-v1.md) defines the timing and card targets. It adds no registration field.
- [Archived v1](2026-12-23-v1.md) · [synthetic example v1](examples/synthetic-v1.json) · registration `synthetic-001` · SHA-256 `061178da4041975736df2f5531c20412ad63b39aa82b0d4c3e0d300b5c1e74ec`.

## Run accounting

[Run accounting v1](run-v1.md) reconciles scheduled requests against reported build evidence. The [mixed synthetic run](examples/run-v1.json) deliberately includes incomplete work and exclusions. It is a test of the report format only.

## Reviewed comparisons

Append one dated row for each reviewed comparison.

| Run ID | Revision pair | Population and exclusions | Outcome | Record |
| --- | --- | --- | --- | --- |

Before planning a run, read [what DubTitlerr already tested](predecessor-results.md). Those results are leads and do not belong in this register.

## Record for each run

- Give the hypothesis, primary measure, approved tolerance and rejection rule fixed before comparison.
- Record paired commits, scorer, model, actual settings, glossary revision, device class and data split. Use synthetic show IDs. Keep raw inputs private.
- Reconcile requests, outcomes and score eligibility. Include reference-free checks separately.
- Report per-show deltas and denominators, uncertainty, blind playback preference, timing tails, false dashes, omissions, review burden, latency and cost.
- State failures, evidence limits, disposition, independent reviewer and rollback trigger. Link the issue and PR. Record disputed labels without deleting inconvenient results.
