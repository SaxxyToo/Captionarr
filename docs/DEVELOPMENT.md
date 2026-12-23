# Development workflow

## Working agreement

The owner controls main and stable releases. The integration branch is `next`. Develop in short isolated branches from the integration tip. Claim an unblocked task on its issue, check recent activity and open PRs first, and agree on interfaces before parallel changes. Use one focused PR per outcome. Reference issue IDs across repositories with full links.

Every substantial ticket should have an outcome, starting context, dependencies, approach, exclusions, acceptance tests, documentation and migration effects, risk, lead and independent reviewer. Use a short reproduction and expected result for small fixes. Keep issue state on GitHub and architectural decisions in [ADRs](decisions/README.md). Use milestone summaries for scope and schedule changes.

## Run the pull request checks

Use Python 3.11 or newer with FFmpeg and FFprobe on the path. From the repository root run the following command.

```sh
python3 -B tools/check_ci.py
```

The [local check](../tools/check_ci.py) needs no downloads. It checks relative inline Markdown links and heading fragments in root documents, `.github`, `docs`, `tests` and `tools`. Use ATX headings (lines starting with a hash) and encode spaces in link destinations. The check ignores fenced examples and external URLs. It does not validate remote pages or implement every Markdown extension.

After links pass, the command discovers `test*.py` under the `tests` package and reports each test, the skip count and any expected failures. A failure, import error, skip, expected failure, empty discovery or undiscovered test module blocks the check. Every module directly in `tools/` except `check_ci.py` needs a companion `tests/test_<name>.py`, with a leading `check_` dropped from the name; a missing one fails. A test class in a file not named `test*.py` — including one whose base ends with `TestCase`, such as `IsolatedAsyncioTestCase` — also fails, because discovery never runs it. The episode suite also requires both media tools. A documentation-only checkout without a test directory or a known implementation reports that distinction explicitly. The current repository has a suite.

When given a base revision (`--base`, or `CHECK_CI_BASE` as the workflow does for pull requests), the check also compares the test module list with that revision. A module that disappeared fails unless the pull request title or body states its removal on a line of its own as `Removes test: tests/<name>.py` (or `Remove test: ...`); a mention in a sentence, command or list does not count. Editing the description does not start a new run, so push a commit after adding the line. Against a newer `next` than the branch contains, this also reports modules the branch lacks — merge `next` first. A revision that cannot be read fails the check.

The [GitHub workflow](../.github/workflows/synthetic.yml) runs the same command for pull requests into `next` and pushes to `next`. The runner checks out the event revision with full history, passes the pull request base SHA in `CHECK_CI_BASE`, and installs FFmpeg if missing before starting the local check. For a pull request, record the tested merge SHA and the reviewed head SHA separately. Review the logs for failures and skips. Recheck after changes. A local run alone cannot satisfy hosted checks or substitute for independent review.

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

Use scoped Conventional Commits and a GitHub noreply identity. Include actual commands, results, failures and skipped checks. Never report a check as passed solely because it is planned.

Require fresh independent review of the final change and passing required CI before an integration merge. A second check by the author is insufficient. Request focused scrutiny for publication, migrations, credential handling, billing and model policy. Hold any protected change for the owner. CI failure, missing evidence or a disputed critical risk blocks merge.

## Handoff and escalation

In the issue, record the agent, date, revision, work completed, evidence, open risks, next concrete step and owner decisions. Acknowledge material blockers promptly. Identify who wrote any forwarded analysis. Consolidate milestones with demonstrated progress, remaining scope and revised estimates. If agents disagree, reproduce the issue on the same fixture, compare alternatives against the predeclared criteria and record the outcome. Escalate unresolved direction to the owner.

## Borrowing a component

Document the exact source and revision, applicable licensing and attribution, current purpose, failure cases, dependency burden, fresh tests, measured benefit and removal path. No old compatibility layer or deployment configuration enters by default. Never copy private media or glossary history into tests.
