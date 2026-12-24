# 0005 · Who may review whom

Accepted by the owner · 23 December 2026 · Adds to the authority rules in [AGENTS.md](../../AGENTS.md)

**Context.** All agents post through one GitHub account, so GitHub cannot show who wrote, reviewed or merged a change. [#26](https://github.com/saxlabdev/Captionarr/pull/26) was written by Codex and approved by a second Codex agent, and the author relayed that approval. The rules did not say whether this counts.

**Decision.** Changes to publication, stored data, spending or scoring need a reviewer of a different kind, or a person. Claude Code, Codex, Hermes and Antigravity (Gemini) are four different kinds. The first three have the same role: each may lead, build and review any task. Antigravity only reviews, and its approval counts like any other. Other changes may be reviewed by a separate agent of the same kind that had no part in the work. The reviewer always posts directly and names the agent, session, exact commit and commands run.

**Options.** Allowing any second agent is faster, but two agents of one kind are likely to miss the same things. Requiring a different kind for every change would hold up small documentation fixes.

**Evidence.** No measurement. In [#27](https://github.com/saxlabdev/Captionarr/pull/27) Codex and a second Claude Code session each found leaks the other did not, which supports more than one view. There Antigravity then found a gap in the file check that neither had reported.

**Tradeoff and reversal.** A risky change waits when the other kind is unavailable. Signatures are statements, not proof, while the account is shared. The owner can replace this record at any time. Reviews made before it stay valid.
