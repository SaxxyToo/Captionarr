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
import tempfile

from . import jobs, observe, publish
from .store import StoreError


class EmbedError(Exception):
    """The embedded video could not be built or verified."""


# Subtitle codecs Matroska can store without re-encoding; anything else is held before muxing.
MATROSKA_COPY_SUBTITLES = {"ass", "ssa", "subrip", "webvtt", "dvd_subtitle", "hdmv_pgs_subtitle"}


# Decoding every picture depends on the length and the processor, not on the size of the file. A weak computer may need
# this many times the length of the video. The length is what the file says, so it counts up to a day.
DECODING, DAY = 10, 86400.0


def _probe(path):
    done = observe.run([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration:stream=index,codec_type,codec_name:stream_tags=language,title:stream_disposition=default",
        "-of", "json", str(path),
    ], path)
    if done.returncode:
        raise EmbedError(f"ffprobe could not read the video (exit {done.returncode})")
    try:
        found = json.loads(done.stdout)
    except ValueError as error:
        raise EmbedError("ffprobe returned unreadable output") from error
    return found.get("streams", []), observe._number(found.get("format", {}).get("duration"))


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


def _workspace(workspace):
    root = workspace or os.environ.get("CAPTIONARR_EMBED_WORKSPACE") or tempfile.gettempdir()
    if not os.path.isdir(root):
        raise EmbedError("the embed workspace is not a directory")
    return root


def needed_space(source_size, subtitle_size):
    """A conservative estimate for the output copy plus muxing overhead."""
    return source_size + subtitle_size + (1 << 20)


def build(source, ass_data, *, language="eng", title="Captionarr", workspace=None):
    """Return (output path, probe streams) for a separate video with the subtitle embedded.

    The caller owns the returned temporary directory; use :func:`embed` for the
    full build-verify-publish path which cleans it up. A step that takes too long
    raises ``observe.Unusable`` and leaves nothing behind. ``workspace`` (or
    ``CAPTIONARR_EMBED_WORKSPACE``) chooses the temporary folder; the system
    temporary folder is the fallback.
    """
    if not isinstance(ass_data, (bytes, bytearray)) or not bytes(ass_data):
        raise EmbedError("the subtitle must be non-empty bytes")
    ass_data = bytes(ass_data)
    dialogue = _dialogue(ass_data)
    source = pathlib.Path(source)
    if not source.is_absolute() or source.is_symlink() or not source.is_file():
        raise EmbedError("the source video must be an absolute regular file")
    root = _workspace(workspace)
    if shutil.disk_usage(root).free < needed_space(source.stat().st_size, len(ass_data)):
        raise EmbedError("not enough free space in the embed workspace")
    source_streams, _ = _probe(source)
    video, audio = _check_source(source_streams)
    existing_subtitles = [s for s in source_streams if s.get("codec_type") == "subtitle"]
    new_index = len(existing_subtitles)
    for track in existing_subtitles:
        codec = track.get("codec_name")
        if codec not in MATROSKA_COPY_SUBTITLES:
            raise EmbedError(
                "the source has a subtitle track that cannot be copied into Matroska "
                f"({codec}); convert or remove it first"
            )

    folder = pathlib.Path(tempfile.mkdtemp(prefix="captionarr-embed-", dir=root))
    try:
        subtitle_file = folder / "subtitle.ass"
        subtitle_file.write_bytes(ass_data)
        output = folder / "embedded.mkv"
        done = observe.run([
            "ffmpeg", "-v", "error", "-nostdin", "-y",
            "-i", str(source), "-i", str(subtitle_file),
            "-map", "0", "-map", "-0:d", "-map", "1:0", "-c", "copy", "-fflags", "+bitexact",
            "-metadata:s:s:%d" % new_index, f"language={language}",
            "-metadata:s:s:%d" % new_index, f"title={title}",
            "-f", "matroska", str(output),
        ], source)
        if done.returncode or not output.is_file() or output.stat().st_size == 0:
            raise EmbedError(f"ffmpeg could not embed the subtitle (exit {done.returncode})")

        streams, length = _probe(output)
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
        extracted = observe.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(output),
                                 "-map", f"0:s:{new_index}", "-f", "ass", "-"], output)
        if extracted.returncode:
            raise EmbedError("the added subtitle track could not be read back")
        if _dialogue(extracted.stdout) != dialogue:
            raise EmbedError("the embedded subtitle events do not match the validated subtitle")
        playback = observe.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(output),
                                "-map", f"0:v:{0}", "-f", "null", "-"], output, DECODING * min(DAY, length))
        if playback.returncode:
            raise EmbedError("the embedded video did not decode")
        return output, streams
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def _require_observed(store, path, track, recording):
    """The file at this path must be the source the subtitle was validated for, with this job's performance.

    The same sound in another source is not enough, since it can start at another time there."""
    place = os.fsencode(os.path.abspath(path))
    row = store.db.execute(
        "SELECT source FROM sighting WHERE path = ? AND until IS NULL ORDER BY id DESC LIMIT 1",
        (place,),
    ).fetchone()
    if row is None or row["source"] != track.source:
        raise publish.Refused("the video at this path is not the one the subtitle was validated for")
    if store._track(track.source, track.position)["recording"] != recording:
        raise publish.Refused("the validated track is not this job's recording")
    try:
        seen = observe.observe(path)
    except Exception as error:  # unreadable or unprobeable file
        raise publish.Refused("the source video cannot be observed") from error
    if not store.is_source(row["source"], seen):
        raise publish.Refused("the source video is not the observed video at this path")
    return row["source"], path, seen.state


def embed(store, *, job, worker, attempt, source, track, destination, ass_data, now=None,
          language="eng", title="Captionarr", restore_from=None, workspace=None):
    """Build a separate embedded video and publish it through ``publish.publish``.

    ``track`` is the ``planner.Track`` that ``validation.check`` accepted this subtitle for."""
    if not isinstance(source, (str, os.PathLike)) or not isinstance(destination, (str, os.PathLike)):
        raise StoreError("source and destination must be paths")
    source_text = os.path.normpath(os.path.abspath(os.fspath(source)))
    destination_text = os.path.normpath(os.path.abspath(os.fspath(destination)))
    if not destination_text.lower().endswith(publish.EMBED_SUFFIXES):
        raise publish.Refused("the embedded video destination must be an .mkv file")
    if source_text == destination_text:
        raise publish.Refused("the destination is the source video")
    if os.path.exists(destination_text) and os.path.exists(source_text):
        try:
            if os.path.samefile(source_text, destination_text):
                raise publish.Refused("the destination is the source video")
        except OSError:
            pass
    recording = jobs.get(store, job)["recording"]
    found = _require_observed(store, source_text, track, recording)
    if not isinstance(ass_data, (bytes, bytearray)) or not bytes(ass_data):
        raise StoreError("the subtitle must be non-empty bytes")
    folder = os.path.dirname(destination_text)
    if not os.path.isdir(folder):
        raise StoreError("the destination folder is not available")
    need = needed_space(os.path.getsize(source_text), len(ass_data))
    if shutil.disk_usage(folder).free < need:
        raise EmbedError("not enough free space at the destination")
    output, _streams = build(source_text, ass_data, language=language, title=title,
                             workspace=workspace)
    output_folder = output.parent
    try:
        if _require_observed(store, source_text, track, recording) != found:
            raise publish.Refused("the source video changed during the build")
        return publish.publish(store, job=job, worker=worker, attempt=attempt,
                               destination=destination_text, source=str(output), now=now,
                               restore_from=restore_from, source_seen=found)
    finally:
        shutil.rmtree(output_folder, ignore_errors=True)
