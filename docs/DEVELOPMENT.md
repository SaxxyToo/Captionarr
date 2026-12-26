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

The tests of the web interface need packages, so they are not part of that command. Install [`requirements-web.txt`](../requirements-web.txt) in a virtual environment and run them from the repository root:

```sh
python3 -B -m unittest discover -s web/tests
```

The pages have tests of their own, in [`web/browser`](../web/browser/pages.spec.ts). They use the built pages in a real browser, with the same made-up library, and `PYTHON` names the interpreter that has the packages:

```sh
cd web && npm ci && npm run check && npm run build
npx playwright install chromium firefox webkit
PYTHON=../.venv/bin/python npm test
```

`npm test -- --project=chromium` runs them in one browser. The hosted run has a job of its own for all of this. What the interface may know is tested without any package in `tests/test_views.py`.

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

## Synthetic fixtures and media

Every fixture in the tree is synthetic and generated by code in this repository; real media, real dialogue and private paths never enter the public tree or CI logs.

- `tests/fixtures/episodes/` holds the FFmpeg episode builders (`generate.py`, `matrix.json`) used by the protocol, scorer and M0 exit tests; the suite requires both `ffmpeg` and `ffprobe` and `tools/check_ci.py` refuses to run without them.
- `tests/fixtures/planner.py` holds the pure planner contract helpers.
- `tests/fixtures/media/tone.wav` and `tone.ass` are the smallest committed audio and subtitle pair: a 0.25 s, 8 kHz, mono, 16-bit sine tone (440 Hz, 4044 bytes) and a one-line ASS file (651 bytes). They are regenerated deterministically with:

```python
import math, pathlib, struct, wave
with wave.open("tests/fixtures/media/tone.wav", "wb") as out:
    out.setnchannels(1); out.setsampwidth(2); out.setframerate(8000)
    out.writeframes(b"".join(struct.pack("<h", int(12000 * math.sin(2 * math.pi * 440 * i / 8000)))
                             for i in range(2000)))
```

  `tests/test_media_fixtures.py` checks the tone parameters, that FFprobe reads the ASS file as a subtitle stream, and that the guard below accepts this pair and rejects another subtitle file.
- Unit tests build state stores, backup archives, subtitle files and episodes in temporary directories; nothing generated by a normal test run is committed.

Rules: never commit real media, real captions, real dialogue, private paths or credentials; keep committed fixtures tiny (a few kilobytes); generate larger media at test time and let it be deleted; use synthetic show/episode names.

`tools/check_ci.py` includes a media guard before the tests. It lists tracked files (`git ls-files` where a repository exists, otherwise a directory walk skipping `.git`, `__pycache__`, `.venv`, `node_modules`) and rejects any audio, video or subtitle suffix (`.mkv .mks .mp4 .m4v .avi .mov .webm .wmv .mpg .m2ts .mka .mp3 .flac .wav .m4a .m4b .aac .ac3 .eac3 .dts .wma .ogg .opus .ass .ssa .srt .vtt .ttml .smi .sup .idx .sub`) outside the explicit allowlist. `.ts` is **not** a media suffix (it is TypeScript source); a transport stream is caught by its sync bytes (`0x47` at 0, 188 and 376, or 4, 196 and 388 for `.m2ts`). The guard also catches Matroska, MP4 (`ftyp`), WAV/AVI (`RIFF`), FLAC and Ogg signatures under another name, and subtitle text saved under another name when the file starts with `[Script Info]` or `WEBVTT`, or with an SRT number and timing line. The allowlisted pair is pinned by SHA-256, so changing its bytes is also refused. It prints only the repository-relative path (no content), so accidental real media is rejected rather than copied into logs. **Run the check before pushing**: the hosted check runs after a push and can detect a leak, not prevent it. Adding a new synthetic media fixture requires adding its path and SHA-256 to the allowlist and describing it here.
