# 0007 · How an episode is identified and stored

Proposed with C10 · 24 December 2026

**Context.** The predecessor tied results to a path, so a new file under an old name could keep the old subtitle ([evidence](../benchmarks/predecessor-replay.md)). Captionarr needs to tell a move from a replacement, and two mixes of one dub from two dubs.

**Database.** SQLite through Python's standard library, with SQL written out and numbered steps up and down in [`migrations.py`](../../captionarr/migrations.py). Each step commits together with its version number. A database that holds records is copied and checked before any step, and a database of a newer version is refused.

| Option | For | Against |
| --- | --- | --- |
| **Plain steps** | No dependency, the runner is about 30 lines, each step is one transaction | No help with writing a step |
| Alembic with SQLAlchemy | Known tool, can draft steps | Two dependencies and a second description of every table. SQLite changes still need its batch mode, and its transactions need extra care in Python |

Moving to Alembic later stays possible: it can start from an existing database.

**Fingerprints.** They cover compressed packets, not decoded sound and pictures.

| Option | For | Against |
| --- | --- | --- |
| **Packets** | One pass without decoding. 4 to 26 seconds for each of 12 real videos of 0.6 to 3.4 GB over a network share. The same in MKV and MP4 | A stream moved out of a transport stream can look new |
| Decoded | Also the same after a lossless re-encode | Decodes the whole video, and the result for lossy sound can change with the FFmpeg version |

Beside each fingerprint the times of every 100th packet are kept, and of the end. The same sound with a gap in it is the same recording in a different source, so stored speech times are not reused. Times within 0.1 seconds count as equal. A gap that closes again within a few seconds is not seen.

Looking new costs a question or another transcription. It never reuses wrong words.

**Performances.** A verdict joins or separates two recordings. Groups are worked out when asked for. Storing a performance number on each recording was rejected, because taking back a verdict would then mean rewriting records that depend on it.

**Risks.** One picture belongs to one item, and moving a video that was filed under the wrong item is not built yet. A wrong language tag separates two mixes until someone answers `same`. A re-encoded video under a new name starts a new item unless the caller names the item. Two different English dubs have been tested only with made-up sound. Measuring whether two recordings match belongs to C20.

**Going back.** Step 1 down removes the tables, after the copy is made. No installation exists yet, so there is nothing to convert.
