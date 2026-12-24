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

NEEDED = ("config.json", "model.bin", "tokenizer.json")
PROGRAMS = ("ffmpeg", "ffprobe")


def programs() -> list[str]:
    """Which of the two programs are missing, by name."""
    return [one for one in PROGRAMS if shutil.which(one) is None]


def model(folder: pathlib.Path | None) -> tuple[bool, str]:
    """Whether a folder looks like a model the library will load: the three files, each with something in it."""
    if folder is None:
        return True, "no model asked for"
    if not folder.is_dir():
        return False, f"there is no model folder at {folder.name}"
    for name in NEEDED:
        one = folder / name
        if not one.is_file():
            return False, f"the model has no {name}"
        if one.stat().st_size == 0:
            return False, f"the model's {name} is empty"
    return True, f"a model of {sum((folder / n).stat().st_size for n in NEEDED) / 2**20:.0f} MiB"


def runtime(asked: bool) -> tuple[bool, str]:
    """Whether the speech library is installed, which only matters when a model is. Nothing is imported."""
    if not asked:
        return True, "no model asked for, so no speech library is needed"
    absent = []
    for one in ("faster_whisper", "ctranslate2"):
        try:
            if find_spec(one) is None:
                absent.append(one)
        except (ImportError, ValueError):
            absent.append(one)
    if absent:
        return False, ", ".join(absent) + " is not installed (pip install -r requirements-speech.txt)"
    return True, "faster-whisper and ctranslate2 are installed"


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
