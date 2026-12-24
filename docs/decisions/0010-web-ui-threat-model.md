# 0010 · Threat model for the local web UI and API

Proposed with #79 (early decision) · 24 December 2026

**Context.** `PRODUCT.md` sets a single local administrator as the default and asks for versioned REST and OpenAPI, scoped keys, webhooks, mounted secrets/environment variables/app-managed credentials with masking even on validation failures, optional diagnostics that are off by default and previewable, and independent permissions for model providers, community sharing and telemetry. The roadmap puts the API/UI shell in C40, administrator access and data-sharing choices in C42, the public API and notifications in C64. No UI, HTTP endpoint, session or credential store exists in the tree yet; this note fixes the threat model and expectations **before** the first UI PR so every later surface implements the same boundary.

## Assets and actors

- **Assets:** library metadata, subtitles, stored export copies and delivery evidence; provider/API credentials; paid spend and machine time; local files beside media; glossary and community data; configuration and the audit record.
- **Single trusted administrator** (the default): full local authority, operates the UI from a browser on the host or an admin-configured private network.
- **Untrusted input:** media files, subtitle text, show/episode titles and file names, filenames on disk, imported glossaries, uploaded/shared files, third-party API callers, and anything on the network when the service is exposed beyond loopback.
- **External recipients** (only when separately enabled): speech/model providers, community glossary/telemetry uploads, notification services.

## Trust boundary and assumptions

- The default deployment binds to loopback or the administrator's private reverse proxy, but **every route requires a login — there is no unauthenticated route once the UI/API exists (C42), and no loopback or forwarded-address exemption**. An address or a forwarded header (`X-Forwarded-For`, `Forwarded`) never counts as "local" on its own; behind a reverse proxy or container port mapping a remote visitor can look local.
- **First-run setup** is the only unauthenticated step: creating the administrator requires a one-time setup code printed in the service log or read from a mounted file (never "whoever opens the page first"), and the code expires after use. Setup is refused until presented with that code.
- One administrator role in 1.0; there are no multi-user accounts or delegated roles. Scoped REST API keys are capability tokens, not user accounts, and never imply administrator access.
- The local filesystem and the state database are trusted storage; media/subtitle contents and file names are not trusted text. The browser is trusted, but rendered content is escaped because it may contain untrusted words/titles.
- Optional data sharing (provider calls, community contributions, telemetry) is off by default and has independent permissions per recipient.

## Threats and required controls

| Threat | Expected control (owner) |
| --- | --- |
| Unauthenticated access on LAN/beyond loopback | Session authentication on every route except the one-time-code setup step (C42); no address/forwarded-header trust; HttpOnly, SameSite, Secure-under-TLS cookies; CSRF token on state-changing requests; login, setup and session endpoints rate-limited; sessions revocable; no default password; credentials never in URLs, logs or error bodies |
| Other websites in the administrator's browser / DNS rebinding | Check the `Host` header against configured names on every request; check `Origin` on event streams and WebSockets as well as a CSRF token on state-changing requests (C42/C40) |
| Stolen or leaked session | Short-lived sessions, explicit sign-out/revoke-all, re-authentication for credential and sharing changes (C42) |
| Cross-site scripting / content injection through subtitles, titles or filenames | Escape every untrusted string in the UI and downloads; strict CSP once the SPA exists; JSON content types; never render subtitle text as HTML; publisher/render keep treating words as text, never commands (`render._plain`) |
| Expensive actions abused or accidental spend | Rate limits per session/key and action on retranscribe, bulk rebuild/repair, model/provider tests, glossary import, backup/restore; explicit confirmation for bulk and paid operations; single coordinator queue with bounded claims; 429 with Retry-After; limits configurable; a blocked attempt must not start work |
| Destructive or cost-incurring action without trace | Local append-only audit record written before the action starts: time, actor (admin session label or API key id — never the secret), action, target ids and library-relative paths, parameter summary, outcome. Covers edits, publication/restore, cancels and bulk jobs, provider/key changes, imports, backup/restore, sharing toggles. Visible and filterable; included in backup; not editable from the UI |
| Screen scraping / unauthorized reads of library data | Same authentication as UI; scoped read keys cannot trigger jobs or edits; no directory listing endpoint; file endpoints serve only known library items and refuse traversal |
| Credential exposure in logs, diagnostics, error responses, validation failures | Secrets mounted from files/env or an app-managed store; masked in every log line, error JSON, validation message and diagnostics bundle, including when validation fails; diagnostics are off by default and previewable before any export; no environment dumps or raw database dumps; fixtures never contain real credentials |
| Scoped key misuse | High-entropy bearer tokens shown once at creation, stored hashed, named, capability-scoped (read, submit, edit, administer) and revocable, with last-used metadata and webhook signatures generated with the same discipline (C64); wrong/revoked keys return 401/403 without echoing the key; no implicit admin from any scope |
| Unwanted external egress | Provider calls, community sharing and telemetry each require their own explicit permission, off by default, previewable before enabling; per-recipient scope and revocation; all egress audited; credentials scoped per provider |
| Filesystem abuse via API/UI | No arbitrary read/write paths from HTTP; library picker confined to configured roots; publisher refuses symlinks, foreign files and non-subtitle destinations; restore targets must be outside active stores and remain inactive until `backup.activate`; backups validated before apply |
| Hostile media or decompression bombs | **Known gap to close (owner C21/C40):** `observe._probe` and the calls in `captions.py` currently collect all subprocess output with no time limit; they need capped capture and timeouts before arbitrary untrusted media is processed on a worker. Synthetic fixtures only in CI; error messages must omit private paths and subtitle text |
| Server-side request forgery via addresses the administrator enters (`webhooks, Apprise targets, model servers`) | Such outbound URLs are restricted to the configured destinations per feature (C64/C42); loopback, link-local and cloud-metadata addresses are refused unless the administrator explicitly allows a private provider; redirects are not followed blindly; error messages never return the remote response body, only the status and a fixed reason |

