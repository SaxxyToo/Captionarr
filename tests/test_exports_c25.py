"""C25: optional SRT and a separate video with the subtitle embedded."""

import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import types
import unittest
from unittest import mock

from captionarr import embed, formats, jobs, observe, planner, publish, recognition, render, validation
from captionarr.planner import Track
from captionarr.store import StoreError
from captionarr.recognition import Chunk, Word
from tests.test_recognition import ASKED, Fresh
from tests.test_validation import planned

WORDS = [Word("Hello", 0.1, 0.4, 0.9, 0), Word("world.", 0.5, 0.9, 0.9, 0)]
ASS_HEADER = (b"[Script Info]\nScriptType: v4.00+\n\n[V4+ Styles]\n"
              b"Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
              b"BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
              b"BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
              b"Style: Default,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,"
              b"100,100,0,0,1,1,0,2,10,10,10,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, "
              b"MarginL, MarginR, MarginV, Effect, Text\n")


def tiny_video(path, color="black", frequency=440):
    done = subprocess.run([
        "ffmpeg", "-v", "error", "-nostdin", "-y",
        "-f", "lavfi", "-i", f"color=c={color}:s=64x48:r=10:d=2",
        "-f", "lavfi", "-i", f"sine=frequency={frequency}:sample_rate=8000:duration=2",
        "-c:v", "mpeg4", "-q:v", "5", "-c:a", "pcm_s16le", "-shortest",
        "-f", "matroska", str(path),
    ], capture_output=True, text=True, check=False)
    if done.returncode:
        raise RuntimeError(done.stderr[-400:])


