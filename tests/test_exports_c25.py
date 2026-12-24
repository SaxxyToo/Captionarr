"""C25: optional SRT and a separate video with the subtitle embedded."""

import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from captionarr import embed, formats, jobs, planner, publish, recognition, render, validation
from captionarr.planner import Track
from captionarr.recognition import Chunk, Word
from tests.test_recognition import ASKED, Fresh, video
from tests.test_validation import planned

WORDS = [Word("Hello", 0.1, 0.4, 0.9, 0), Word("world.", 0.5, 0.9, 0.9, 0)]
ASS_HEADER = (b"[Script Info]\nScriptType: v4.00+\n\n[V4+ Styles]\n"
              b"Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
              b"BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
              b"BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
              b"Style: Default,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,"
              b"100,100,0,0,1,1,0,2,10,10,10,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, "
              b"MarginL, MarginR, MarginV, Effect, Text\n")


def tiny_video(path):
    done = subprocess.run([
        "ffmpeg", "-v", "error", "-nostdin", "-y",
        "-f", "lavfi", "-i", "color=c=black:s=64x48:r=10:d=2",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=8000:duration=2",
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
        self.seen = self.store.record(self.real, video())
        self.track = Track(self.seen.source, 1)
        self.transcript = self.heard(source=self.seen.source, words=WORDS,
                                     chunks=[Chunk(0.0, 2.0)])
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


if __name__ == "__main__":
    unittest.main()
