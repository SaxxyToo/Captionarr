"""C25. Put one validated subtitle into a separate copy of a video and publish it.

The source video is only read. FFmpeg copies every existing stream without
re-encoding, adds one subtitle track (ASS, the validated bytes), and writes a
disposable temporary file outside the destination folder. The file is reopened
and checked (streams, new track language/title/type, subtitle events and a video
decode), then handed to ``publish.publish`` as a streamed file source so the
existing ownership, generation, swap and verification rules stay the only route
to the destination. An unrelated existing file is refused untouched; the source
video path is never a destination.
"""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import tempfile

from . import publish


class EmbedError(Exception):
    """The embedded video could not be built or verified."""


def _run(args):
    return subprocess.run(args, capture_output=True, text=True, check=False)


def _probe(path):
    done = _run([
        "ffprobe", "-v", "error", "-show_entries",
        "stream=index,codec_type,codec_name:stream_tags=language,title:stream_disposition=default",
        "-of", "json", str(path),
    ])
    if done.returncode:
        raise EmbedError(f"ffprobe could not read the video (exit {done.returncode})")
    try:
        return json.loads(done.stdout).get("streams", [])
    except ValueError as error:
        raise EmbedError("ffprobe returned unreadable output") from error


def _dialogue(bytes_ass: bytes) -> list[str]:
    try:
        lines = bytes_ass.decode("utf-8").splitlines()
    except UnicodeDecodeError as error:
        raise EmbedError("the subtitle is not UTF-8 text") from error
    return [line for line in lines if line.startswith("Dialogue:")]


def _check_source(streams):
    video = [s for s in streams if s.get("codec_type") == "video"]
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    if not video:
        raise EmbedError("the source video has no picture stream")
    return video, audio


def build(source, ass_data, *, language="eng", title="Captionarr"):
    """Return (output path, probe streams) for a separate video with the subtitle embedded.

    The caller owns the returned temporary directory; use :func:`embed` for the
    full build-verify-publish path which cleans it up.
    """
    if not isinstance(ass_data, (bytes, bytearray)) or not bytes(ass_data):
        raise EmbedError("the subtitle must be non-empty bytes")
    ass_data = bytes(ass_data)
    dialogue = _dialogue(ass_data)
    source = pathlib.Path(source)
    if not source.is_absolute() or source.is_symlink() or not source.is_file():
        raise EmbedError("the source video must be an absolute regular file")
    source_streams = _probe(source)
    video, audio = _check_source(source_streams)
    existing_subtitles = [s for s in source_streams if s.get("codec_type") == "subtitle"]
    new_index = len(existing_subtitles)

    folder = pathlib.Path(tempfile.mkdtemp(prefix="captionarr-embed-"))
    try:
        subtitle_file = folder / "subtitle.ass"
        subtitle_file.write_bytes(ass_data)
        output = folder / "embedded.mkv"
        done = _run([
            "ffmpeg", "-v", "error", "-nostdin", "-y",
            "-i", str(source), "-i", str(subtitle_file),
            "-map", "0", "-map", "1:0", "-c", "copy",
            "-metadata:s:s:%d" % new_index, f"language={language}",
            "-metadata:s:s:%d" % new_index, f"title={title}",
            "-f", "matroska", str(output),
        ])
        if done.returncode or not output.is_file() or output.stat().st_size == 0:
            raise EmbedError(f"ffmpeg could not embed the subtitle (exit {done.returncode})")

        streams = _probe(output)
        out_video = [s for s in streams if s.get("codec_type") == "video"]
        out_audio = [s for s in streams if s.get("codec_type") == "audio"]
        out_subtitles = [s for s in streams if s.get("codec_type") == "subtitle"]
        if ([s.get("codec_name") for s in out_video] != [s.get("codec_name") for s in video]
                or [s.get("codec_name") for s in out_audio] != [s.get("codec_name") for s in audio]):
            raise EmbedError("the copied picture or audio streams did not match the source")
        if len(out_subtitles) != len(existing_subtitles) + 1:
            raise EmbedError("the output does not hold exactly one added subtitle track")
        added = out_subtitles[new_index]
        tags = added.get("tags") or {}
        if added.get("codec_name") != "ass":
            raise EmbedError("the added subtitle track is not ASS")
        if tags.get("language") != language or tags.get("title") != title:
            raise EmbedError("the added subtitle track does not carry the expected language and title")
        if (added.get("disposition") or {}).get("default", 0) != 0:
            raise EmbedError("the added subtitle track must not be the default track")
        extracted = _run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(output),
                          "-map", f"0:s:{new_index}", "-f", "ass", "-"])
        if extracted.returncode:
            raise EmbedError("the added subtitle track could not be read back")
        if _dialogue(extracted.stdout.encode("utf-8")) != dialogue:
            raise EmbedError("the embedded subtitle events do not match the validated subtitle")
        playback = _run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(output),
                         "-map", f"0:v:{0}", "-f", "null", "-"])
        if playback.returncode:
            raise EmbedError("the embedded video did not decode")
        return output, streams
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def embed(store, *, job, worker, attempt, source, destination, ass_data, now=None,
          language="eng", title="Captionarr", restore_from=None):
    """Build a separate embedded video and publish it through ``publish.publish``."""
    if not isinstance(source, (str, os.PathLike)) or not isinstance(destination, (str, os.PathLike)):
        raise StoreError("source and destination must be paths")
    source_text = os.path.normpath(os.path.abspath(os.fspath(source)))
    destination_text = os.path.normpath(os.path.abspath(os.fspath(destination)))
    if source_text == destination_text:
        raise publish.Refused("the destination is the source video")
    if os.path.exists(destination_text) and os.path.exists(source_text):
        try:
            if os.path.samefile(source_text, destination_text):
                raise publish.Refused("the destination is the source video")
        except OSError:
            pass
    output, _streams = build(source_text, ass_data, language=language, title=title)
    folder = output.parent
    try:
        return publish.publish(store, job=job, worker=worker, attempt=attempt,
                               destination=destination_text, source=str(output), now=now,
                               restore_from=restore_from)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