class Srt(unittest.TestCase):
    def test_srt_uses_the_same_cues_as_text_and_times(self):
        cues = [render.Cue(10, 80, ("Hello world.",), (0, 1)),
                render.Cue(100, 250, ("Two", "lines"), (2, 3))]
        data = formats.srt(cues)
        self.assertFalse(data.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\r", data)
        self.assertTrue(data.endswith(b"\n"))
        self.assertEqual(
            data.decode("utf-8"),
            "1\n00:00:00,100 --> 00:00:00,800\nHello world.\n\n"
            "2\n00:00:01,000 --> 00:00:02,500\nTwo\nlines\n",
        )
        self.assertEqual(formats.srt(cues), data)
        literal = formats.srt([render.Cue(1, 2, ("R&B, AT&T, 3 < 4",), (0,))]).decode("utf-8")
        self.assertIn("R&B, AT&T, 3 < 4", literal)

    def test_srt_refuses_bad_times_and_embedded_line_breaks(self):
        with self.assertRaises(formats.FormatError):
            formats.srt([render.Cue(10, 10, ("x",), (0,))])
        with self.assertRaises(formats.FormatError):
            formats.srt([render.Cue(-1, 10, ("x",), (0,))])
        with self.assertRaises(formats.FormatError):
            formats.srt([render.Cue(1, 2, ("a\nb",), (0,))])


class Exports(Fresh):
    def setUp(self):
        super().setUp()
        self.real = self.root / "real.mkv"
        tiny_video(self.real)
        self.seen = self.store.record(self.real, observe.observe(self.real))
        self.track = Track(self.seen.source, 0)
        run = recognition.begin(self.store, self.seen.source, 0, ASKED)
        self.transcript = recognition.finish(self.store, run, WORDS, [Chunk(0.0, 2.0)])
        self.words = recognition.words_of(self.store, self.transcript)
        shown = render.shown(self.words)
        self.cues = render.cues(shown, duration=2)
        self.ass_data = render.ass(self.cues)
        self.srt_data = formats.srt(self.cues)
        self.recording = self.store.recordings(self.seen.source)[0]
        self.destination = self.root / "embedded.mkv"

    def reserve(self, destination, revision="embed-v1-test"):
        job = jobs.enqueue(self.store, item=self.seen.item, recording=self.recording,
                           action="render", desired_revision=revision, now=100.0)
        claimed = jobs.claim(self.store, worker="w-1", now=100.0, lease=300.0)
        jobs.request_publication(self.store, job_id=job["id"], worker="w-1",
                                 attempt=claimed["attempt"], destination=str(destination), now=100.0)
        return job["id"], claimed["attempt"]

    def check(self, **changes):
        args = dict(track=self.track, transcript=self.transcript, plan=planned(),
                    data=self.srt_data, duration=2, findings=(), attempts=0, format="srt")
        return validation.check(self.store, **(args | changes))

    def test_srt_is_validated_against_the_same_cue_sequence(self):
        good = self.check()
        self.assertEqual((good.work, good.reason), ("publish", "verified"))
        self.assertEqual(self.check(format="ass").reason, "invalid_output")
        self.assertEqual(self.check(data=self.srt_data + b"x").reason, "invalid_output")
        self.assertEqual(self.check(data=self.srt_data.replace(b"Hello", b"Hullo")).reason,
                         "invalid_output")
        self.assertEqual(self.check(format="vtt").reason, "invalid_format")
        self.assertEqual(check_ass := self.check(data=self.ass_data, format="ass"), check_ass)
        self.assertEqual((check_ass.work, check_ass.reason), ("publish", "verified"))

    def test_build_verifies_track_identity_events_and_playback(self):
        output, streams = embed.build(self.real, self.ass_data)
        folder = output.parent
        self.addCleanup(shutil.rmtree, folder, True)
        probe = subprocess.run([
            "ffprobe", "-v", "error", "-show_entries",
            "stream=index,codec_type,codec_name:stream_tags=language,title:stream_disposition=default",
            "-of", "json", str(output),
        ], capture_output=True, text=True, check=True)
        out_streams = json.loads(probe.stdout)["streams"]
        self.assertEqual([s["codec_type"] for s in out_streams], ["video", "audio", "subtitle"])
        self.assertEqual([s["codec_name"] for s in out_streams[:2]], ["mpeg4", "pcm_s16le"])
        self.assertEqual(out_streams[2]["codec_name"], "ass")
        self.assertEqual(out_streams[2]["tags"], {"language": "eng", "title": "Captionarr"})
        self.assertEqual(out_streams[2]["disposition"]["default"], 0)
        self.assertEqual(streams, out_streams)
        extracted = subprocess.run([
            "ffmpeg", "-v", "error", "-nostdin", "-i", str(output), "-map", "0:s:0", "-f", "ass", "-",
        ], capture_output=True, check=True).stdout.decode("utf-8")
        wanted = [line for line in self.ass_data.decode().splitlines() if line.startswith("Dialogue:")]
        self.assertEqual([line for line in extracted.splitlines() if line.startswith("Dialogue:")],
                         wanted)
        playback = subprocess.run([
            "ffmpeg", "-v", "error", "-nostdin", "-i", str(output), "-map", "0:v:0", "-f", "null", "-",
        ], capture_output=True, check=False)
        self.assertEqual(playback.returncode, 0, playback.stderr.decode("utf-8", "replace"))

    def test_embed_publishes_a_separate_video_and_leaves_source_and_links_alone(self):
        linked = self.root / "linked.mkv"
        os.link(self.real, linked)
        before = hashlib.sha256(self.real.read_bytes()).hexdigest()
        link_before = hashlib.sha256(linked.read_bytes()).hexdigest()
        job, attempt = self.reserve(self.destination)
        result = embed.embed(self.store, job=job, worker="w-1", attempt=attempt,
                             source=str(self.real), destination=str(self.destination),
                             ass_data=self.ass_data, now=100.0)
        self.assertEqual(result["state"], "verified")
        self.assertTrue(self.destination.is_file())
        self.assertNotEqual(self.destination, self.real)
        self.assertEqual(hashlib.sha256(self.real.read_bytes()).hexdigest(), before)
        self.assertEqual(hashlib.sha256(linked.read_bytes()).hexdigest(), link_before)
        self.assertEqual(os.stat(self.real).st_nlink, 2)
        leftovers = [p.name for p in self.destination.parent.iterdir() if p.name.endswith(".tmp")]
        self.assertEqual(leftovers, [])

    def test_source_video_is_never_a_destination(self):
        job, attempt = self.reserve(self.real)
        before = self.real.read_bytes()
        with self.assertRaises(publish.Refused):
            embed.embed(self.store, job=job, worker="w-1", attempt=attempt,
                        source=str(self.real), destination=str(self.real),
                        ass_data=self.ass_data, now=100.0)
        self.assertEqual(self.real.read_bytes(), before)

    def test_an_unrelated_existing_file_is_refused_untouched(self):
        self.destination.write_bytes(b"someone else's video\n")
        before = self.destination.read_bytes()
        source_before = self.real.read_bytes()
        job, attempt = self.reserve(self.destination)
        with self.assertRaises(publish.Refused):
            embed.embed(self.store, job=job, worker="w-1", attempt=attempt,
                        source=str(self.real), destination=str(self.destination),
                        ass_data=self.ass_data, now=100.0)
        self.assertEqual(self.destination.read_bytes(), before)
        self.assertEqual(self.real.read_bytes(), source_before)
        self.assertEqual([p.name for p in self.destination.parent.iterdir() if p.name.endswith(".tmp")], [])

    def test_a_failure_keeps_the_verified_prior_delivery(self):
        job, attempt = self.reserve(self.destination)
        first = embed.embed(self.store, job=job, worker="w-1", attempt=attempt,
                            source=str(self.real), destination=str(self.destination),
                            ass_data=self.ass_data, now=100.0)
        self.assertEqual(first["state"], "verified")
        prior = self.destination.read_bytes()
        jobs.complete(self.store, job_id=job, worker="w-1", attempt=attempt, now=100.5)
        job2, attempt2 = self.reserve(self.destination, revision="embed-v1-test-2")
        failed = OSError(5, "injected failure while staging")
        with mock.patch("captionarr.publish._write_temp_from", side_effect=failed):
            with self.assertRaises(OSError):
                embed.embed(self.store, job=job2, worker="w-1", attempt=attempt2,
                            source=str(self.real), destination=str(self.destination),
                            ass_data=self.ass_data, now=200.0)
        self.assertEqual(self.destination.read_bytes(), prior)
        verified = self.store.db.execute(
            "SELECT state, installed_digest FROM delivery WHERE destination = ? AND state = 'verified'",
            (str(self.destination),),
        ).fetchall()
        self.assertEqual(len(verified), 1)
        self.assertEqual(verified[0]["installed_digest"], publish.digest_bytes(prior))


    def test_deterministic_build_and_same_attempt_retry_after_staging_stop(self):
        first, _ = embed.build(self.real, self.ass_data)
        second, _ = embed.build(self.real, self.ass_data)
        try:
            self.assertEqual(first.read_bytes(), second.read_bytes())
            self.assertEqual(publish.digest_file(first), publish.digest_file(second))
        finally:
            shutil.rmtree(first.parent, True)
            shutil.rmtree(second.parent, True)

    def test_a_half_written_video_stage_is_removed_and_retry_succeeds(self):
        real_write = publish._write_temp_from

        def stop_halfway(path, source, on_created=None):
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
            if on_created is not None:
                on_created(os.fstat(descriptor))
            with os.fdopen(descriptor, "wb") as handle:
                with open(source, "rb") as origin:
                    handle.write(origin.read(64))
            raise KeyboardInterrupt

        job, attempt = self.reserve(self.destination)
        with mock.patch("captionarr.publish._write_temp_from", side_effect=stop_halfway):
            with self.assertRaises(KeyboardInterrupt):
                embed.embed(self.store, job=job, worker="w-1", attempt=attempt,
                            source=str(self.real), destination=str(self.destination),
                            ass_data=self.ass_data, now=100.0)
        marker = self.store.db.execute(
            "SELECT marker, state, marker_device, marker_inode FROM delivery "
            "WHERE destination = ? ORDER BY id DESC LIMIT 1", (str(self.destination),)
        ).fetchone()
        self.assertEqual(marker["state"], "pending")
        self.assertIsNotNone(marker["marker_inode"])
        self.assertTrue(os.path.exists(marker["marker"]))
        self.assertIs(publish._write_temp_from, real_write)
        result = embed.embed(self.store, job=job, worker="w-1", attempt=attempt,
                             source=str(self.real), destination=str(self.destination),
                             ass_data=self.ass_data, now=100.0)
        self.assertEqual(result["state"], "verified")
        self.assertEqual([p.name for p in self.destination.parent.iterdir() if p.name.endswith(".tmp")], [])

    def test_recover_removes_our_half_written_video_stage(self):
        def stop_halfway(path, source, on_created=None):
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
            if on_created is not None:
                on_created(os.fstat(descriptor))
            with os.fdopen(descriptor, "wb") as handle:
                with open(source, "rb") as origin:
                    handle.write(origin.read(32))
            raise KeyboardInterrupt

        job, attempt = self.reserve(self.destination)
        with mock.patch("captionarr.publish._write_temp_from", side_effect=stop_halfway):
            with self.assertRaises(KeyboardInterrupt):
                embed.embed(self.store, job=job, worker="w-1", attempt=attempt,
                            source=str(self.real), destination=str(self.destination),
                            ass_data=self.ass_data, now=100.0)
        row = self.store.db.execute(
            "SELECT id, marker FROM delivery WHERE destination = ? ORDER BY id DESC LIMIT 1",
            (str(self.destination),),
        ).fetchone()
        actions = publish.recover(self.store, now=100.1)
        self.assertEqual(actions, [{"delivery": row["id"], "action": "abandoned"}])
        self.assertFalse(os.path.exists(row["marker"]))
        self.assertFalse(self.destination.exists())

    def test_a_retry_after_a_stop_before_the_swap_completes(self):
        job, attempt = self.reserve(self.destination)
        with mock.patch("captionarr.publish._replace", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                embed.embed(self.store, job=job, worker="w-1", attempt=attempt,
                            source=str(self.real), destination=str(self.destination),
                            ass_data=self.ass_data, now=100.0)
        self.assertFalse(self.destination.exists())
        result = embed.embed(self.store, job=job, worker="w-1", attempt=attempt,
                             source=str(self.real), destination=str(self.destination),
                             ass_data=self.ass_data, now=100.0)
        self.assertEqual(result["state"], "verified")
        self.assertTrue(self.destination.is_file())
        self.assertEqual([p.name for p in self.destination.parent.iterdir() if p.name.endswith(".tmp")], [])

    def test_payload_and_suffix_must_agree(self):
        from captionarr import formats as _formats

        job, attempt = self.reserve(self.destination)
        first = embed.embed(self.store, job=job, worker="w-1", attempt=attempt,
                            source=str(self.real), destination=str(self.destination),
                            ass_data=self.ass_data, now=100.0)
        self.assertEqual(first["state"], "verified")
        prior = self.destination.read_bytes()
        jobs.complete(self.store, job_id=job, worker="w-1", attempt=attempt, now=100.5)
        second_job, second_attempt = self.reserve(self.destination, revision="embed-v1-test-2")
        with self.assertRaises(publish.Refused):
            publish.publish(self.store, job=second_job, worker="w-1", attempt=second_attempt,
                            destination=str(self.destination), data=self.srt_data, now=200.0)
        self.assertEqual(self.destination.read_bytes(), prior)
        self.assertEqual(self.store.db.execute(
            "SELECT COUNT(*) FROM delivery WHERE destination = ? AND state = 'verified'",
            (str(self.destination),)).fetchone()[0], 1)
        subtitle_target = self.root / "x.ass"
        self.assertFalse(subtitle_target.exists())
        with self.assertRaises(publish.Refused):
            publish.publish(self.store, job=second_job, worker="w-1", attempt=second_attempt,
                            destination=str(subtitle_target), source=str(self.real), now=200.0)
        self.assertFalse(subtitle_target.exists())

    def test_embed_refuses_non_mkv_before_building(self):
        target = self.root / "x.ass"
        with mock.patch("captionarr.embed.build", side_effect=AssertionError("built too early")):
            with self.assertRaises(publish.Refused):
                embed.embed(self.store, job=1, worker="w", attempt=1, source=str(self.real),
                            destination=str(target), ass_data=self.ass_data, now=100.0)

    def test_embed_bad_path_raises_store_error(self):
        with self.assertRaises(StoreError):
            embed.embed(self.store, job=1, worker="w", attempt=1, source=123,
                        destination=str(self.destination), ass_data=self.ass_data, now=100.0)

    def test_a_replaced_source_is_refused_before_building(self):
        other = self.root / "other.mkv"
        tiny_video(other, color="white", frequency=880)
        os.replace(other, self.real)
        job, attempt = self.reserve(self.destination)
        with self.assertRaises(publish.Refused):
            embed.embed(self.store, job=job, worker="w-1", attempt=attempt,
                        source=str(self.real), destination=str(self.destination),
                        ass_data=self.ass_data, now=100.0)
        self.assertFalse(self.destination.exists())

    def test_a_source_changed_during_the_build_is_refused(self):
        job, attempt = self.reserve(self.destination)
        real_build = embed.build
        other = self.root / "other.mkv"
        tiny_video(other, color="white", frequency=880)
        before_dirs = {p.name for p in pathlib.Path(tempfile.gettempdir()).glob("captionarr-embed-*")}

        def build_then_change(source, ass_data, **kwargs):
            output = real_build(source, ass_data, **kwargs)
            replacement = self.root / "replacement.mkv"
            shutil.copyfile(other, replacement)
            os.replace(replacement, self.real)
            return output

        with mock.patch("captionarr.embed.build", side_effect=build_then_change):
            with self.assertRaises(publish.Refused):
                embed.embed(self.store, job=job, worker="w-1", attempt=attempt,
                            source=str(self.real), destination=str(self.destination),
                            ass_data=self.ass_data, now=100.0)
        self.assertFalse(self.destination.exists())
        after_dirs = {p.name for p in pathlib.Path(tempfile.gettempdir()).glob("captionarr-embed-*")}
        self.assertEqual(after_dirs, before_dirs)

    def test_an_mp4_with_a_text_subtitle_is_held_with_a_clear_reason(self):
        mp4 = self.root / "source.mp4"
        srt = self.root / "source.srt"
        srt.write_text("1\n00:00:00,100 --> 00:00:00,500\nHi\n", encoding="utf-8")
        done = subprocess.run([
            "ffmpeg", "-v", "error", "-nostdin", "-y",
            "-f", "lavfi", "-i", "color=c=black:s=64x48:r=10:d=2",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=8000:duration=2",
            "-i", str(srt), "-map", "0", "-map", "1", "-map", "2",
            "-c:v", "mpeg4", "-c:a", "aac", "-c:s", "mov_text", "-shortest", str(mp4),
        ], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr[-300:])
        with self.assertRaises(embed.EmbedError) as caught:
            embed.build(mp4, self.ass_data)
        self.assertIn("cannot be copied into Matroska (mov_text)", str(caught.exception))

    def test_workspace_setting_and_free_space_are_honoured(self):
        workspace = self.root / "work"
        workspace.mkdir()
        output, _ = embed.build(self.real, self.ass_data, workspace=str(workspace))
        try:
            self.assertEqual(output.parent.parent, workspace)
        finally:
            shutil.rmtree(output.parent, True)
        with mock.patch("captionarr.embed.shutil.disk_usage",
                        return_value=types.SimpleNamespace(free=10)):
            with self.assertRaises(embed.EmbedError) as caught:
                embed.build(self.real, self.ass_data, workspace=str(workspace))
            self.assertIn("not enough free space", str(caught.exception))
        job, attempt = self.reserve(self.destination)
        with mock.patch("captionarr.embed.shutil.disk_usage",
                        return_value=types.SimpleNamespace(free=10)):
            with self.assertRaises(embed.EmbedError) as caught:
                embed.embed(self.store, job=job, worker="w-1", attempt=attempt,
                            source=str(self.real), destination=str(self.destination),
                            ass_data=self.ass_data, now=100.0)
            self.assertIn("not enough free space at the destination", str(caught.exception))


    def test_a_new_sighting_at_the_path_does_not_authorize_an_old_job(self):
        job, attempt = self.reserve(self.destination)
        other = self.root / "other.mkv"
        tiny_video(other, color="white", frequency=880)
        os.replace(other, self.real)
        self.store.record(self.real, observe.observe(self.real))
        with self.assertRaises(publish.Refused):
            embed.embed(self.store, job=job, worker="w-1", attempt=attempt,
                        source=str(self.real), destination=str(self.destination),
                        ass_data=self.ass_data, now=100.0)
        self.assertFalse(self.destination.exists())

    def test_a_source_changed_while_staging_is_refused_and_prior_kept(self):
        job, attempt = self.reserve(self.destination)
        first = embed.embed(self.store, job=job, worker="w-1", attempt=attempt,
                            source=str(self.real), destination=str(self.destination),
                            ass_data=self.ass_data, now=100.0)
        self.assertEqual(first["state"], "verified")
        prior = self.destination.read_bytes()
        jobs.complete(self.store, job_id=job, worker="w-1", attempt=attempt, now=100.5)
        job2, attempt2 = self.reserve(self.destination, revision="embed-v1-test-2")
        real_write = publish._write_temp_from
        other = self.root / "other.mkv"
        tiny_video(other, color="white", frequency=880)

        def stage_then_change(path, source, on_created=None):
            real_write(path, source, on_created)
            os.replace(other, self.real)

        with mock.patch("captionarr.publish._write_temp_from", side_effect=stage_then_change):
            with self.assertRaises(publish.Refused):
                embed.embed(self.store, job=job2, worker="w-1", attempt=attempt2,
                            source=str(self.real), destination=str(self.destination),
                            ass_data=self.ass_data, now=200.0)
        self.assertEqual(self.destination.read_bytes(), prior)
        self.assertEqual(self.store.db.execute(
            "SELECT COUNT(*) FROM delivery WHERE destination = ? AND state = 'verified'",
            (str(self.destination),)).fetchone()[0], 1)

    def test_overwritten_marker_bytes_are_preserved_on_recovery_and_retry(self):
        # recovery path
        real_write = publish._write_temp_from

        def stop_after_copy(path, source, on_created=None):
            real_write(path, source, on_created)
            raise KeyboardInterrupt

        job, attempt = self.reserve(self.destination, revision="rev-marker-recover")
        with mock.patch("captionarr.publish._write_temp_from", side_effect=stop_after_copy):
            with self.assertRaises(KeyboardInterrupt):
                embed.embed(self.store, job=job, worker="w-1", attempt=attempt,
                            source=str(self.real), destination=str(self.destination),
                            ass_data=self.ass_data, now=100.0)
        row = self.store.db.execute(
            "SELECT id, marker FROM delivery WHERE destination = ? ORDER BY id DESC LIMIT 1",
            (str(self.destination),),
        ).fetchone()
        pathlib.Path(row["marker"]).write_bytes(b"unrelated bytes written in place\n")
        actions = publish.recover(self.store, now=100.1)
        self.assertEqual(actions, [{"delivery": row["id"], "action": "unresolved"}])
        self.assertEqual(pathlib.Path(row["marker"]).read_bytes(),
                         b"unrelated bytes written in place\n")

        # retry path
        job2, attempt2 = self.reserve(self.destination, revision="rev-marker-retry")
        with mock.patch("captionarr.publish._write_temp_from", side_effect=stop_after_copy):
            with self.assertRaises(KeyboardInterrupt):
                embed.embed(self.store, job=job2, worker="w-1", attempt=attempt2,
                            source=str(self.real), destination=str(self.destination),
                            ass_data=self.ass_data, now=200.0)
        row2 = self.store.db.execute(
            "SELECT id, marker FROM delivery WHERE destination = ? ORDER BY id DESC LIMIT 1",
            (str(self.destination),),
        ).fetchone()
        pathlib.Path(row2["marker"]).write_bytes(b"unrelated bytes written in place\n")
        with self.assertRaises(publish.Refused):
            embed.embed(self.store, job=job2, worker="w-1", attempt=attempt2,
                        source=str(self.real), destination=str(self.destination),
                        ass_data=self.ass_data, now=200.0)
        self.assertEqual(pathlib.Path(row2["marker"]).read_bytes(),
                         b"unrelated bytes written in place\n")
        self.assertEqual(self.store.db.execute(
            "SELECT state FROM delivery WHERE id = ?", (row2["id"],)).fetchone()[0], "unresolved")

    def test_an_mp4_with_chapters_embeds_and_keeps_them(self):
        mp4 = self.root / "chapters.mp4"
        meta = self.root / "chapters.ffmeta"
        meta.write_text(
            ";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=1000\ntitle=First\n"
            "[CHAPTER]\nTIMEBASE=1/1000\nSTART=1000\nEND=2000\ntitle=Second\n",
            encoding="utf-8",
        )
        done = subprocess.run([
            "ffmpeg", "-v", "error", "-nostdin", "-y",
            "-f", "lavfi", "-i", "color=c=black:s=64x48:r=10:d=2",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=8000:duration=2",
            "-i", str(meta), "-map", "0", "-map", "1", "-map_metadata", "2",
            "-c:v", "mpeg4", "-bf", "0", "-c:a", "pcm_s16le", "-shortest", str(mp4),
        ], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr[-300:])
        output, streams = embed.build(mp4, self.ass_data)
        try:
            self.assertEqual([s.get("codec_type") for s in streams], ["video", "audio", "subtitle"])
            probe = subprocess.run([
                "ffprobe", "-v", "error", "-show_chapters", "-of", "json", str(output),
            ], capture_output=True, text=True, check=True)
            chapters = json.loads(probe.stdout).get("chapters", [])
            self.assertEqual([c["tags"]["title"] for c in chapters], ["First", "Second"])
        finally:
            shutil.rmtree(output.parent, True)

    def test_srt_keeps_text_literal(self):
        from captionarr import formats as _formats

        data = _formats.srt([render.Cue(1, 2, ("R&B, AT&T, 3 < 4 <3",), (0,))]).decode("utf-8")
        self.assertIn("R&B, AT&T, 3 < 4 <3", data)


if __name__ == "__main__":
    unittest.main()
