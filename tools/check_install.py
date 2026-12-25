"""Says whether this installation can work, and why not when it cannot.

Run it after an install, and as the health of a container. It looks at the things that fail silently otherwise:
the two programs speech and the episode suite need, a model folder the library will accept, and a state
folder that can be written.

    python3 -B tools/check_install.py --model models/small --state state

Every check prints one line. ``ok`` or ``missing`` first, so a person and a health check can both read it. The
exit status is 0 when everything is there and 1 when anything is not. Nothing is downloaded and no model is
loaded: this answers "is it there", not "is it any good", and hashing three gigabytes is not a health check.
"""

from __future__ import annotations

import argparse
import pathlib
import shutil
import sys
from importlib.util import find_spec

from provision_model import MODELS, NEEDED, Refused, recorded

PROGRAMS = ("ffmpeg", "ffprobe")


def programs() -> list[str]:
    """Which of the two programs are missing, by name."""
    return [one for one in PROGRAMS if shutil.which(one) is None]


def model(folder: pathlib.Path | None) -> tuple[bool, str]:
    """Whether every file of the model is there, by its record or else by the catalogue. Nothing is hashed.

    A model that nobody recorded and whose name is not in the catalogue can only be asked for the three files that
    every model has, and the line says so."""
    if folder is None:
        return True, "no model asked for"
    if not folder.is_dir():
        return False, f"there is no model folder at {folder.name}"
    folder = folder.absolute()  # so that "." has a name too
    record = folder.with_name(f"{folder.name}.json")
    try:
        if record.exists():
            sizes = recorded(record)[1]
        else:
            sizes = dict.fromkeys(MODELS.get(folder.name, {}).get("files", ()))
        total = 0
        for name in sorted({*NEEDED, *sizes}):
            one = folder / name
            if not one.is_file():
                return False, f"the model has no {name}"
            size = one.stat().st_size
            if size == 0:
                return False, f"the model's {name} is empty"
            if sizes.get(name) not in (None, size):
                return False, f"the model's {name} has {size} bytes where its record says {sizes[name]}"
            total += size
    except Refused as error:
        return False, str(error)
    except OSError:
        return False, "the model folder cannot be read"
    looked = f"all {len(sizes)} files there" if sizes else "no record, so only three files were looked at"
    return True, f"a model of {total / 2**20:.0f} MiB, {looked}"


def runtime(asked: bool) -> tuple[bool, str]:
    """Whether the speech library is installed, which only matters when a model is. Nothing is imported."""
    if not asked:
        return True, "no model asked for, so no speech library is needed"
    absent = []
    for one in ("faster_whisper", "ctranslate2", "tokenizers"):
        try:
            if find_spec(one) is None:
                absent.append(one)
        except (ImportError, ValueError):
            absent.append(one)
    if absent:
        return False, ", ".join(absent) + " is not installed (pip install -r requirements-speech.txt)"
    return True, "faster-whisper, ctranslate2 and tokenizers are installed"


def writable(state: pathlib.Path | None) -> tuple[bool, str]:
    """Whether the state folder can be created and written, which a run needs before it needs anything else."""
    if state is None:
        return True, "no state asked for"
    try:
        state.mkdir(parents=True, exist_ok=True)
        probe = state / ".check_install"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError:
        return False, "the state folder cannot be written"
    return True, "the state folder can be written"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Say whether this installation can work.")
    parser.add_argument("--model", type=pathlib.Path, help="a folder of a faster-whisper model")
    parser.add_argument("--state", type=pathlib.Path, help="where the database and the cache live")
    said = parser.parse_args(argv)

    missing = programs()
    checks = [
        (not missing, "ffprobe and ffmpeg are on the path" if not missing else "missing: " + ", ".join(missing)),
        model(said.model),
        runtime(said.model is not None),
        writable(said.state),
    ]
    for fine, line in checks:
        print(f"{'ok' if fine else 'missing'}  {line}")
    return 0 if all(fine for fine, _ in checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
