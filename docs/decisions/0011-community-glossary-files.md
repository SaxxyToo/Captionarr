# 0011 · Community glossary release files and personal overrides

Proposed with #78 (early decision) · 24 December 2026 · The field `name` was added with #176 on 25 December 2026, as chosen by the owner

**Context.** `PRODUCT.md` organises glossary features (entries with canonical/alternate names, pronunciation, locations, groups, terms, relationships, descriptions, episode relevance, mishearings, sources and review state; franchise defaults with series/season context; personal preference applied last with reset-to-inherited; source precedence: personal override → approved community spelling → official English dub spelling agreed across episodes → established wiki/metadata → official English localization → translation evidence → unverified suggestion needing review; resolve scope within a source class; local evidence never silently changes the shared dictionary; versioned files in a separate repository validated before activation; exclude dialogue, audio and private library details). C65 (M6) implements community glossary distribution; this note fixes the file contract and privacy boundary now so C30/C56/C65/C66 do not rework it later. No glossary code or data exists in the tree yet.

**Decision.**

### File and release shape

- A release is **one UTF-8 JSON Lines file**, `glossary-1-<release>.jsonl` (one JSON object per line, `\n` line endings). The first line is a `header` record; every later line is an `entry` record. JSON Lines keeps streaming, line diffs and simple validation; no nested binary or zip container.
- Alongside it in the same immutable GitHub release (or offline import folder) are `glossary-1-<release>.manifest.json` and a detached SHA-256 text file: format, schema, release id, entry count, file byte length, file SHA-256, previous release id/SHA-256 (or null) and creation date.
- **Release ids** are `YYYY-MM-DD.NNN` with a zero-padded three-digit daily sequence (`2026-12-24.001`, `.002`); compare the date and number separately, never as plain text. Ids are never reused; a changed file is a new release. A release **older** than the active one is refused on update and allowed only as an explicit rollback target.
- **Versioning:** `format` is `captionarr-glossary/1`; `schema` is integer `1` within that format. Adding optional fields keeps schema 1; renaming/removing a required field, changing a type or changing a default's meaning bumps the format. A reader refuses an unknown `format` and a `schema` newer than it knows, without activating anything. Entries are sorted by `id`.
- **Unknown keys:** submissions and the release build **refuse** any key not in the table below (the whitelist means something). An installed reader facing a *newer same-format* release drops unknown keys without storing or showing them, counts them and reports the count in the import summary; it never activates data from an unknown key.
- **Limits:** a release file over 5 MiB, a header whose `entry_count` disagrees with the lines present, a duplicate entry `id`, or any list over its cap is refused. Caps: `alternates` 20, `mishearings` 20, `sources` 10, `episode_relevance` 500, `related` 20, `flags` 20.

### Records

Header (required fields: `kind`, `format`, `schema`, `release`, `created`, `entry_count`, `previous_release`):

```json
{"kind":"header","format":"captionarr-glossary/1","schema":1,"release":"2026-12-24.001","created":"2026-12-24","entry_count":2,"previous_release":null}
```

Entry (allowed keys only; required: `kind`, `id`, `term`, `scope`, `review`, `sources`):

