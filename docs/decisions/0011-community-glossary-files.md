# 0011 · Community glossary release files and personal overrides

Proposed with #78 (early decision) · 24 December 2026

**Context.** `PRODUCT.md` organises glossary features (entries with canonical/alternate names, pronunciation, locations, groups, terms, relationships, descriptions, episode relevance, mishearings, sources and review state; franchise defaults with series/season context; personal preference applied last with reset-to-inherited; source precedence: personal override → approved community spelling → official English dub spelling agreed across episodes → established wiki/metadata → official English localization → translation evidence → unverified suggestion needing review; local evidence never silently changes the shared dictionary; versioned files in a separate repository validated before activation; exclude dialogue, audio and private library details). C65 (M6) will implement community glossary distribution; this note fixes the file contract and privacy boundary now so C30/C56/C65 and the submission path C66 do not rework it later. No glossary code or data exists in the tree yet.

**Decision.**

### File and release shape

- A release is **one UTF-8 JSON Lines file**, `glossary-1-<release>.jsonl` (`.jsonl`, one JSON object per line, `\n` line endings). The first line is a `header` record; every later line is an `entry` record. JSON Lines keeps streaming, line diffs and simple validation; no nested binary or zip container.
- Alongside it in the same immutable GitHub release (or offline import folder) is a small `glossary-1-<release>.manifest.json` plus its detached SHA-256 text file: the manifest repeats format, schema, release id, entry count, file byte length, file SHA-256, previous release id/SHA-256 (or null) and creation date. Release ids are monotonic strings (`YYYY-MM-DD.N`, e.g. `2026-12-24.1`) and never reused; a changed file is a new release.
- **Versioning:** `format` is `captionarr-glossary/1`; `schema` is the integer `1` within that format. Adding optional fields keeps schema 1; renaming/removing a required field, changing a type or changing a default's meaning bumps the format. A reader refuses an unknown `format`, refuses `schema` newer than it knows, ignores unknown optional fields, and reports the refusal without activating anything. Entries are sorted by `id`; files are byte-comparable for diffing.

### Records

Header (required fields: `kind`, `format`, `schema`, `release`, `created`, `entry_count`, `previous_release`):

```json
{"kind":"header","format":"captionarr-glossary/1","schema":1,"release":"2026-12-24.1","created":"2026-12-24","entry_count":2,"previous_release":null}
```

Entry (allowed keys only; `kind`, `id`, `term`, `scope`, `review`, `sources` required):

| Field | Required | Meaning |
| --- | --- | --- |
| `kind` | yes | `"entry"` |
| `id` | yes | stable opaque identifier within the release (`gl-<hex>`), never derived from private data; carries across releases |
| `term` | yes | canonical spelling, 1–120 characters, no newlines |
| `alternates` | no | list of other accepted spellings/mishearings (strings, max 120 chars each) |
| `pronunciation` | no | plain-text pronunciation hint (max 200 chars), no audio |
| `scope` | yes | public scope object: `{"franchise": "...", "series": "...", "season": 2}` where only public source identifiers (e.g. TVDB/AniDB ids or a public slug) are allowed; at least one of franchise/series |
| `language` | no | ISO 639 code of the term's source language (hint for which material it applies to) |
| `category` | no | `character` · `place` · `group` · `term` · `relationship` · `other` |
| `description` | no | short public description (max 280 chars, no newlines) |
| `episode_relevance` | no | list of public episode numbers or ranges (`[3, 4, "7-9"]`) — never file paths or local episode ids |
| `sources` | yes | non-empty list of `{"class": "<precedence class>", "ref": "<public url or id>", "agreement": <int optional>}` using only PRODUCT.md's public source classes (official dub captions agreed across episodes, wiki/metadata, official localization, translation evidence, approved community review); local episode evidence is never listed here |
| `review` | yes | `{"state": "approved" \| "suggested" \| "deprecated", "reviewed_at": "YYYY-MM-DD", "by": "<public maintainer handle>"}`; `suggested` entries require review before enabling |
| `supersedes` | no | list of entry ids this entry replaces (same scope/term) |
| `flags` | no | list of `conflict` / `needs_review` markers with a short public reason |

### Personal overrides and resolution (C30 rules, recorded here)

