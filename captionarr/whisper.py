"""Hears speech with faster-whisper on this computer. An optional install: ``requirements-speech.txt``.

The model is a local folder. Nothing is ever downloaded: a file that is missing is an error before anything is loaded.
"""

from __future__ import annotations

import functools
import hashlib
import importlib
import os
import pathlib
from collections.abc import Iterable, Iterator

from .recognition import Request, Word
from .speech import RATE, Limits, Passage

NEEDED = ("config.json", "model.bin", "tokenizer.json")  # without the last one the library would go online for it
# Every piece is heard for itself. With earlier text as context, hard passages collapse into repetition.
SETTINGS = {"beam_size": 7, "best_of": 7, "condition_on_previous_text": False, "vad_filter": False}
# Left to the library, which tries again or leaves a passage out by them. They are recorded beside the words. Whoever
# sets one here makes it part of the request, and all stored speech is heard again.
LIMITS = ("log_prob_threshold", "compression_ratio_threshold", "no_speech_threshold")
COMPUTE = {"cuda": "float16", "cpu": "int8_float32"}  # by their full names; "int8" would mean another one on each
ROOM = 223  # tokens of names. The library cuts what is longer without a word
SEED = 0  # hard passages are decoded by chance


class Missing(Exception):
    """Something has to be installed first. The message says what, and holds no path."""


def _library(name: str):
    try:
        return importlib.import_module(name)
    except ImportError as error:
        raise Missing(f"{name} is not installed; see requirements-speech.txt") from error


class Changed(Exception):
    """The files of the model are not those that the request names. Words of two models must never share a run."""


def _files(folder: pathlib.Path) -> dict[str, tuple]:
    """The files of a model, each with what changes when somebody replaces it or writes to it."""
    try:
        found = {p.name: p.stat() for p in folder.iterdir() if p.is_file() and not p.name.startswith(".")}
    except OSError as error:
        raise Missing("the folder of the speech model cannot be read") from error
    if missing := [name for name in NEEDED if name not in found]:
        raise Missing(f"the speech model has no {missing[0]}")
    return {name: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns) for name, s in found.items()}


def _digest(folder: pathlib.Path) -> tuple[str, dict[str, tuple]]:
    """Which model this is: the names and bytes of its files, never where they are. With the files as they were read."""
    files, whole = _files(folder), hashlib.sha256()
    try:
        for name in sorted(files):
            with open(folder / name, "rb") as f:
                whole.update(f"{name}\0{hashlib.file_digest(f, 'sha256').hexdigest()}\n".encode())
    except OSError as error:
        raise Missing("the folder of the speech model cannot be read") from error
    if _files(folder) != files:
        raise Changed("the speech model changed while it was read")
    return whole.hexdigest(), files


class Whisper:
    """A :class:`speech.Recognizer`. The model is loaded when a piece is heard, and not to look up old words.

    ``prompt`` reaches only the beginning of a piece. ``names`` are given to every window of 30 seconds, the most
    important first: those from the first one without room on are left out, and the request holds what was sent."""

    def __init__(
        self,
        folder,
        *,
        device: str | None = None,
        compute: str | None = None,
        language="en",
        prompt="",
        names: Iterable[str] = (),
    ):
        self.folder, self.language, self.prompt = pathlib.Path(folder), language, prompt
        if isinstance(names, str):
            raise ValueError("names are a list, not one text")
        names = tuple(names)
        if not all(isinstance(n, str) for n in names):
            raise ValueError("every name is a text")
        self.names = tuple(dict.fromkeys(name for n in names if (name := " ".join(n.split()))))
        if self.names and prompt:
            raise ValueError("give a prompt or names, not both")
        self._runtime = _library("ctranslate2")
        self.device = device or ("cuda" if self._runtime.get_cuda_device_count() else "cpu")
        if self.device not in COMPUTE:
            raise ValueError("the device is cuda or cpu")
        self.compute = compute or COMPUTE[self.device]

    @functools.cached_property
    def _request(self) -> Request:
        versions = f"faster-whisper {_library('faster_whisper').__version__}, ctranslate2 {self._runtime.__version__}"
        how = {**SETTINGS, "device": self.device, "compute": self.compute, "seed": SEED}
        revision, self._read = _digest(self.folder)
        prompt = self.prompt
        self._sent = self._fitting()  # after the digest, so that a tokenizer replaced since then is noticed
        if self._sent:
            prompt = ", ".join(self.names[: self._sent])
            how["prompt_as"] = "hotwords"  # only then, so that a run without names stays the same run
        return Request(versions, "whisper", revision, self.language, prompt, {}, how)

    def _fitting(self) -> int:
        """How many names have room, whole and from the first one on, counted as the library does."""
        if not self.names:
            return 0
        count = _library("tokenizers").Tokenizer.from_file(str(self.folder / "tokenizer.json"))
        for many in range(1, len(self.names) + 1):
            if len(count.encode(f" {', '.join(self.names[:many])}", add_special_tokens=False).ids) > ROOM:
                return many - 1
        return len(self.names)

    @property
    def left_out(self) -> tuple[str, ...]:
        """The names without room, which are not sent. Whoever shows a list of names can say so."""
        if not self.names:
            return ()
        self.request()  # counts them, for the files whose digest it holds
        return self.names[self._sent :]

    def request(self) -> Request:
        return self._request

    def _model(self):
        """A model that was never used. The chance goes on inside a loaded one and cannot be set back, so with the same
        one the words of a piece would depend on the pieces before it. Loading takes about a second."""
        asked, files = self.request(), _files(self.folder)  # all are there, so the library need not go online
        if files != self._read:  # touched, copied back or replaced: only the bytes can tell
            revision, files = _digest(self.folder)
            if revision != asked.revision:
                raise Changed("the speech model is not the one that was asked")
            self._read = files
        self._runtime.set_random_seed(SEED)
        model = _library("faster_whisper").WhisperModel(
            os.path.abspath(self.folder), device=self.device, compute_type=self.compute, local_files_only=True
        )
        if _files(self.folder) != files:
            raise Changed("the speech model changed while it was loaded")
        if model.model.compute_type != self.compute:  # it changes to another one with no more than a warning
            raise Missing(f"the model runs with {model.model.compute_type} here, not with {self.compute}")
        return model

    def hear(self, samples: bytes) -> Iterator[Word | Passage | Limits]:
        # As numbers and not as a file, which the library would decode once more with yet another library.
        sound = _library("numpy").frombuffer(samples, "<i2").astype("float32") / 32768
        length = len(samples) / 2 / RATE
        asked = self.request()
        way = asked.settings.get("prompt_as", "initial_prompt")
        segments, info = self._model().transcribe(
            sound, language=self.language or None, **{way: asked.prompt or None}, word_timestamps=True, **SETTINGS
        )
        used = {name: getattr(info.transcription_options, name) for name in LIMITS}  # as used, not as documented
        yield Limits(used, f"defaults of faster-whisper {_library('faster_whisper').__version__}")
        for segment in segments:
            for w in segment.words or ():
                if w.word.strip():
                    # It listens in windows of 30 seconds, filled up with silence, so a time can lie after the end.
                    start = min(max(0.0, float(w.start)), length)
                    yield Word(w.word, start, max(start, float(w.end)), min(1.0, max(0.0, float(w.probability))))
            start = min(max(0.0, float(segment.start)), length)
            silence = min(1.0, max(0.0, float(segment.no_speech_prob)))
            yield Passage(
                start, max(start, float(segment.end)), silence,
                float(segment.compression_ratio), float(segment.avg_logprob), segment.temperature,
            )  # fmt: skip
