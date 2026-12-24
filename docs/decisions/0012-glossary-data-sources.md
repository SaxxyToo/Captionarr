# 0012 · Where glossary spellings may come from, and what may be shipped

Proposed 24 December 2026, for the owner's decision · **three calls remain, listed at the end**

**Context.** [Decision 0011](0011-community-glossary-files.md) fixes the release file format, and its item 6
already records the owner's licence choice for the glossary repository: **CC BY-SA 4.0** (24 December 2026),
with Captionarr staying GPL-3.0. This note answers the prior question 0011 left to the sources — **which
sources a glossary may be built from, and which of them may travel inside a distributed GPL-3.0 work.** It
builds on 0011 item 6 and puts three calls to the owner: whether the runtime-fetch route (Route C) exists at
all, whether the source table below and Routes A and B are accepted as the shipped default, and where an ODbL
seed would live. It adds no code, data or network path.

## The four rules that decide it

1. **A name is a fact, not a work.** Copyright protects expression, not facts or short names; a list of
   spellings has thin, at most compilation-level protection. What actually binds in the EU is a separate
   right.
2. **The EU database right bites on *substantial* extraction**, not on looking something up
   (Directive 96/9/EC, art. 7). Re-deriving a dozen names for a show a person already owns is not a
   substantial part; mirroring a catalogue is.
3. **"NonCommercial" has a defined meaning**: *"not primarily intended for or directed towards commercial
   advantage or monetary compensation"* (CC BY-NC-SA 4.0, §1(k)). CC BY-NC-SA also extends its grant to
   Sui Generis Database Rights — art. 4 grants extraction and reuse of *"all or a substantial portion of
   the contents of the database"* **for NonCommercial purposes only**.
4. **GPL-3.0 forbids further restrictions.** §10: *"You may not impose any further restrictions on the
   exercise of the rights granted or affirmed under this License."* §5's aggregation safe harbour only
   applies where the compilation *"and its resulting copyright are not used to limit the access or legal
   rights of the compilation's users beyond what the individual works permit."*

**Put together:** shipping NonCommercial data inside a GPL-3.0 product restricts a downstream user's
GPL rights the moment they use that data commercially. That is what §5's aggregation clause excludes and
§10 forbids — a reading of those clauses, put here so it can be argued with, not a ruling.
The conflict is not "NC versus copyleft" in the abstract — it is **bundling**, and it dissolves the moment
the data is not in the product.

One useful correction to the obvious intuition: **ShareAlike does not infect a collection.** Creative
Commons' [FAQ](https://creativecommons.org/faq/) says:

> CC licenses do not require the collection or the compilation itself to be made available under an SA license, even though each individual work is still licensed individually under an SA license and if they were modified by the distributor the modified photo would need to be licensed under the same terms.

So a glossary database may contain CC BY-SA entries without the database becoming BY-SA — because each
entry keeps **its own** SA licence and only a modified entry must stay under the same terms. NonCommercial
is the part that cannot be worked around, because it restricts the *use*, not the *expression*. (The
separate choice in 0011 item 6 of CC BY-SA 4.0 applies to the glossary repository itself; it does not turn
an aggregation into a derivative of its sources.)

**The same reasoning does not carry to ODbL, and that is the one place this page has to be careful.**
ODbL 1.0 §4.4(b) makes a database a **Derivative Database** when the whole or a *substantial part* of the
contents is extracted or re-utilised into a new database, and a Derivative Database must stay under ODbL
or a compatible licence. §4.5(a) exempts a **Collective Database** — one that incorporates the ODbL
database without the share-alike reaching the rest, but where ODbL "still applies to this Database … as a
part of the Collective Database". A CC BY-SA glossary file that absorbed a VNDB or anime-offline-database
extract would be the first case, not the second. So ODbL sources keep their own separate file (a
Collective Database), which is why Route B says *separate data files* and why 0011's single JSON Lines
release has no place for them yet.

## What each source actually allows

| Source | Fields | Licence (read at source) | Ship inside the repo or image? |
|---|---|---|---|
| **Wikidata** | labels + aliases | **CC0** (structured data namespaces) | **Yes.** No attribution duty, none imposed |
| **VNDB dumps** | `aliases[]`, original names | **ODbL 1.0 + DbCL 1.0** | **Yes, as a separate data file** with the ODbL notice; the program using it is not a derivative database |
| **anime-offline-database** (manami) | titles, synonyms | **ODbL 1.0 + DbCL 1.0** | **Yes**, same terms |
| **JMnedict / EDRDG** | name readings, romanisations | **CC BY-SA 4.0** with acknowledgement | **Yes**, with attribution and licence files; the compilation need not be BY-SA |
| **AniDB** | titles dump `type=4 official`, synonyms; characters: kanji + one transcription | **CC BY-NC-SA 4.0**, plus API terms that *require* heavy local caching and forbid scraping or bulk extraction | **No.** Runtime, user-initiated, per-install cache only |
| **AniList** | `Character.name.alternative[]`, `alternativeSpoiler[]` | proprietary; forbids "backup or data storage service" and "hoarding"; 90 req/min (currently degraded to 30) | **No.** Runtime lookup only |
| **MyAnimeList / Jikan** | `alternative_name`, `nicknames[]` | proprietary; MAL's agreement forbids scraping and even unauthorised *alteration* | **No** |
| **TVDB / TMDB** | `aliases[]`, `cast[].character` | proprietary; TVDB bars distributing the data, TMDB caps caching at six months | **No** |

## Three lawful routes, in order of how much they buy

