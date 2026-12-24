"""Check local Markdown links and run the complete synthetic unittest suite offline."""

import argparse
import ast
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import unittest
from functools import cache
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"
TOOL_EXEMPTIONS = {"__init__", "check_ci"}
MEDIA_SUFFIXES = {
    ".mkv", ".mks", ".mp4", ".m4v", ".avi", ".mov", ".webm", ".wmv", ".mpg",
    ".m2ts", ".mka", ".mp3", ".flac", ".wav", ".m4a", ".m4b", ".aac", ".ac3",
    ".eac3", ".dts", ".wma", ".ogg", ".opus",
    ".ass", ".ssa", ".srt", ".vtt", ".ttml", ".smi", ".sup", ".idx", ".sub",
}
ALLOWED_MEDIA = {
    "tests/fixtures/media/tone.wav": "f9bbe28bc5af66266961c931e2cd7ae4b6c3f863428ef2b1ade242690c42d327",
    "tests/fixtures/media/tone.ass": "dd72ef43d16d14bff0ae390cb4e9c4a40c461e0004765ca6935fa69e1d05f8ef",
}
SKIPPED_DIRS = {".git", "__pycache__", ".venv", "node_modules"}
REMOVAL_LINE = re.compile(r"^\s*Removes?\s+test:\s+`?(tests/[\w./-]+\.py)`?\.?\s*$", re.I)


def prose(path):
    fence = None
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if fence:
            if line.strip().startswith(fence) and not line.strip().strip(fence[0]):
                fence = None
        elif marker:
            fence = marker[1]
        else:
            yield number, line


@cache
def anchors(path):
    names = set()
    for _, line in prose(path):
        heading = re.match(r"^ {0,3}#{1,6}\s+(.+)", line)
        if heading:
            title = re.sub(r"\s+#+$", "", heading[1]).strip().lower()
            base = re.sub(r"[^\w -]", "", title).replace(" ", "-")
            name, index = base, 0
            while name in names:
                index += 1
                name = f"{base}-{index}"
            names.add(name)
    return names


def link_error(source, url):
    parsed = urlsplit(url)
    path = unquote(parsed.path)
    target = (source.parent / path).resolve() if path else source
    if not target.is_relative_to(ROOT):
        return "outside checkout"
    if not target.exists():
        return "missing target"
    if (
        parsed.fragment
        and target.suffix == ".md"
        and unquote(parsed.fragment) not in anchors(target)
    ):
        return "missing anchor"
    return None


def check_links():
    count = errors = 0
    files = list(ROOT.glob("*.md"))
    for section in (".github", "docs", "tests", "tools"):
        files.extend((ROOT / section).rglob("*.md"))
    for source in sorted(files):
        if not source.resolve().is_relative_to(ROOT):
            print(f"{source.relative_to(ROOT)} outside checkout", file=sys.stderr)
            errors += 1
            continue
        for number, line in prose(source):
            text = re.sub(r"(`+).*?\1", "", line)
            for match in re.finditer(r'\]\((?:<([^>]+)>|([^\s)]*))(?:\s+"[^"]*")?\)', text):
                url = match[1] or match[2]
                if url.startswith("//") or re.match(r"^[a-zA-Z][\w+.-]*:", url):
                    continue
                count += 1
                problem = link_error(source, url)
                if problem:
                    print(f"{source.relative_to(ROOT)}:{number} {problem}", file=sys.stderr)
                    errors += 1
    print(f"Markdown: {count} internal links, {errors} failures", flush=True)
    return not errors


def media_signature(head):
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return True
    if len(head) >= 12 and head[4:8] == b"ftyp":
        return True
    if head[:4] == b"RIFF" and head[8:12] in (b"WAVE", b"AVI "):
        return True
    if head[:4] in (b"fLaC", b"OggS"):
        return True
    if len(head) >= 389:
        if head[0] == 0x47 and head[188] == 0x47 and head[376] == 0x47:
            return True
        if head[4] == 0x47 and head[196] == 0x47 and head[388] == 0x47:
            return True
    return False


def subtitle_signature(head):
    try:
        text = head.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = head.decode("latin-1", "ignore")
    body = text.lstrip(" \t\r\n\ufeff")
    low = body[:16].lower()
    if low.startswith("[script info]") or body[:6].upper() == "WEBVTT":
        return True
    lines = body.splitlines()
    for index in range(min(len(lines) - 1, 4)):
        if re.fullmatch(r"\s*\d{1,5}\s*", lines[index]) and re.match(
            r"^\s*\d{1,2}:\d{2}:\d{2}[,.]\d{1,3}\s*-->\s*\d{1,2}:\d{2}:\d{2}[,.]\d{1,3}",
            lines[index + 1],
        ):
            return True
    return False


def media_files(root):
    root = Path(root).resolve()
    if (root / ".git").exists():
        done = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z"],
            capture_output=True, text=True, check=False,
        )
        if done.returncode == 0:
            return [root / name for name in done.stdout.split("\0") if name]
    found = []
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIPPED_DIRS)
        found.extend(Path(base) / name for name in sorted(files))
    return found


def media_problems(root=ROOT):
    root = Path(root).resolve()
    bad = []
    for path in media_files(root):
        if path.is_symlink() or not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        try:
            with open(path, "rb") as handle:
                head = handle.read(1024)
        except OSError:
            continue
        if relative in ALLOWED_MEDIA:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if digest != ALLOWED_MEDIA[relative]:
                bad.append(f"allowlisted media fixture changed: {relative}")
            continue
        if subtitle_signature(head):
            bad.append(f"media file not allowed: {relative} (subtitle text)")
        elif path.suffix.lower() in MEDIA_SUFFIXES:
            bad.append(f"media file not allowed: {relative}")
        elif media_signature(head):
            bad.append(f"media signature in a non-media file: {relative}")
    return bad


