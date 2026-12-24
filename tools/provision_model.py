"""Fetches one speech model into a folder, and checks it afterwards.

A model is a folder holding ``config.json``, ``model.bin`` and ``tokenizer.json``; without the last the library
would go to the network for it, which is why :mod:`captionarr.whisper` refuses a folder that lacks it. Nothing
else in this project downloads anything, so this file is the only place a connection is opened, and it runs
only when somebody names a model.

    python3 -B tools/provision_model.py --list
    python3 -B tools/provision_model.py small --into models
    python3 -B tools/provision_model.py --check small --into models

What it writes is the folder the library expects and nothing else. The record of what was fetched sits beside
it, as ``<name>.json``, so no file inside a model folder is one the library would digest as part of the model.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import sys
import urllib.error
import urllib.request

NEEDED = ("config.json", "model.bin", "tokenizer.json")
SOURCE = "https://huggingface.co"
PART = ".part"

# What each name means, in bytes as the publisher serves them, read from the resolve URLs on 24 December 2026.
# A file of another size is a truncated download or another model, and neither is taken quietly. The catalogue
# is deliberately short: which models an installation offers is the owner's decision, not a default.
MODELS: dict[str, dict] = {
    "large-v3": {
        "repo": "Systran/faster-whisper-large-v3",
        "files": {"config.json": 2394, "model.bin": 3087284237, "tokenizer.json": 2480617},
    },
    "small": {
        "repo": "Systran/faster-whisper-small",
        "files": {"config.json": 2370, "model.bin": 483546902, "tokenizer.json": 2203239, "vocabulary.txt": 459861},
    },
}


class Refused(Exception):
    """What was asked cannot be done as asked. The message says which file or name, and never a private path."""


def catalogue() -> str:
    """One line per model, with its size, for a person deciding what to fetch."""
    lines = []
    for name, spec in sorted(MODELS.items()):
        size = sum(spec["files"].values())
        lines.append(f"{name:<10} {size / 2**20:8.0f} MiB  {spec['repo']}")
    return "\n".join(lines)


def address(source: str, repo: str, name: str) -> str:
    """Where one file of one model is, under a base that mirrors the publisher: ``<base>/<repo>/resolve/main``."""
    base = source.rstrip("/")
    if not base.startswith(("http://", "https://", "file://")):
        base = pathlib.Path(base).resolve().as_uri()
    return f"{base}/{repo}/resolve/main/{name}"


def fetch(url: str, path: pathlib.Path, size: int) -> None:
    """Write one file, all of it or none of it. A short answer, a long answer or an error leaves nothing behind."""
    part = path.with_name(path.name + PART)
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "captionarr-provision"})
        with urllib.request.urlopen(request, timeout=120) as answer, open(part, "wb") as out:
            while chunk := answer.read(1 << 20):
                out.write(chunk)
        got = part.stat().st_size
        if got != size:
            raise Refused(f"{path.name} came to {got} bytes where {size} were expected")
        os.replace(part, path)
    except urllib.error.HTTPError as error:
        raise Refused(f"{path.name} could not be fetched: the source answered {error.code}") from error
    except urllib.error.URLError as error:
        raise Refused(f"{path.name} could not be fetched: {error.reason}") from error
    finally:
        if part.exists():
            part.unlink()


def digest(folder: pathlib.Path) -> tuple[str, dict]:
    """Which model this is: the names and bytes of its files, never where they are — as ``whisper`` reads it."""
    try:
        files = {p.name: p for p in folder.iterdir() if p.is_file() and not p.name.startswith(".")}
    except OSError as error:
        raise Refused("the folder of the speech model cannot be read") from error
    if missing := [name for name in NEEDED if name not in files]:
        raise Refused(f"the speech model has no {missing[0]}")
    whole, each = hashlib.sha256(), {}
    try:
        for name in sorted(files):
            with open(files[name], "rb") as handle:
                one = hashlib.file_digest(handle, "sha256").hexdigest()
            each[name] = {"size": files[name].stat().st_size, "sha256": one}
            whole.update(f"{name}\0{one}\n".encode())
    except OSError as error:
        raise Refused("a file of the speech model cannot be read") from error
    return whole.hexdigest(), each


def provision(name: str, into: pathlib.Path, source: str = SOURCE, force: bool = False) -> str:
    """Fetch one model into ``into/name`` and write its record beside the folder. Returns the digest."""
    if name not in MODELS:
        raise Refused(f"there is no model called {name}; the catalogue holds {', '.join(sorted(MODELS))}")
    spec, folder = MODELS[name], into / name
    if folder.exists() and any(folder.iterdir()):
        if not force:
            raise Refused(f"{name} is already there; say --force to fetch it again over itself")
    folder.mkdir(parents=True, exist_ok=True)
    sizes = dict(spec["files"])
    if missing := [one for one in NEEDED if one not in sizes]:
        raise Refused(f"the catalogue entry for {name} does not name {missing[0]}")
    for file_name, size in sorted(sizes.items()):
        fetch(address(source, spec["repo"], file_name), folder / file_name, size)
    whole, each = digest(folder)
    record = {"name": name, "repo": spec["repo"], "source": source, "digest": whole, "files": each}
    (into / f"{name}.json").write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return whole


def check(name: str, into: pathlib.Path) -> str:
    """Compare a folder with its record. Returns the digest; raises when anything differs."""
    folder, record = into / name, into / f"{name}.json"
    if not folder.is_dir():
        raise Refused(f"there is no model folder at {name} in the place given")
    if not record.is_file():
        raise Refused(f"{name} has no record beside it, so what it should be is not known")
    said = json.loads(record.read_text(encoding="utf-8"))
    whole, each = digest(folder)
    if whole != said["digest"]:
        changed = sorted(set(each) ^ set(said["files"])) or [
            one for one in each if one not in said["files"] or each[one] != said["files"][one]
        ]
        raise Refused(f"{name} is not what was fetched: {', '.join(changed[:3])} differs")
    return whole


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch one speech model, or check one already fetched.")
    parser.add_argument("name", nargs="?", help="a model from the catalogue")
    parser.add_argument("--into", type=pathlib.Path, default=pathlib.Path("models"), help="where models live")
    parser.add_argument("--source", default=SOURCE, help="a base that mirrors the publisher, or a path")
    parser.add_argument("--force", action="store_true", help="fetch again over a folder that is not empty")
    parser.add_argument("--check", action="store_true", help="compare a folder with what was fetched")
    parser.add_argument("--list", action="store_true", help="show the catalogue")
    said = parser.parse_args(argv)
    if said.list:
        print(catalogue())
        return 0
    if not said.name:
        parser.error("name a model, or say --list")
    try:
        if said.check:
            print(check(said.name, said.into))
        else:
            print(provision(said.name, said.into, said.source, said.force))
    except Refused as error:
        print(f"refused: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
