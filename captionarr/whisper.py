"""Hears speech with faster-whisper on this computer. An optional install: ``requirements-speech.txt``.

The model is a local folder. Nothing is ever downloaded: a file that is missing is an error before anything is loaded.
"""

from __future__ import annotations

import functools
import hashlib
import importlib
import os
import pathlib
from collections.abc import Iterator

from .recognition import Request, Word
from .speech import RATE

NEEDED = ("config.json", "model.bin", "tokenizer.json")  # without the last one the library would go online for it
# Every piece is heard for itself. With earlier text as context, hard passages collapse into repetition.
SETTINGS = {"beam_size": 7, "best_of": 7, "condition_on_previous_text": False, "vad_filter": False}
COMPUTE = {"cuda": "float16", "cpu": "int8_float32"}  # by their full names; "int8" would mean another one on each
SEED = 0  # hard passages are decoded by chance


class Missing(Exception):
    """Something has to be installed first. The message says what, and holds no path."""


def _library(name: str):
    try:
        return importlib.import_module(name)
    except ImportError as error:
        raise Missing(f"{name} is not installed; see requirements-speech.txt") from error


def _digest(folder: pathlib.Path) -> str:
    """Which model this is: the names and bytes of its files, never where they are."""
    try:
        files = sorted(p for p in folder.iterdir() if p.is_file() and not p.name.startswith("."))
        if missing := [name for name in NEEDED if name not in {p.name for p in files}]:
            raise Missing(f"the speech model has no {missing[0]}")
        whole = hashlib.sha256()
        for path in files:
            with open(path, "rb") as f:
                whole.update(f"{path.name}\0{hashlib.file_digest(f, 'sha256').hexdigest()}\n".encode())
    except OSError as error:
        raise Missing("the folder of the speech model cannot be read") from error
    return whole.hexdigest()


class Whisper:
    """A :class:`speech.Recognizer`. The model is loaded when a piece is heard, and not to look up old words."""

    def __init__(self, folder, *, device: str | None = None, compute: str | None = None, language="en", prompt=""):
        self.folder, self.language, self.prompt = pathlib.Path(folder), language, prompt
        self._runtime = _library("ctranslate2")
        self.device = device or ("cuda" if self._runtime.get_cuda_device_count() else "cpu")
        if self.device not in COMPUTE:
            raise ValueError("the device is cuda or cpu")
        self.compute = compute or COMPUTE[self.device]

    @functools.cached_property
    def _request(self) -> Request:
        versions = f"faster-whisper {_library('faster_whisper').__version__}, ctranslate2 {self._runtime.__version__}"
        how = {**SETTINGS, "device": self.device, "compute": self.compute, "seed": SEED}
        return Request(versions, "whisper", _digest(self.folder), self.language, self.prompt, {}, how)

    def request(self) -> Request:
        return self._request

    def _model(self):
        """A model that was never used. The chance goes on inside a loaded one and cannot be set back, so with the same
        one the words of a piece would depend on the pieces before it. Loading takes about a second."""
        self.request()  # every file is there, so the library has no reason to go online
        self._runtime.set_random_seed(SEED)
        model = _library("faster_whisper").WhisperModel(
            os.path.abspath(self.folder), device=self.device, compute_type=self.compute, local_files_only=True
        )
        if model.model.compute_type != self.compute:  # it changes to another one with no more than a warning
            raise Missing(f"the model runs with {model.model.compute_type} here, not with {self.compute}")
        return model

    def hear(self, samples: bytes) -> Iterator[Word]:
        # As numbers and not as a file, which the library would decode once more with yet another library.
        sound = _library("numpy").frombuffer(samples, "<i2").astype("float32") / 32768
        length = len(samples) / 2 / RATE
        segments, _ = self._model().transcribe(
            sound, language=self.language or None, initial_prompt=self.prompt or None, word_timestamps=True, **SETTINGS
        )
        for segment in segments:
            for w in segment.words or ():
                if w.word.strip():
                    # It listens in windows of 30 seconds, filled up with silence, so a time can lie after the end.
                    start = min(max(0.0, float(w.start)), length)
                    yield Word(w.word, start, max(start, float(w.end)), min(1.0, max(0.0, float(w.probability))))
