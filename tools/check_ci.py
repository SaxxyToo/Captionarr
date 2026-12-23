"""Check local Markdown links and run the complete synthetic unittest suite offline."""

import re
import shutil
import sys
import unittest
from functools import cache
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"
# A missing suite must not silently downgrade an implementation to a docs-only check.
COMPANIONS = {
    "tools/check_protocol.py": "tests/test_protocol.py",
    "tests/fixtures/episodes/generate.py": "tests/test_episode_fixtures.py",
}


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


def modules(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from modules(item)
        else:
            yield type(item).__module__


def run_tests():
    if not TESTS.is_dir():
        if any((ROOT / name).exists() for name in COMPANIONS):
            print("missing test suite", file=sys.stderr)
            return False
        print("Tests: documentation only, no tests directory")
        return True
    for source, test in COMPANIONS.items():
        if (ROOT / source).exists() and not (ROOT / test).is_file():
            print(f"missing test suite: {test}", file=sys.stderr)
            return False
    if (TESTS / "test_episode_fixtures.py").is_file():
        missing = [tool for tool in ("ffmpeg", "ffprobe") if not shutil.which(tool)]
        if missing:
            print("missing media tools: " + ", ".join(missing), file=sys.stderr)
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
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    print(f"Tests: {result.testsRun} run, {len(result.skipped)} skipped")
    return bool(result.testsRun and result.wasSuccessful() and not result.skipped and not empty)


if __name__ == "__main__":
    sys.exit(0 if check_links() and run_tests() else 1)
