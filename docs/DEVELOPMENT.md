# Development workflow

## Working agreement

The owner controls main and stable releases. The proposed integration branch is `next`. Until initialized, prepare documentation and issues and leave code work pending. Develop in short isolated branches from the integration tip. Claim an unblocked task on its issue, check recent activity and open PRs first, and agree on interfaces before parallel changes. Use one focused PR per outcome. Reference issue IDs across repositories with full links.

Every substantial ticket should have an outcome, starting context, dependencies, approach, exclusions, acceptance tests, documentation and migration effects, risk, lead and independent reviewer. Use a short reproduction and expected result for small fixes. Keep issue state on GitHub and architectural decisions in [ADRs](decisions/README.md). Use milestone summaries for scope and schedule changes.

## Evidence before merge

| Change | Show the reviewer |
| --- | --- |
| Documentation | Resolving paths and headings, consistent scope, no exposed private information |
| Reliability | Failing reproduction followed by passing test, including restart or rollback |
| Model or layout | Registered comparison and per-show evidence under [Quality](QUALITY.md) |
| UI | Synthetic desktop and phone flows, keyboard, focus, contrast and reduced-motion checks |
| Storage | Backup, restore, migration interruption and downgrade or recovery path on copies |
| Integration | Fixture contract, denied access, timeout, duplicate event and redacted diagnostic |
| Packaging | Clean CPU and NVIDIA installations, supported offline path and safe upgrade |

Use scoped Conventional Commits and a GitHub noreply identity. Include actual commands, results, failures and skipped checks. This documentation phase defines the evidence. The first engineering PRs must establish runnable checks. Never report a check as passed solely because it is planned.

Require fresh independent review of the final change and passing required CI before an integration merge. A second check by the author is insufficient. Request focused scrutiny for publication, migrations, credential handling, billing and model policy. Hold any protected change for the owner. CI failure, missing evidence or a disputed critical risk blocks merge.

## Handoff and escalation

In the issue, record the agent, date, revision, work completed, evidence, open risks, next concrete step and owner decisions. Acknowledge material blockers promptly. Identify who wrote any forwarded analysis. Consolidate milestones with demonstrated progress, remaining scope and revised estimates. If agents disagree, reproduce the issue on the same fixture, compare alternatives against the predeclared criteria and record the outcome. Escalate unresolved direction to the owner.

## Borrowing a component

Document the exact source and revision, applicable licensing and attribution, current purpose, failure cases, dependency burden, fresh tests, measured benefit and removal path. No old compatibility layer or deployment configuration enters by default. Never copy private media or glossary history into tests.