- A local installation stores **personal overrides separately** from any community snapshot (same shape as an entry plus `episode` and `note` optionally). They are never included in an import, a download, a submission or a backup manifest's public part, and no personal value leaves the machine.
- Resolution order is `PRODUCT.md`'s: personal override (most specific scope applied last) → approved community spelling → official English dub agreed across episodes → wiki/metadata → official localization → translation evidence → unverified suggestion requiring review. A **personal override always wins over a community entry for the same scope and term, on update and on rollback**; reset-to-inherited removes the personal override and shows the inherited value from the active snapshot. An update or rollback never rewrites or deletes a personal override.
- A release update is a diff against the active snapshot: additions, changed spellings, deprecations and equally ranked conflicts are listed before activation; conflicting same-rank sources are shown together, the default is applied meanwhile, and the show's glossary review shows both. A change that affects recognition hints is marked for a separate decoding decision (ARCHITECTURE) and is never applied silently to delivered text; display-only corrections can be replayed to text.
- Before rebuilding older episodes the preview lists affected shows/episodes (local) and which entries changed; nothing rebuilds until the administrator confirms.

### Integrity, activation, failure and rollback

1. Download (or offline import) into a temporary file inside the state folder; verify the detached SHA-256, then the manifest's byte length and entry count, then parse each line with the whitelisted keys and field limits.
2. Any mismatch, malformed line, unknown `kind`/`format`, count mismatch, forbidden key or forbidden value fails the import; the temporary file is deleted and **the previous known-good snapshot stays active untouched** (no partial activation, no edits to the active row). A partial download is indistinguishable from a failed one by design.
3. On success, insert the new snapshot and entries in one SQLite write transaction, record source (url/file), release id, digest and verification time, and switch the active pointer to it atomically. The previous snapshot is retained for rollback.
4. Rollback switches the active pointer back to the previous release in one transaction; personal overrides remain applied on top; the rolled-back release is marked inactive, never edited. Any failure during activation or rollback leaves the prior active pointer and snapshot intact (transaction rollback).
5. Import verifies signatures/digests from public release files only; no credential is needed and no network call happens when using an offline import folder.

### Forbidden in a release or submission

No dialogue or transcript text, no subtitle/ASS/SRT content or quotes from episodes, no audio/video bytes, hashes, fingerprints or embeddings, no local paths or library/file identifiers, no user identifiers (names, emails, IPs, install ids, reviewer private contact), no personal overrides, no credentials, and no free text that could carry the above (`description` and `pronunciation` are short capped fields; `flags` reasons are short public statements). Submissions are screened by (a) the JSON schema rejecting any key not in the table, (b) length/newline caps, (c) an automated scan that refuses path-looking values, base64/media signatures and email/IP-shaped strings, and (d) reviewer check before release. `sources.ref` is a public id or public URL only; local evidence is selected locally from episode transcript evidence and is never submitted — local selections only propose gaps to the show review.

**Why not other options.** A zip/archive hides diffs and makes partial-write risk worse; a database dump is not reviewable in a pull request; embedding personal overrides in the shared repository leaks private preferences and cannot survive updates cleanly; a flat JSON array makes line-diff review and streaming validation harder. JSON Lines with a manifest gives immutable releases, line review, and a simple previous-snapshot fallback.

**Risks and limits.** The schema cannot stop a determined submitter from typing dialogue into a description; the caps, key whitelist, scanner and human review are the safeguard, and C66 owns moderation. Show identity uses public ids that may be missing for obscure titles; an entry then stays franchise/community-scoped until identifiers exist. `suggested` entries need review UI (C56) before they affect text. No code, migration or network path is added here; C65 implements the schema, manifest checks and atomic activation, and C30 governs resolution.

**Going back.** Documentation only; reverting removes this note and its index entry. C65/C66 remain bound by `PRODUCT.md`'s privacy exclusions and "validate before activation" regardless.

**Example release (synthetic; two entries):**

```json
{"kind":"header","format":"captionarr-glossary/1","schema":1,"release":"2026-12-24.1","created":"2026-12-24","entry_count":2,"previous_release":null}
{"kind":"entry","id":"gl-0001","term":"Orrin","alternates":["Orin","Orin's"],"scope":{"series":"synthetic-show-1","season":1},"category":"character","sources":[{"class":"approved_community","ref":"synthetic-review-1","agreement":3}],"review":{"state":"approved","reviewed_at":"2026-12-23","by":"maintainer-synthetic"}}
{"kind":"entry","id":"gl-0002","term":"Sable Harbor","alternates":["Sable Harbour"],"scope":{"franchise":"synthetic-franchise-1"},"category":"place","sources":[{"class":"wiki_metadata","ref":"synthetic-wiki-1"}],"review":{"state":"suggested","reviewed_at":"2026-12-23","by":"maintainer-synthetic"},"flags":["needs_review"]}
```
