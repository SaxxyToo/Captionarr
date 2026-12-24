"""Fetches one speech model into a folder, and checks it afterwards.

A model is a folder holding at least ``config.json``, ``model.bin`` and ``tokenizer.json``; without the last the
library would go to the network for it, which is why :mod:`captionarr.whisper` refuses a folder that lacks it.
Nothing else in this project downloads anything, so this is the only place a connection is opened, and it runs
only when somebody names a model.

    python3 -B tools/provision_model.py --list
    python3 -B tools/provision_model.py small --into models
    python3 -B tools/provision_model.py --check small --into models

Two rules make the result trustworthy:

* **The catalogue pins a commit and a SHA-256 for each file**, so a branch that moves under us is refused rather
  than becoming the model. The commit is the publisher's own ``x-repo-commit``; the hashes are the bytes.
* **Everything is fetched into a folder beside the target and moved into place when it is complete**, so a
  failure halfway leaves no half model, and fetching again after a failure is not refused as already there.

What it writes is the folder the library expects and nothing else. The record of what was fetched sits beside
it, as ``<name>.json``, so no file inside a model folder is one the library would digest as part of the model.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import pathlib
import shutil
import sys
import urllib.error
import urllib.request

NEEDED = ("config.json", "model.bin", "tokenizer.json")
SOURCE = "https://huggingface.co"
STAGE = ".part"

# What each name means: a repository, the commit its files were read at, and the size and SHA-256 of each file.
# Read on 24 December 2026 — a large file's hash from the publisher's x-linked-etag, which was proved equal to
# the hash of the file itself before it was written here; a small file's, from the bytes. A file of another size
# or another digest is a different model, and neither is taken quietly. The catalogue is deliberately short:
# which models an installation offers is the owner's decision, not a default.
MODELS: dict[str, dict] = {
    "large-v3": {
        "repo": "Systran/faster-whisper-large-v3",
        "commit": "edaa852ec7e145841d8ffdb056a99866b5f0a478",
        "files": {
            "config.json": (2394, "a9306624f5ec14270a014b647e5c316b6e03a662c369758d1b90697a7b0655b9"),
            "model.bin": (3087284237, "69f74147e3334731bc3a76048724833325d2ec74642fb52620eda87352e3d4f1"),
            "preprocessor_config.json": (340, "7ccc62c6f2765af1f3b46c00c9b5894426835a05021c8b9c01eecb6dfb542711"),
            "tokenizer.json": (2480617, "6d8cbd7cd0d8d5815e478dac67b85a26bbe77c1f5e0c6d76d1ce2abc0e5f21ca"),
            "vocabulary.json": (1068114, "c69260f2ab26d659b7c398f9a2b2b48ed0df16c3b47d7326782fd9cba71690c1"),
        },
    },
    "large-v3-turbo": {
        "repo": "dropbox-dash/faster-whisper-large-v3-turbo",
        "commit": "0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf",
        "files": {
            "config.json": (2263, "b0253ea6c0d3bea6b1e19e91a02acfd3b53f4467362efcb5a3e6b16c9b3a9b7e"),
            "model.bin": (1617884929, "e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da"),
            "preprocessor_config.json": (340, "7ccc62c6f2765af1f3b46c00c9b5894426835a05021c8b9c01eecb6dfb542711"),
            "tokenizer.json": (2710337, "297b13372ac43916285644fb9687add3cc62ee2a1adb60da3dc25cc94c1871fd"),
            "vocabulary.json": (1068114, "c69260f2ab26d659b7c398f9a2b2b48ed0df16c3b47d7326782fd9cba71690c1"),
        },
    },
    "small": {
        "repo": "Systran/faster-whisper-small",
        "commit": "536b0662742c02347bc0e980a01041f333bce120",
        "files": {
            "config.json": (2370, "b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828"),
            "model.bin": (483546902, "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671"),
            "tokenizer.json": (2203239, "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab"),
            "vocabulary.txt": (459861, "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913"),
        },
    },
}



class Refused(Exception):
    """What was asked cannot be done as asked. The message says which name or file, and never a private path."""


def why(error: Exception) -> str:
    """What went wrong, without the path that the text of the error may hold."""
    return getattr(error, "strerror", None) or type(error).__name__


def catalogue() -> str:
    """One line per model, with its size and how many files it takes, for a person deciding what to fetch."""
    lines = []
    for name, spec in sorted(MODELS.items()):
        size = sum(one[0] for one in spec["files"].values())
        lines.append(f"{name:<16} {size / 2**20:8.0f} MiB  {len(spec['files'])} files  {spec['repo']}")
    return "\n".join(lines)


def address(source: str, spec: dict, name: str) -> str:
    """Where one file is, at the commit the catalogue pins: ``<base>/<repo>/resolve/<commit>/<file>``."""
    base = source.rstrip("/")
    if not base.startswith(("http://", "https://", "file://")):
        base = pathlib.Path(base).resolve().as_uri()
    return f"{base}/{spec['repo']}/resolve/{spec['commit']}/{name}"


def fetch(url: str, path: pathlib.Path, size: int, want: str) -> None:
    """Write one file and prove it: the length and the digest the catalogue names, or nothing at all."""
    part = path.with_name(path.name + STAGE)
    whole = hashlib.sha256()
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "captionarr-provision"})
        with urllib.request.urlopen(request, timeout=120) as answer, open(part, "wb") as out:
            while chunk := answer.read(1 << 20):
                whole.update(chunk)
                out.write(chunk)
        got = part.stat().st_size
        if got != size:
            raise Refused(f"{path.name} came to {got} bytes where {size} were expected")
        if whole.hexdigest() != want:
            raise Refused(f"{path.name} is not the file the catalogue names: its digest differs")
        os.replace(part, path)
    except urllib.error.HTTPError as error:
        raise Refused(f"{path.name} could not be fetched: the source answered {error.code}") from error
    except urllib.error.URLError as error:
        reason = why(error.reason) if isinstance(error.reason, OSError) else "the source cannot be read"
        raise Refused(f"{path.name} could not be fetched: {reason}") from error
    except (http.client.HTTPException, ValueError) as error:  # no HTTP, an answer that breaks off, or a bad address
        raise Refused(f"{path.name} could not be fetched: {type(error).__name__}") from error
    except OSError as error:
        # A connection cut while reading, a full disk and a timeout all arrive here, and none of them should
        # show a traceback: the message is what is printed, and a traceback carries local paths.
        raise Refused(f"{path.name} could not be written: {why(error)}") from error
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


def swap(staging: pathlib.Path, folder: pathlib.Path, fresh: pathlib.Path, record: pathlib.Path) -> None:
    """Put the new model and its record in place. When a step fails, the old ones are back as they were."""
    aside, had = folder.with_name(f".{folder.name}.old"), folder.exists()
    if had:
        os.replace(folder, aside)
    try:
        os.replace(staging, folder)
        os.replace(fresh, record)
    except BaseException:
        if folder.exists():
            os.replace(folder, staging)
        if had:
            os.replace(aside, folder)
        raise
    shutil.rmtree(aside, ignore_errors=True)


def recover(folder: pathlib.Path, fresh: pathlib.Path) -> None:
    """After a run that was stopped inside ``swap``: the old model counts until the new record is in place."""
    aside = folder.with_name(f".{folder.name}.old")
    if not aside.exists():
        return
    if folder.exists() and not fresh.exists():
        shutil.rmtree(aside)
        return
    if folder.exists():
        shutil.rmtree(folder)
    os.replace(aside, folder)


def provision(name: str, into: pathlib.Path, source: str = SOURCE, force: bool = False) -> str:
    """Fetch one model into ``into/name``, and write its record beside the folder. Returns the digest."""
    if name not in MODELS:
        raise Refused(f"there is no model called {name}; the catalogue holds {', '.join(sorted(MODELS))}")
    try:
        return _provision(name, into, source, force)
    except OSError as error:
        raise Refused(f"{name} could not be put in place: {why(error)}") from error


def _provision(name: str, into: pathlib.Path, source: str, force: bool) -> str:
    spec, folder = MODELS[name], into / name
    fresh = into / f".{name}.json"  # the new record, until the new model is in place
    if folder.is_symlink():
        raise Refused(f"{name} is a link in that place, and only a real folder is written")
    recover(folder, fresh)
    if folder.exists() and any(folder.iterdir()) and not force:
        raise Refused(f"{name} is already there; say --force to fetch it again over itself")
    into.mkdir(parents=True, exist_ok=True)
    staging = into / f".{name}"  # a folder of our own beside the target, so nothing half-built is ever the model
    if staging.exists():
        shutil.rmtree(staging)  # left by a run that did not finish
    staging.mkdir()
    try:
        for file_name, (size, want) in sorted(spec["files"].items()):
            fetch(address(source, spec, file_name), staging / file_name, size, want)
        whole, each = digest(staging)
        record = {
            "name": name,
            "repo": spec["repo"],
            "commit": spec["commit"],
            "source": source,
            "digest": whole,
            "files": each,
        }
        fresh.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        swap(staging, folder, fresh, into / f"{name}.json")
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        if not folder.with_name(f".{name}.old").exists():  # else the next run needs it, to know which one counts
            fresh.unlink(missing_ok=True)
    return whole


def recorded(record: pathlib.Path) -> tuple[str, dict[str, int], dict]:
    """The digest that a record states, the size of each file, and all it says about the files."""
    try:
        said = json.loads(record.read_text(encoding="utf-8"))
        return str(said["digest"]), {str(name): int(one["size"]) for name, one in said["files"].items()}, said["files"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise Refused(f"the record of {record.stem} cannot be read, so what it should be is not known") from error


def check(name: str, into: pathlib.Path) -> str:
    """Compare a folder with its record. Return the digest; refuse when anything differs."""
    folder, record = into / name, into / f"{name}.json"
    if not folder.is_dir():
        raise Refused(f"{name} has no folder in that place")
    if not record.is_file():
        raise Refused(f"{name} has no record beside it, so what it should be is not known")
    want, _, files = recorded(record)
    whole, each = digest(folder)
    if whole != want:
        changed = sorted(set(each) ^ set(files)) or [one for one in each if each[one] != files.get(one)]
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
        print(check(said.name, said.into) if said.check else provision(said.name, said.into, said.source, said.force))
    except Refused as error:
        print(f"refused: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