def check_media():
    problems = media_problems()
    for problem in problems:
        print(problem, file=sys.stderr)
    return not problems


def modules(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from modules(item)
        else:
            yield type(item).__module__


def present_test_modules():
    if not TESTS.is_dir():
        return set()
    return {p.relative_to(ROOT).as_posix() for p in TESTS.rglob("test*.py")}


def base_test_modules(base):
    """Test modules on the base revision, or None when the revision cannot be read."""
    if not base or base.startswith("-"):
        return None
    try:
        result = subprocess.run(
            ["git", "-C", str(ROOT), "ls-tree", "-r", "--name-only", base, "--", "tests"],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return {
        line
        for line in result.stdout.splitlines()
        if re.match(r"^tests/(?:.+/)?test.*\.py$", line)
    }


def pull_request_text():
    """Title and body from GitHub's event payload when one is present."""
    path = os.environ.get("GITHUB_EVENT_PATH")
    if not path:
        return ""
    try:
        event = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    pull = event.get("pull_request") if isinstance(event, dict) else None
    if not isinstance(pull, dict):
        return ""
    return "\n".join(str(pull.get(key) or "") for key in ("title", "body"))


def declared_removals(text):
    """Full test paths the pull request text asks to remove, one per line."""
    found = set()
    for line in text.splitlines():
        match = REMOVAL_LINE.match(line)
        if match:
            found.add(match[1])
    return found


def removed_test_modules(base):
    """Modules that existed on the base revision and are gone without a removal line."""
    old = base_test_modules(base)
    if old is None:
        return None
    declared = declared_removals(pull_request_text())
    return sorted((old - present_test_modules()) - declared)


def missing_suite():
    """The first tool module whose companion test file is missing, if any."""
    tools = ROOT / "tools"
    if not tools.is_dir():
        return None
    for module in sorted(tools.glob("*.py")):
        if module.stem in TOOL_EXEMPTIONS:
            continue
        stem = module.stem.removeprefix("check_")
        expected = TESTS / f"test_{stem}.py"
        if not expected.is_file():
            return expected.relative_to(ROOT).as_posix()
    return None


def stray_test_classes():
    """Files with test classes that discovery never runs because their name misses test*.py."""
    if not TESTS.is_dir():
        return []
    stray = []
    for path in sorted(TESTS.rglob("*.py")):
        if path.name == "__init__.py" or path.name.startswith("test"):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (OSError, UnicodeDecodeError, SyntaxError, ValueError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and any(
                (base.attr if isinstance(base, ast.Attribute) else getattr(base, "id", ""))
                .endswith("TestCase")
                for base in node.bases
            ):
                stray.append(path.relative_to(ROOT).as_posix())
                break
    return stray


def run_tests(base=None):
    missing = missing_suite()
    if not TESTS.is_dir():
        if missing:
            print(f"missing test suite: {missing}", file=sys.stderr)
            return False
        print("Tests: documentation only, no tests directory")
        return True
    if missing:
        print(f"missing test suite: {missing}", file=sys.stderr)
        return False
    if base:
        gone = removed_test_modules(base)
        if gone is None:
            print(f"cannot read base revision: {base}", file=sys.stderr)
            return False
        for path in gone:
            print(
                f"missing test module: {path} (name it in the pull request if intended)",
                file=sys.stderr,
            )
        if gone:
            return False
    if (TESTS / "test_episode_fixtures.py").is_file():
        missing_tools = [tool for tool in ("ffmpeg", "ffprobe") if not shutil.which(tool)]
        if missing_tools:
            print("missing media tools: " + ", ".join(missing_tools), file=sys.stderr)
            return False

    sys.path.insert(0, str(ROOT))
    suite = unittest.TestLoader().discover(str(TESTS), pattern="test*.py", top_level_dir=str(ROOT))
    discovered = set(modules(suite))
    if not discovered:
        print("no tests discovered", file=sys.stderr)
        return False
    empty = [
        p.relative_to(ROOT)
        for p in TESTS.rglob("test*.py")
        if ".".join(p.relative_to(ROOT).with_suffix("").parts) not in discovered
    ]
    for path in sorted(empty):
        print(f"no tests discovered from {path}", file=sys.stderr)
    stray = stray_test_classes()
    for path in stray:
        print(f"test class in a file unittest never runs: {path}", file=sys.stderr)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    expected = len(result.expectedFailures)
    print(f"Tests: {result.testsRun} run, {len(result.skipped)} skipped, {expected} expected failures")
    for test, reason in result.expectedFailures:
        print(f"expected failure: {test.id()}: {reason}", file=sys.stderr)
    return bool(
        result.testsRun
        and result.wasSuccessful()
        and not result.skipped
        and not expected
        and not empty
        and not stray
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base",
        help="compare test modules with this revision; a removed module must be named in the PR",
    )
    args = parser.parse_args(argv)
    print(f"SQLite runtime {sqlite3.sqlite_version}", flush=True)
    base = args.base or os.environ.get("CHECK_CI_BASE") or None
    return 0 if check_links() and check_media() and run_tests(base) else 1


if __name__ == "__main__":
    sys.exit(main())