## Rate limits and audit expectations (recorded)

- **Rate-limited at least:** retranscription, bulk rebuild/repair, model/provider test calls, glossary imports, log/diagnostics export, backup/restore, login and API-key creation. Limits are per administrator session or API key id and per action; they are configured in one place, reported to the caller (429 + Retry-After) and logged in the audit record with the outcome "rate_limited". The local single-administrator console is not exempt from accidental-bulk guards (confirmation step).
- **Audited actions:** every destructive change and every action that can spend money or significant machine time — job submission/bulk repairs, cancellations, edits accepted, publication/restore, provider/model/key changes, glossary import/export, backup/restore, data-sharing and telemetry toggles, diagnostics export. Each record has actor label (never a credential), time, action, targets, small parameter summary and outcome; secrets and subtitle text are not copied into the audit.

## Credential masking: confirmation for all diagnostic paths that exist now

Audited in the tree at `next` `346f8a8` (`grep -rn "logging\\|getLogger\\|print(" captionarr/` → no logging or print statements; `grep -rn -i "password\\|credential\\|secret\\|api_key\\|token" captionarr/` → only `secrets.token_hex(6)` for the random staging marker name in `publish.py` and the word "claim token" in `jobs.py`, neither a credential). There is **no** HTTP endpoint, credential store, logger, diagnostics bundle or telemetry in the tree yet. Privacy of existing messages is covered by tests: `test_captions.py` requires subtitle text not to appear in printed objects; `test_selection.py` requires audio titles not to appear in `repr` or the database; `test_backup.py` reports only archive-relative paths. **Binding on C42 and C64:** every diagnostic path must add a test proving masking on logs, diagnostics bundles, error responses and validation failures (including failed key/provider validation), diagnostics must remain off by default and previewable, and no exported bundle may contain an unmasked secret or raw database/environment dump. A credential must never appear in the local backup manifest or state database; app-managed credentials live in a separate protected store and are redacted from backups. **If credentials are left out of backups, a restore requires them to be entered again, and the restore result must say so plainly** — losing them silently is not acceptable.

## Risks and limits

- Single-administrator assumption: anyone with the local browser session has full authority; multi-user roles are out of 1.0 until a later decision.
- The audit record is local and append-only by application rule and file permissions, not tamper-proof against a host administrator; it survives backups with the state.
- Rate limits are per process/single host; a future distributed deployment must revisit them.
- Until C42 lands there is no UI/API to expose; this note does not itself add authentication. It binds the first implementation and its tests.
- A proxy with weak TLS or misconfigured exposure is the administrator's boundary; setup guidance must call that out.

**Going back.** Documentation only; reverting removes the note and index entry. C42/C64 remain bound by `PRODUCT.md`'s masking and independent-permission requirements regardless.