| Field | Required | Meaning |
| --- | --- | --- |
| `kind` | yes | `"entry"` |
| `id` | yes | stable opaque identifier within the release (`gl-<hex>`), never derived from private data; carries across releases and is what a personal override attaches to |
| `name` | no | public identifier of the name that this entry is about (`nm-<hex>`), shared by all entries for the same name; see [One name, several entries](#one-name-several-entries) |
| `term` | yes | canonical spelling, 1–120 characters, no newlines |
| `alternates` | no | accepted other spellings (max 20, each ≤120 chars, no newlines) — left as written |
| `mishearings` | no | wrong heard forms to correct (max 20, each ≤120 chars, no newlines) — used to propose review, not as accepted spellings; possessives and plurals (`Orrin's`, `Orrins`) are matched by the matching code and never listed here or in `alternates` |
| `pronunciation` | no | plain-text pronunciation hint (≤200 chars), no audio |
| `scope` | yes | public scope object; at least one of `franchise`, `series`, `community_slug` (a public repository-chosen slug, never a local name), optional `season` integer |
| `language` | no | ISO 639 code of the term's source language |
| `category` | no | `character` · `place` · `group` · `term` · `relationship` · `other` |
| `related` | no | list of entry ids (max 20) this group/relationship refers to — the "whom" for `relationship`/`group` |
| `description` | no | short public description written in the contributor's own words (≤280 chars, no newlines) |
| `episode_relevance` | no | public episode numbers or ranges (`[3, 4, "7-9"]`, max 500) — never file paths or local episode ids |
| `sources` | yes | non-empty list (max 10) of `{"class": "<value>", "ref": "<public url or id>", "agreement": <int optional>}`; `class` is one of `official_dub_captions`, `wiki_metadata`, `official_localization`, `translation_evidence`, `approved_community`; local episode evidence is never listed here |
| `review` | yes | `{"state": "approved" \| "suggested" \| "deprecated", "reviewed_at": "YYYY-MM-DD"}`; who approved is in the glossary repository's own history, not in the file — no personal handles in releases |
| `supersedes` | no | list of all entry ids this entry replaces, also those of earlier releases (same scope/term); used to keep a personal override following the entry; see [Replaced entries](#replaced-entries) |
| `flags` | no | list of `{"flag": "conflict" \| "needs_review", "reason": "<short public text ≤120 chars>"}` |

`scope` always carries at least one public identifier; a title with none stays a local suggestion in the show review and is not submitted to a release.

### Personal overrides and resolution (C30 rules, recorded here)

- A local installation stores **personal overrides separately** from any community snapshot: an override holds the local spelling/value, optional local note and episode context, plus either the community entry `id` it overrides or — for a term with no community entry — `scope` + `term`. They are **never** in a release, download or submission; they are **always included in the local backup** together with the glossary snapshot (ARCHITECTURE asks backups to include glossaries and edits).
- Resolution order is `PRODUCT.md`'s, class first and scope within a class: personal override (most specific personal scope applied last) → approved community spelling → official English dub agreed across episodes → wiki/metadata → official localization → translation evidence → unverified suggestion requiring review. A **personal override wins at every community scope**: a personal spelling set for the whole franchise beats a community entry for season 2; a more specific personal override beats a broader personal one.
- **Override identity survives spelling changes.** An override attached to an entry `id` keeps applying when a community release changes `term` (e.g. "Orrin" → "Oren") or when the entry moves through `supersedes`; it wins over the new spelling. An override for a term with no community entry matches by `scope` + `term`. If the entry disappears from a release, the override **stays in force** locally and is shown in review until the administrator resets it. Reset-to-inherited removes only the personal override and shows the inherited value from the active snapshot; update or rollback never rewrites or deletes a personal override.
- A release update is a diff against the active snapshot: additions, changed spellings, deprecations and equally ranked conflicts are listed before activation; conflicting same-rank sources are shown together, the default is applied meanwhile, and the show glossary review shows both. A recognition-hint change is marked for a separate decoding decision (ARCHITECTURE) and never applied silently to delivered text; display-only corrections can be replayed to text. Before rebuilding older episodes the preview lists affected local shows/episodes and changed entries; nothing rebuilds until the administrator confirms.

### One name, several entries

An entry has one scope, so a name with a spelling for the whole franchise and another for one season needs two entries. Without a link they would be two names, and a personal spelling would replace only one of them. Entries with the same `name` are about one name.

- **The identifier** is opaque and public. It is never made from a spelling or from private data. `nm-` and `gl-` never mix: a `name` that looks like an entry id, or an `id` that looks like a name, is refused.
- **Nothing is inferred.** Two entries with the same `term` and no shared `name` stay two names. `related` and `supersedes` do not link names either.
- **Without the field** an entry stands alone, so a file without any `name` works as before. It is an optional field, so the schema stays 1.
- **Lookup only.** A personal override keeps the entry `id` it was made with, in the database and wherever it is shown or reset. The reader finds the current entry through `supersedes` and then takes its `name`, each time and from the active release. It never writes the result back.
- **In the build of a release:** two approved entries with one `name` and the same scope are listed as a conflict. So is an entry that replaces another and has a different `name`.

| Case | Result |
| --- | --- |
| Franchise and season entry share a `name`, and there is a personal franchise spelling | One name. The personal spelling holds. A reset shows the season spelling in that season and the franchise spelling elsewhere |
| Both entries have a personal spelling, and a release links them | Both are kept. The narrower one holds, and of equally narrow ones the newer. The update preview shows it |
| A rollback takes the link away | Each personal spelling is back at its own entry |
| An entry is replaced, once or several times, also in releases that were skipped | The override follows it to the current entry and to that entry's `name` |
| An entry disappears without a successor | Its override stays in force and is shown for review. It does not move to another entry, also not to one with the same spelling |

### Replaced entries

An installation can skip releases or import one offline, so every release has to say on its own where an old entry went.

- **The whole history:** `supersedes` lists every id that the entry has replaced, not only the last one. If `gl-2` replaced `gl-1`, and `gl-3` replaces `gl-2`, then `gl-3` lists both. The list never gets shorter and has no cap of its own.
- **A replaced entry is not in the release any more.** So one step always leads from an old id to the current entry, and there are no chains to follow.
- **Refused before activation:** an id that is an entry and is also listed as replaced, which includes every circle, and an id that two entries list. The previous release stays active.
- **In the build of a release:** every id that the previous release had, as an entry or in a `supersedes` list, must be in the new one too, in either place. An id that is missing is listed, and a reviewer confirms that it was removed on purpose. Without that the build stops.
- **Removed on purpose** means that no entry lists the id. An installation cannot tell why, so the override stays in force and waits for a person.

### Integrity, activation, failure and rollback

1. Download (or offline import) into a temporary file inside the state folder; verify the detached SHA-256, then the manifest's byte length and entry count, then parse each line (unknown keys dropped and counted as above; known fields checked against the limits).
2. Any mismatch, malformed line, unknown `kind`/`format`, count mismatch, duplicate id, over-limit list or forbidden value fails the import. Unknown keys are dropped and counted, as above. On any failure the temporary file is deleted and **the previous known-good snapshot stays active untouched** (no partial activation). A partial download is indistinguishable from a failed one by design.
3. On success, insert the new snapshot and entries in one SQLite write transaction, record source (url/file), release id, digest and verification time, switch the active pointer atomically, and retain the previous snapshot for rollback.
4. Rollback switches the active pointer back to the previous release in one transaction; personal overrides remain applied on top; the rolled-back release is marked inactive, never edited. Any failure during activation or rollback leaves the prior active pointer and snapshot intact (transaction rollback). Only an explicit rollback may select a release older than the active one.
5. **What "trusted" means now:** the detached SHA-256 and manifest detect damage and mismatch, not authorship — anyone who can write the release and its checksum can make a consistent pair. A release is trusted by its source: the configured community repository's release download, or an offline file the administrator explicitly chose; offline import needs no credential and makes no network call. Cryptographic signatures for release authorship are **left open for C65 and the owner** to choose (or not) before the repository exists; nothing here claims signature verification.
6. **Licence (owner decision, 24 December 2026):** the separate glossary repository uses [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Anyone may reuse and change it, with credit, and must share a changed version under the same or a compatible licence. Captionarr itself stays under GPL-3.0.
   - Descriptions must still be written in the contributor's own words, with a wiki or metadata page only as `sources.ref`.
   - Submissions are accepted under this licence only. The submission form has to say so (C66).
   - Every release has to name the licence, link to it and say whom to credit. Release files hold no personal names, so credit goes to the repository and its contributors as a group. C65 chooses the place, because the header and entry keys above have none for it.
   - Personal overrides stay local and are never shared, so nothing changes for them.

### Forbidden in a release or submission

No dialogue or transcript text, no subtitle/ASS/SRT content or quotes from episodes, no audio/video bytes, hashes, fingerprints or embeddings, no local paths or library/file identifiers, no user identifiers (names, handles, emails, IPs, install ids, reviewer private contact — the only identity trace is the glossary repository's commit history, not a file field), no personal overrides, no credentials, and no free text that could carry them (`description`, `flags.reason` and `pronunciation` are short capped fields). Submissions are screened by the key whitelist, length/newline caps and limits, an automated scan refusing path-shaped values, base64/media signatures and email/IP shapes, and reviewer check before release. `sources.ref` is a public id or public URL; local evidence selects terms locally and only proposes show-review gaps — it is never submitted.

**Why not other options.** A zip/archive hides line diffs and worsens partial-write risk; a database dump is not reviewable in a pull request; embedding personal overrides in the shared repository leaks private preferences and cannot survive updates cleanly; a flat JSON array makes line-diff review and streaming validation harder. JSON Lines plus a manifest gives immutable releases, line review, a clear previous-snapshot fallback and a small, checkable reader rule for newer fields.

**Risks and limits.** The schema cannot stop a determined submitter typing dialogue into a description; caps, whitelist, scanner and human review are the safeguard, and C66 owns moderation. Public show ids may be missing for obscure titles; such entries stay local suggestions until a public id exists. `suggested` entries need the C56 review UI before affecting text. No code, migration or network path is added here; C65 implements the schema, checks and atomic activation, C30 governs resolution, and optional signing remains an open decision for the owner/C65.

**Going back.** Documentation only; reverting removes this note and its index entry. C65/C66 remain bound by `PRODUCT.md`'s privacy exclusions and validate-before-activation regardless.

**Example release (synthetic; two entries):**

```json
{"kind":"header","format":"captionarr-glossary/1","schema":1,"release":"2026-12-24.001","created":"2026-12-24","entry_count":2,"previous_release":null}
{"kind":"entry","id":"gl-0001","name":"nm-0001","term":"Orrin","alternates":["Oren"],"mishearings":["Orin"],"scope":{"series":"synthetic-show-1","season":1},"category":"character","sources":[{"class":"approved_community","ref":"synthetic-review-1","agreement":3}],"review":{"state":"approved","reviewed_at":"2026-12-23"}}
{"kind":"entry","id":"gl-0002","term":"Sable Harbor","alternates":["Sable Harbour"],"scope":{"franchise":"synthetic-franchise-1"},"category":"place","sources":[{"class":"wiki_metadata","ref":"synthetic-wiki-1"}],"review":{"state":"suggested","reviewed_at":"2026-12-23"},"flags":[{"flag":"needs_review","reason":"single metadata source"}]}
```
