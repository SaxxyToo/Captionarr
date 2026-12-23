# 0003 · Local coordinator

Accepted direction · 23 December 2026

A self-hoster should be able to run one container. Start with a persistent Python coordinator, SQLite and managed large artifacts. Bound each processing stage and fence stale results. Remote speech is optional. There is no mandatory broker or database service.

This limits multi-host scheduling and requires careful checkpoint management. Resume the smallest verified unit. Disable a failing provider without losing unrelated work. Consider a server database or distributed execution only on measured demand after 1.0.
