"""C12: durable jobs, bounded claims and generation fencing. Synthetic state only."""

import pathlib
import tempfile
import unittest

from captionarr import jobs
from captionarr.observe import Audio, Observation, Stream
from captionarr.store import Store

T0 = 1_000.0
LEASE = 1.0


class Jobs(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(pathlib.Path(folder.name) / "state")
        self.addCleanup(self.store.close)
        self.item, self.recording = self.add_recording("ep-1", "audio-1")

    def add_recording(self, name, fingerprint):
        seen = self.store.record(
            pathlib.Path("/synthetic") / f"{name}.mkv",
            Observation(
                Stream(f"picture-{name}", 0.0, 10.0, (10000,)),
                (Audio(fingerprint, 0.0, 10.0, (10000,), position=0, language="eng", channels=2),),
            ),
        )
        return seen.item, self.store.recordings(seen.source)[0]

    def enqueue(self, revision="rev-1", action="transcribe", item=None, recording=None, now=T0):
        return jobs.enqueue(
            self.store,
            item=self.item if item is None else item,
            recording=self.recording if recording is None else recording,
            action=action,
            desired_revision=revision,
            now=now,
        )

    def claim(self, worker="w-1", now=T0, lease=LEASE):
        job = jobs.claim(self.store, worker=worker, now=now, lease=lease)
        assert job is not None
        return job

    def count(self, table):
        return self.store.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def test_repeated_events_enqueue_one_logical_request(self):
        first = self.enqueue()
        second = self.enqueue(now=T0 + 0.05)
        third = self.enqueue(now=T0 + 0.5)
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(first["id"], third["id"])
        self.assertEqual(self.count("job"), 1)
        self.assertEqual(third["state"], "queued")
        self.assertEqual(third["attempt"], 0)
        # Once a job is done, the same event is a new request in the next generation.
        claimed = self.claim()
        jobs.complete(self.store, job_id=claimed["id"], worker="w-1", attempt=claimed["attempt"],
                      now=T0 + 0.1)
        again = self.enqueue(now=T0 + 0.2)
        self.assertNotEqual(again["id"], first["id"])
        self.assertEqual(again["state"], "queued")
        self.assertGreater(again["fence"], first["fence"])
        self.assertEqual(self.count("job"), 2)

    def test_a_new_desired_revision_supersedes_the_old_one_and_fences_its_worker(self):
        old = self.enqueue("rev-1")
        claimed_old = self.claim()
        new = self.enqueue("rev-2", now=T0 + 0.1)
        self.assertNotEqual(new["id"], old["id"])
        self.assertEqual(jobs.get(self.store, old["id"])["state"], "superseded")
        self.assertEqual(new["fence"], old["fence"] + 1)
        with self.assertRaises(jobs.StaleClaim):
            jobs.complete(self.store, job_id=old["id"], worker="w-1",
                          attempt=claimed_old["attempt"], now=T0 + 0.15)
        with self.assertRaises(jobs.StaleClaim):
            jobs.request_publication(self.store, job_id=old["id"], worker="w-1",
                                     attempt=claimed_old["attempt"], destination="sidecar",
                                     now=T0 + 0.15)
        claimed_new = self.claim(worker="w-2", now=T0 + 0.2)
        self.assertEqual(claimed_new["id"], new["id"])
        self.assertEqual(claimed_new["attempt"], 1)
        generation = jobs.request_publication(
            self.store, job_id=new["id"], worker="w-2", attempt=1, destination="sidecar",
            now=T0 + 0.21,
        )
        self.assertEqual(generation, 1)

    def test_a_cancelled_generation_cannot_be_completed_or_published(self):
        job = self.enqueue()
        claimed = self.claim()
        cancelled = jobs.cancel(self.store, job_id=job["id"], now=T0 + 0.1)
        self.assertEqual(cancelled["state"], "cancelled")
        self.assertIsNone(jobs.claim(self.store, worker="w-2", now=T0 + 0.11, lease=LEASE))
        with self.assertRaises(jobs.StaleClaim):
            jobs.complete(self.store, job_id=job["id"], worker="w-1",
                          attempt=claimed["attempt"], now=T0 + 0.12)
        with self.assertRaises(jobs.StaleClaim):
            jobs.request_publication(self.store, job_id=job["id"], worker="w-1",
                                     attempt=claimed["attempt"], destination="sidecar",
                                     now=T0 + 0.12)
        self.assertEqual(self.count("publication"), 0)
        # The same event after a cancellation is a new logical request in a new generation.
        again = self.enqueue(now=T0 + 0.2)
        self.assertNotEqual(again["id"], job["id"])
        self.assertGreater(again["fence"], job["fence"])
        self.assertEqual(again["state"], "queued")

    def test_restart_after_a_claim_reclaims_the_job_and_fences_the_old_attempt(self):
        job = self.enqueue()
        old = self.claim("w-1", now=T0)
        self.assertEqual(jobs.recover(self.store, now=T0 + 0.5), [])
        self.assertEqual(jobs.recover(self.store, now=T0 + LEASE + 0.01), [job["id"]])
        self.assertEqual(jobs.get(self.store, job["id"])["state"], "queued")
        for call in (
            lambda: jobs.complete(self.store, job_id=job["id"], worker="w-1",
                                  attempt=old["attempt"], now=T0 + LEASE + 0.02),
            lambda: jobs.request_publication(self.store, job_id=job["id"], worker="w-1",
                                             attempt=old["attempt"], destination="sidecar",
                                             now=T0 + LEASE + 0.02),
            lambda: jobs.renew(self.store, job_id=job["id"], worker="w-1",
                               attempt=old["attempt"], now=T0 + LEASE + 0.02, lease=LEASE),
        ):
            with self.subTest(call=call), self.assertRaises(jobs.StaleClaim):
                call()
        active = self.claim("w-2", now=T0 + LEASE + 0.03)
        self.assertEqual(active["attempt"], 2)
        generation = jobs.request_publication(
            self.store, job_id=job["id"], worker="w-2", attempt=2, destination="sidecar",
            now=T0 + LEASE + 0.04,
        )
        self.assertEqual(generation, 1)
        jobs.complete(self.store, job_id=job["id"], worker="w-2", attempt=2,
                      now=T0 + LEASE + 0.05, evidence={"segments": 12})
        finished = jobs.get(self.store, job["id"])
        self.assertEqual(finished["state"], "done")
        self.assertEqual(finished["evidence"], {"segments": 12})

    def test_an_expired_lease_can_be_claimed_again_and_old_attempts_are_fenced(self):
        job = self.enqueue()
        first = self.claim("w-1", now=T0)
        self.assertIsNone(jobs.claim(self.store, worker="w-2", now=T0 + 0.4, lease=LEASE))
        recovered = jobs.recover(self.store, now=T0 + LEASE + 0.01)
        self.assertEqual(recovered, [job["id"]])
        second = self.claim("w-2", now=T0 + LEASE + 0.02)
        self.assertEqual((second["id"], second["attempt"]), (job["id"], 2))
        with self.assertRaises(jobs.StaleClaim):
            jobs.complete(self.store, job_id=job["id"], worker="w-1",
                          attempt=first["attempt"], now=T0 + LEASE + 0.03)
        jobs.renew(self.store, job_id=job["id"], worker="w-2", attempt=2,
                   now=T0 + LEASE + 0.6, lease=LEASE)
        self.assertEqual(jobs.get(self.store, job["id"])["lease_until"], T0 + 2 * LEASE + 0.6)

    def test_pause_releases_a_claim_and_resume_requires_the_active_generation(self):
        job = self.enqueue()
        claimed = self.claim()
        paused = jobs.pause(self.store, job_id=job["id"], now=T0 + 0.1)
        self.assertEqual(paused["state"], "paused")
        self.assertIsNone(jobs.claim(self.store, worker="w-1", now=T0 + 0.11, lease=LEASE))
        with self.assertRaises(jobs.StaleClaim):
            jobs.complete(self.store, job_id=job["id"], worker="w-1",
                          attempt=claimed["attempt"], now=T0 + 0.12)
        jobs.resume(self.store, job_id=job["id"], now=T0 + 0.2)
        again = self.claim(now=T0 + 0.21)
        self.assertEqual(again["attempt"], 2)
        # Pausing, then cancelling, blocks resume: the generation is gone.
        jobs.pause(self.store, job_id=job["id"], now=T0 + 0.22)
        jobs.cancel(self.store, job_id=job["id"], now=T0 + 0.23)
        with self.assertRaises(jobs.Refused):
            jobs.resume(self.store, job_id=job["id"], now=T0 + 0.24)

    def test_publication_generations_rise_per_destination_and_across_recordings(self):
        job = self.enqueue()
        claimed = self.claim()
        first = jobs.request_publication(self.store, job_id=job["id"], worker="w-1",
                                         attempt=claimed["attempt"], destination="sidecar",
                                         now=T0 + 0.1)
        other = jobs.request_publication(self.store, job_id=job["id"], worker="w-1",
                                         attempt=claimed["attempt"], destination="mkv",
                                         now=T0 + 0.11)
        self.assertEqual((first, other), (1, 1))
        jobs.complete(self.store, job_id=job["id"], worker="w-1", attempt=claimed["attempt"],
                      now=T0 + 0.12)
        newer = self.enqueue("rev-2", now=T0 + 0.2)
        claimed_new = self.claim(now=T0 + 0.21)
        self.assertEqual(claimed_new["id"], newer["id"])
        second = jobs.request_publication(self.store, job_id=newer["id"], worker="w-1",
                                          attempt=claimed_new["attempt"], destination="sidecar",
                                          now=T0 + 0.22)
        self.assertEqual(second, 2)
        # Another recording asking for the same destination follows the same authority.
        other_item, other_recording = self.add_recording("ep-2", "audio-2")
        elsewhere = self.enqueue(revision="rev-1", item=other_item, recording=other_recording,
                                 now=T0 + 0.3)
        claimed_other = self.claim(now=T0 + 0.31)
        self.assertEqual(claimed_other["id"], elsewhere["id"])
        third = jobs.request_publication(self.store, job_id=elsewhere["id"], worker="w-1",
                                         attempt=claimed_other["attempt"], destination="sidecar",
                                         now=T0 + 0.32)
        self.assertEqual(third, 3)
        fresh = jobs.request_publication(self.store, job_id=elsewhere["id"], worker="w-1",
                                         attempt=claimed_other["attempt"], destination="other.ass",
                                         now=T0 + 0.33)
        self.assertEqual(fresh, 1)
        rows = jobs.publications(self.store, destination="sidecar")
        self.assertEqual([row["generation"] for row in rows], [1, 2, 3])
        self.assertEqual(len(jobs.publications(self.store)), 5)
        self.assertEqual(
            len(jobs.publications(self.store, item=other_item, recording=other_recording)), 2
        )

    def test_cross_item_recording_and_unknown_ids_are_refused(self):
        other_item, other_recording = self.add_recording("ep-2", "audio-2")
        with self.assertRaises(jobs.Refused):
            self.enqueue(item=self.item, recording=other_recording)
        with self.assertRaises(jobs.Refused):
            self.enqueue(item=self.item, recording=999)
        self.assertEqual(self.count("job"), 0)
        # A recording from item 1 used with item 1 is of course fine.
        self.assertEqual(self.enqueue()["item"], self.item)

    def test_non_finite_leases_and_times_are_refused(self):
        job = self.enqueue()
        for bad in (0, -1, float("nan"), float("inf"), True, "5"):
            with self.subTest(lease=bad), self.assertRaises(ValueError):
                jobs.claim(self.store, worker="w-1", now=T0, lease=bad)
        self.assertEqual(jobs.get(self.store, job["id"])["state"], "queued")
        with self.assertRaises(ValueError):
            jobs.claim(self.store, worker="w-1", now=float("nan"), lease=1.0)
        with self.assertRaises(ValueError):
            self.enqueue(now=float("inf"))

    def test_empty_identifiers_are_refused(self):
        for bad in ("", "   ", None, 5):
            if isinstance(bad, str) and bad.strip() == "" or bad is None or isinstance(bad, int):
                with self.subTest(action=bad), self.assertRaises(ValueError):
                    jobs.enqueue(self.store, item=self.item, recording=self.recording,
                                 action=bad, desired_revision="rev-1", now=T0)
                with self.subTest(revision=bad), self.assertRaises(ValueError):
                    jobs.enqueue(self.store, item=self.item, recording=self.recording,
                                 action="transcribe", desired_revision=bad, now=T0)
        for bad in ("", "   ", None):
            with self.subTest(worker=bad), self.assertRaises(ValueError):
                jobs.claim(self.store, worker=bad, now=T0, lease=1.0)
        job = self.enqueue()
        claimed = self.claim()
        with self.assertRaises(ValueError):
            jobs.request_publication(self.store, job_id=job["id"], worker="w-1",
                                     attempt=claimed["attempt"], destination="", now=T0 + 0.1)
        with self.assertRaises(ValueError):
            jobs.request_publication(self.store, job_id=job["id"], worker="w-1",
                                     attempt=claimed["attempt"], destination="   ", now=T0 + 0.1)
        with self.assertRaises(ValueError):
            jobs.request_publication(self.store, job_id=job["id"], worker="w-1",
                                     attempt=claimed["attempt"], destination="\udce9.ass",
                                     now=T0 + 0.1)
        with self.assertRaises(ValueError):
            self.enqueue(item=True)
        with self.assertRaises(ValueError):
            self.enqueue(item="i-1")

    def test_a_repeated_completed_older_revision_starts_a_new_generation(self):
        first = self.enqueue("rev-1")
        claimed = self.claim()
        jobs.complete(self.store, job_id=first["id"], worker="w-1", attempt=claimed["attempt"],
                      now=T0 + 0.1)
        second = self.enqueue("rev-2", now=T0 + 0.2)
        claimed = self.claim(now=T0 + 0.21)
        self.assertEqual(claimed["id"], second["id"])
        jobs.complete(self.store, job_id=second["id"], worker="w-1", attempt=claimed["attempt"],
                      now=T0 + 0.3)
        # A missing restored file makes the planner send the older request again: it is
        # a fresh job, not the finished one.
        again = self.enqueue("rev-1", now=T0 + 0.4)
        self.assertNotEqual(again["id"], first["id"])
        self.assertEqual(again["state"], "queued")
        self.assertGreater(again["fence"], second["fence"])
        self.assertEqual(self.count("job"), 3)

    def test_one_claim_gets_one_generation_per_destination(self):
        job = self.enqueue()
        claimed = self.claim()
        first = jobs.request_publication(self.store, job_id=job["id"], worker="w-1",
                                         attempt=claimed["attempt"], destination="sidecar",
                                         now=T0 + 0.1)
        again = jobs.request_publication(self.store, job_id=job["id"], worker="w-1",
                                         attempt=claimed["attempt"], destination="sidecar",
                                         now=T0 + 0.2)
        self.assertEqual((first, again), (1, 1))
        self.assertEqual(len(jobs.publications(self.store, destination="sidecar")), 1)

    def test_a_takeover_after_lease_expiry_gets_the_next_generation(self):
        job = self.enqueue()
        first = self.claim("w-1", now=T0, lease=LEASE)
        one = jobs.request_publication(self.store, job_id=job["id"], worker="w-1",
                                       attempt=first["attempt"], destination="sidecar",
                                       now=T0 + 0.1)
        self.assertEqual(one, 1)
        jobs.recover(self.store, now=T0 + LEASE + 0.01)
        second = self.claim("w-2", now=T0 + LEASE + 0.02)
        self.assertEqual(second["attempt"], 2)
        two = jobs.request_publication(self.store, job_id=job["id"], worker="w-2",
                                       attempt=2, destination="sidecar", now=T0 + LEASE + 0.03)
        self.assertEqual(two, 2)
        rows = jobs.publications(self.store, destination="sidecar")
        self.assertEqual([(row["attempt"], row["generation"]) for row in rows], [(1, 1), (2, 2)])

    def test_an_older_job_cannot_repeat_after_a_newer_one_reserved_the_destination(self):
        older = self.enqueue("rev-1", action="decode")
        claimed_older = self.claim()
        newer = self.enqueue("rev-1", action="render", now=T0 + 0.1)
        claimed_newer = self.claim(now=T0 + 0.2)
        one = jobs.request_publication(self.store, job_id=older["id"], worker="w-1",
                                       attempt=claimed_older["attempt"], destination="sidecar",
                                       now=T0 + 0.25)
        two = jobs.request_publication(self.store, job_id=newer["id"], worker="w-1",
                                       attempt=claimed_newer["attempt"], destination="sidecar",
                                       now=T0 + 0.3)
        self.assertEqual((one, two), (1, 2))
        with self.assertRaises(jobs.Refused):
            jobs.request_publication(self.store, job_id=older["id"], worker="w-1",
                                     attempt=claimed_older["attempt"], destination="sidecar",
                                     now=T0 + 0.4)
        self.assertEqual(
            [row["job"] for row in jobs.publications(self.store, destination="sidecar")],
            [older["id"], newer["id"]],
        )

    def test_an_older_job_cannot_publish_after_a_newer_one_holds_the_destination(self):
        older = self.enqueue("rev-1", action="decode")
        claimed_older = self.claim()
        newer = self.enqueue("rev-1", action="render", now=T0 + 0.1)
        claimed_newer = self.claim(now=T0 + 0.2)
        self.assertEqual((claimed_older["id"], claimed_newer["id"]), (older["id"], newer["id"]))
        generation = jobs.request_publication(
            self.store, job_id=newer["id"], worker="w-1", attempt=claimed_newer["attempt"],
            destination="sidecar", now=T0 + 0.3,
        )
        self.assertEqual(generation, 1)
        with self.assertRaises(jobs.Refused):
            jobs.request_publication(self.store, job_id=older["id"], worker="w-1",
                                     attempt=claimed_older["attempt"], destination="sidecar",
                                     now=T0 + 0.4)
        self.assertEqual(
            [row["job"] for row in jobs.publications(self.store, destination="sidecar")],
            [newer["id"]],
        )

    def test_events_record_what_happened(self):
        job = self.enqueue()
        claimed = self.claim()
        jobs.cancel(self.store, job_id=job["id"], now=T0 + 0.1)
        kinds = [event["kind"] for event in jobs.history(self.store, job["id"])]
        self.assertEqual(kinds, ["enqueued", "claimed", "cancelled"])
        self.assertEqual(claimed["state"], "claimed")

    def test_bad_arguments_are_refused(self):
        with self.assertRaises(ValueError):
            self.claim(lease=0)
        with self.assertRaises(jobs.UnknownJob):
            jobs.get(self.store, 999)
        job = self.enqueue()
        jobs.cancel(self.store, job_id=job["id"], now=T0 + 0.01)
        with self.assertRaises(jobs.Refused):
            jobs.complete(self.store, job_id=job["id"], worker="w-1", attempt=1, now=T0 + 0.02)

    def test_late_evidence_is_kept_without_changing_the_result(self):
        old = self.enqueue("rev-1")
        claimed_old = self.claim()
        newer = self.enqueue("rev-2", now=T0 + 0.1)
        with self.assertRaises(jobs.StaleClaim):
            jobs.complete(self.store, job_id=old["id"], worker="w-1",
                          attempt=claimed_old["attempt"], now=T0 + 0.2,
                          evidence={"segments": 3})
        self.assertEqual(jobs.get(self.store, old["id"])["state"], "superseded")
        events = jobs.history(self.store, old["id"])
        self.assertEqual(events[-1]["kind"], "late_evidence")
        self.assertEqual(events[-1]["detail"]["evidence"], {"segments": 3})
        self.assertEqual(events[-1]["fence"], old["fence"])
        self.assertEqual(jobs.get(self.store, newer["id"])["state"], "queued")
        with self.assertRaises(ValueError):
            jobs.complete(self.store, job_id=newer["id"], worker="w-1", attempt=99,
                          now=T0 + 0.3, evidence={"bad": {1, 2}})
        with self.assertRaises(ValueError):
            jobs.complete(self.store, job_id=newer["id"], worker="w-1", attempt=99,
                          now=T0 + 0.3, evidence={"x": float("nan")})

    def test_a_failed_job_frees_the_lane_for_a_new_request(self):
        job = self.enqueue()
        claimed = self.claim()
        failed = jobs.fail(self.store, job_id=job["id"], worker="w-1",
                           attempt=claimed["attempt"], now=T0 + 0.1, reason="boom")
        self.assertEqual(failed["state"], "failed")
        self.assertEqual(failed["evidence"], {"reason": "boom"})
        with self.assertRaises(jobs.StaleClaim):
            jobs.complete(self.store, job_id=job["id"], worker="w-1",
                          attempt=claimed["attempt"], now=T0 + 0.2)
        again = self.enqueue(now=T0 + 0.3)
        self.assertNotEqual(again["id"], job["id"])
        self.assertGreater(again["fence"], job["fence"])
        self.assertEqual(self.claim(now=T0 + 0.4)["id"], again["id"])


if __name__ == "__main__":
    unittest.main()