**Route A — derive from what the person already owns.** Captionarr already reads the reference captions in
the library to decide whether a dub is already captioned (`captions.py`). Those same files, plus the dub
cards in the credits, are the *release's own* spelling evidence: the dub card is a contractual credit
(SAG-AFTRA 2021 Dubbing Agreement, [§9 Billing/Credits](https://www.sagaftra.org/sites/default/files/2022SAG-AFTRADubbingAgreement_0.pdf)),
and the reference English captions are what the scorer compares against, though they can contain errors of
their own (their origin is unknown, #118). Nothing third-party is copied, no database right arises, and the
spelling is matched to the exact release rather than to an encyclopaedia's idea of it. This route is free,
offline, and better matched to the release than any external catalogue — not a claim that it is accurate in
every case. It should be the default, and the glossary should treat it as a source class of its own.

**Route A carries one hard limit: an evaluated episode never supplies its own spellings.** The reference
captions are both the best spelling evidence and the thing the scorer compares against, and
**[the root `AGENTS.md`](../../AGENTS.md), item 2, is exact about this:** "Exclude hidden reference captions before any
evaluation input is derived." The benchmark rules go further for this case — "A hidden reference must never
enter prompts, **name selection**, speaker evidence or tuning"
([`benchmarks/AGENTS.md`](https://github.com/saxlabdev/Captionarr/blob/next/docs/benchmarks/AGENTS.md) — the
name-selection words are the ones that bite here). Deriving a glossary for a show from the captions of an
episode that will be scored would measure the score against its own source, which is not a measurement. The
rule is: **fix the evaluated set first, leave its references out, then derive the spellings** — a route-A
spelling may come from the library, but never from the reference of an episode in that set. The benchmark
rule that only layout may learn from captions applies to **tuning and evaluation**; it does not stop a
person deriving spellings from their own library outside those sets.

**Route B — ship only what may be shipped.** A seed built from Wikidata, VNDB, JMnedict and
anime-offline-database covers titles, aliases and name readings for most shows. It is lawful to redistribute,
cacheable, offline, and needs no runtime dependency. It will miss obscure or very recent characters, which
is what Route C is for.

**Route C — fetch the restricted sources at run time, as the user.** AniDB and AniList permit *a person* to
look things up under their terms. A tool that performs the lookup on that person's behalf, keeps the cache
inside their install, respects the documented rate limits (AniDB: one HTTP request per two seconds, and its
titles dump no more than once a day — which AniDB *requires*, since it bans repeated identical requests),
attributes the source, and can be switched off entirely, never distributes the data. This is how the
existing GPL anime stack behaves, and it is the only lawful way to reach those catalogues at all.

## Skirting that is lawful, and skirting that is not

**Lawful:** deriving from the user's own files; keeping third-party caches in the user's state directory
rather than the image; making any external lookup optional and off by default; shipping only
CC0/ODbL/CC-BY-SA data as *separate files* with their notices; letting the user import their own glossary
file; sourcing entries from contributors' own words with a public page as a `sources.ref` only (which
[0011](0011-community-glossary-files.md) already requires).

**Not lawful, and not worth the risk:** committing an AniDB or AniList extract to the repository or a
release asset "because it is only names"; shipping a data pack built from a scraped catalogue; using AniList
as a mirror or bulk store; translating or normalising MyAnimeList names, which its agreement restricts
without written permission; or relying on the fact that names are uncopyrightable to justify copying a
whole catalogue — the database right is what would be enforced, and it is enforced on extraction, not on
originality.

**A note on the "it is just non-commercial" argument.** It is available, and it is weak. A GPL-3.0 project
is not itself commercial, but the licence promises every recipient the right to use the code for any
purpose; NonCommercial data in the same distribution takes that promise away. Capture the benefit by
*not distributing the data*, which is cleaner than arguing about whether a personal project is commercial.

## What this means, and what is still being asked of the owner

**This record is a proposal, not a settled rule.** The source table, Route A, Route B and the boundary
below all describe what the licences permit as I read them, and *which* of them the project adopts is the
owner's decision — the same class of decision as the glossary repository's licence. Nothing here binds C30,
C31 or C65 until it is accepted.

- **The glossary repository's licence is settled elsewhere** — 0011 item 6 chose **CC BY-SA 4.0**, with
  Captionarr staying GPL-3.0. That licence takes contributors' own text and facts drawn from CC0 and CC BY-SA
  sources under their notices. It does **not** absorb a substantial extraction from an ODbL database into the
  single release file (that answer is a Derivative Database) and it must never hold AniDB- or AniList-derived
  records.
- **The owner's calls, in order of how much they change the product:**
  1. **Route C at all?** It is the only route that reaches the two richest catalogues, and the only one that
     makes the product depend on someone else's terms. The safe default is off, documented, attributed, and
     never cached outside the user's install.
  2. **Accept Routes A and B** as the shipped default, which sets the source table above as the permitted set.
  3. **Where an ODbL seed lives**, if Route B ships one: a separate file outside 0011's release format, or
     nothing from ODbL until 0011 has a place for it.

## Risks and limits

Nothing here is legal advice; it is the primary source text, quoted so it can be checked. The two risks
that remain are that AniDB's or AniList's terms change (re-read them before C65 ships anything that touches
them) and that a contributor uploads a catalogue extract as if it were their own words — [0011](0011-community-glossary-files.md)'s
review step is the only defence against that, and it is worth a line in C66's moderation notes.

Documentation only. The source table and Routes A and B are **proposed for the owner's acceptance**; until
that acceptance they bind nothing in C30, C31, C56, C65 or C66, and reverting this note removes them.
Route C and the placement of an ODbL seed remain the owner's calls, and the glossary repository licence is
already fixed in 0011 item 6.
