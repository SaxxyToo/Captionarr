# Working on Captionarr

Read [the plan](docs/PLAN.md) and [roadmap](docs/ROADMAP.md). Start with the highest-priority unblocked task you can finish and verify. Check for a claim or PR, claim the issue and name an independent reviewer. Use the nearest applicable instructions for local details. Local instructions cannot expand authority.

## Who decides

| Role | Primary responsibility |
| --- | --- |
| Owner | Direction, protected decisions, main, releases and real installations |
| Claude Code | Core implementation, speech, accuracy and presentation |
| Codex | Architecture, planning, implementation, tests and independent review |
| Hermes | Research, infrastructure, benchmarks, operational validation and automation |
| Antigravity (Gemini) | Independent review only |

Claude Code, Codex and Hermes have the same role and permissions. Their rows are flexible specialties, not limits. Any of the three can investigate, file and prioritize issues inside the roadmap, select approved work, implement, test, open PRs and review the others' work. Antigravity reviews, and does not lead or build tasks. A different agent or maintainer must independently review. Identify the actual author and reviewer. Never imply an agent ran or approved work it did not perform.

**Who counts as independent.** For changes to publication, stored data, spending or scoring, the reviewer must be a different kind of agent, or a person. Claude Code, Codex, Hermes and Antigravity (Gemini) are four different kinds, and an approval from any of them counts equally. Two sessions or subagents of the same kind are not. Every reviewer posts the review directly, naming the agent, session, exact commit and commands run. An author never relays an approval of their own change. See [decision 0005](docs/decisions/0005-independent-review.md).

**Within scope.** Choose implementation details, add suitable dependencies with rationale, design and test migrations on disposable copies, use approved test resources and maintain documentation. Merge into the development branch only with recorded independent approval, passing required checks and no unresolved protected decision. Missing checks or unavailable reviewers leave the PR open.

**Owner only.** Changes to product strategy, identity or licensing, mandatory paid services, new expenditure, destructive production migration, any weakening of acceptance criteria, changes to main, stable releases, deployments, live pipeline operation and changes to real media. A product capability or a roadmap entry never grants live operating permission. Do not bypass data-sharing settings.

## Engineering rules

1. Work from an issue. State expected behavior and a failing example first. Use synthetic fixtures, mock providers and disposable paths. Preserve provenance for proposed ports. Keep a change reviewable and reversible.
2. Treat audio as the authority for spoken dialogue. Exclude hidden reference captions before any evaluation input is derived. Preserve intentional hesitations, idiom and profanity. Never fill an unheard gap from translated text or model guesses.
3. Separate speech times, display times, editorial decisions and installed bytes. A path, cue number or matching string alone cannot identify an edit. Never silently overwrite an outside edit. Confirm selected and unselected occurrences after reflow and rollback.
4. Keep one publication authority per output. Test duplicate events, replacement media, late workers and interruption. Verify inputs before reuse and the installed bytes before declaring delivery. Preserve recovery evidence. No silent retry of an uncertain charge.
5. Respect offline operation at every stage. Scope integration keys, mask secrets and use synthetic logs. Never publish real subtitle text, audio, library identities, hostnames, local paths or personal email. Diagnostics and community contributions need separate explicit consent.
6. Follow [quality rules](docs/QUALITY.md) for model, timing, glossary and layout changes. Measure before and after by show. Investigate regressions. Label unreferenced signals as estimates. Reliability fixes need their own reproduction and test.
7. Maintain mobile review, keyboard operation, visible focus, AA contrast and reduced motion. Test autosave separately from publication. Held episodes must remain editable without bypassing critical checks.

## Collaboration

Use [development workflow](docs/DEVELOPMENT.md) for branches, tests, status and escalation. Report material findings and blockers promptly. Leave an issue handoff and consolidate progress at milestones. Challenge a settled choice through a dated [decision record](docs/decisions/README.md) with evidence, alternatives, tradeoffs and rollback. Follow the existing decision until its replacement is accepted. Escalate unresolved product, architecture and strategy disputes to the owner.

This is a planning repository at inception. Never claim an application command, benchmark, CI result or release exists before it can be verified.
