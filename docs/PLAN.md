# Captionarr 1.0 plan

The owner set this direction on 23 December 2026. The [product specification](../PRODUCT.md) describes behavior, the [roadmap](ROADMAP.md) orders delivery and [AGENTS.md](../AGENTS.md) sets authority. The milestones are engineering estimates. The product choices and approval boundaries stand until superseded.

## Goal

Build a dependable open-source companion for self-hosters who watch anime dubbed in English. Match professional subtitle timing and readability and aim for closer fidelity to the recorded dialogue. A viewer should rarely have to intervene beyond reviewing unusual glossary entries and occasional problem episodes.

## How to start

- Establish synthetic test cases, a common result format and an isolated comparison with the frozen 0.9.x line. Compare identical inputs. Measure differences before porting behavior.
- Build one complete path from import to verified local sidecar before expanding the interface or adding remote workers. Preserve known failure cases as tests. The prototype must explain what needs work, what is still playable and which evidence counts as a fresh build.
- Once the source, job, revision and delivery contracts are stable, proceed in parallel on accuracy, presentation, editing and library automation. Integrate at each demonstration. Stop and resolve contract conflicts before parallel changes corrupt state.
- Carry useful legacy work forward selectively. Each proposed port identifies its commit, license and attribution, maintenance cost, measured advantage and tests in the new system. Historical issue status confers no authority to implement or publish.
- Use a clean installation. No dependency on legacy state, automatic migration or legacy deployments. Leave prior copies available for comparison. Archive the original repository only after the owner approves and publishes a stable successor.

## Stable scope

Delivery includes guided install, CPU and NVIDIA paths, optional remote speech, offline processing, separate dubs, glossary downloads and local control, adaptive ASS output with optional SRT, scheduling, reliable publishing, distinctive responsive library views, advanced editing, comparison, diagnostics, recovery and integrations. See the [product](../PRODUCT.md) for exact behavior.

**After 1.0** consider training a specialized model on appropriately sourced material only after exhausting simpler gains and demonstrating substantial improvement on independent tests. Also defer a dedicated community site, SDH track, AMD and Intel acceleration, PostgreSQL, single sign-on, native desktop apps, broader media categories and distributed scheduling across machines. Keep a single administrator and optional remote speech endpoint in scope.

## Release decisions

Use development, beta and stable channels with pinned versions. Progress requires the evidence in [Quality](QUALITY.md), completed features, new-install tests, recovery drills, unseen programs and owner approval. Prior benchmarks belong to DubTitlerr. No predecessor score certifies Captionarr. No milestone automatically triggers media processing, paid work, deployment, merging to main or a release.

## Revisit a decision

Use the [decision index](decisions/README.md) for accepted choices, alternatives and triggers. Record unresolved questions on the owning issue. The first experiments must establish numeric regression tolerances and playback thresholds before comparing candidates. Never loosen a target because an experiment missed it.
