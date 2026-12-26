"""C40: what the web interface may know. Everything here is made up."""

import dataclasses
import json
import pathlib
import re
import sqlite3
import tempfile
import unittest

from captionarr import demo, jobs, views
from captionarr.store import Store, StoreError

LONG = 10**9


class Views(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = pathlib.Path(folder.name).resolve()
        demo.fill(self.folder)
        self.store = Store(self.folder)
        self.addCleanup(self.store.close)

    def ask(self, question, *values):
        return views.ask(self.folder, question, *values)

    def items(self):
        return {i.id: i for i in self.ask(views.library).items}

    def again(self, item, action="subtitle"):
        """The same work is asked for once more."""
        last = next(j for j in self.ask(views.jobs).jobs if (j.item, j.action) == (item, action))
        wanted = jobs.get(self.store, last.id)["desired_revision"]
        return jobs.enqueue(self.store, item=item, recording=last.recording, action=action, desired_revision=wanted)

    def test_every_state_of_an_episode_can_be_told_apart(self):
        found = [(i.state, i.subtitle, i.open) for i in self.items().values()]
        self.assertEqual(found, [
            ("idle", True, 0), ("idle", True, 2), ("attention", False, 0), ("working", False, 0),
            ("waiting", False, 0), ("waiting", False, 0), ("idle", False, 0),
        ])  # fmt: skip
        self.assertEqual(self.items()[7].work, None)

    def test_a_place_shows_its_sentence_its_time_and_what_it_could_be(self):
        doubt, long = self.ask(views.review).places
        self.assertEqual((doubt.kind, doubt.item, doubt.before, doubt.heard, doubt.candidates),
                         ("doubt", 2, "Tell", "Orange", ("Orrin",)))  # fmt: skip
        self.assertEqual((doubt.start, doubt.end), (60.5, 60.9))
        self.assertEqual((long.kind, long.first, long.heard, long.end - long.start), ("long_word", 10, "morning.", 9))

    def test_the_times_of_a_place_count_from_the_start_of_the_picture(self):
        self.store.db.execute("DROP TRIGGER run_no_update")
        self.store.db.execute("UPDATE run SET offset = 1.5")
        self.assertEqual(self.ask(views.review).places[0].start, 62)

    def test_an_answered_doubt_is_no_longer_open(self):
        self.store.db.execute("DROP TRIGGER decision_no_update")
        for result, left in (("replaced", 1), ("kept", 1), ("refused", 2), ("unavailable", 2)):
            self.store.db.execute("UPDATE decision SET result = ?", (result,))
            self.assertEqual(len(self.ask(views.review).places), left, result)

    def test_a_word_that_is_doubted_and_too_long_is_one_place(self):
        self.store.db.execute("DROP TRIGGER decision_no_update")
        self.store.db.execute("UPDATE decision SET first = 9, last = 10")
        self.assertEqual([p.kind for p in self.ask(views.review).places], ["doubt"])

    def test_two_outputs_of_one_text_have_the_same_places(self):
        last = next(j for j in self.ask(views.jobs).jobs if (j.item, j.action) == (2, "subtitle"))
        wanted = jobs.get(self.store, last.id)["desired_revision"]
        jobs.enqueue(self.store, item=2, recording=last.recording, action="video", desired_revision=wanted)
        self.assertEqual((len(self.ask(views.review).places), self.items()[2].open), (2, 2))

    def test_failed_work_is_held_until_it_is_asked_for_again(self):
        (held,) = self.ask(views.review).held
        self.assertEqual((held.item, held.reason), (3, "unverified_delivery"))
        self.again(3)
        self.assertEqual(self.ask(views.review).held, ())
        self.assertEqual(self.items()[3].state, "waiting")

    def test_only_a_plain_word_goes_out_as_a_reason(self):
        for reason, shown in (("not_playable", "not_playable"), ("Error in /private/a.mkv", "other"), ("a\n", "other"),
                              ({"path": "/private"}, "other"), (None, None)):  # fmt: skip
            self.again(3)
            got = jobs.claim(self.store, worker="w", lease=LONG)
            while got["item"] != 3:
                got = jobs.claim(self.store, worker="w", lease=LONG)
            jobs.fail(self.store, job_id=got["id"], worker="w", attempt=got["attempt"], reason=reason)
            self.assertEqual(self.ask(views.review).held[0].reason, shown)
        self.store.db.execute("UPDATE job SET evidence = '{' WHERE state = 'failed'")
        self.assertEqual({j.reason for j in self.ask(views.review).held}, {"other"})

    def test_no_path_worker_or_stream_of_words_goes_out(self):
        said = json.dumps([dataclasses.asdict(self.ask(q)) for q in (views.jobs, views.library, views.review)])
        said += json.dumps([dataclasses.asdict(c) for c in self.ask(views.changes, 0)])
        for private in (str(self.folder), ".ass", ".mkv", demo.WORKER, "export-v1", "Nobody"):
            self.assertNotIn(private, said)
        self.assertIn("Nobody", demo.SAID)
        self.assertNotIn("Orange", repr(self.ask(views.review)))
        self.assertNotIn("Lanterns", repr(self.ask(views.library)))

    def test_every_change_comes_once_and_in_order_from_any_number(self):
        everything = self.ask(views.changes, 0)
        self.assertEqual([c.id for c in everything], sorted({c.id for c in everything}))
        self.assertNotIn("publication_requested", {c.kind for c in everything})
        for change in everything:
            self.assertEqual(self.ask(views.changes, change.id), tuple(c for c in everything if c.id > change.id))
        self.assertEqual(self.ask(views.changes, 0, 3), everything[:3])

    def test_a_change_of_every_state_is_told(self):
        """A new kind of event in jobs.py has to be placed here too."""
        last = self.ask(views.newest)
        job = self.again(1)["id"]
        jobs.pause(self.store, job_id=job)
        jobs.resume(self.store, job_id=job)
        while (got := jobs.claim(self.store, worker="w", lease=1, now=1))["id"] != job:
            pass
        jobs.recover(self.store, now=100)
        jobs.cancel(self.store, job_id=job)
        kinds = [c.kind for c in self.ask(views.changes, last) if c.job.id == job]
        self.assertEqual(kinds, ["enqueued", "paused", "resumed", "claimed", "lease_expired", "cancelled"])
        self.assertEqual(got["state"], "claimed")
        source = pathlib.Path(jobs.__file__).read_text(encoding="utf-8")
        known = set(re.findall(r'_event\([^"]*"(\w+)"', source))
        self.assertEqual(known - set(views.CHANGES), {"renewed", "late_evidence", "publication_requested"})

    def test_a_number_from_the_future_or_from_long_ago_means_read_again(self):
        last = self.ask(views.newest)
        self.assertEqual(self.ask(views.changes, last), ())
        self.assertIsNone(self.ask(views.changes, last + 1))
        self.assertIsNone(self.ask(views.changes, -1))
        self.store.db.execute("INSERT INTO job_event (id, job, at, kind) VALUES (?, 1, 0, 'renewed')", (views.FAR + 5,))
        self.assertIsNone(self.ask(views.changes, 4))
        self.assertIsNotNone(self.ask(views.changes, 5))

    def test_a_long_list_comes_in_parts_without_a_gap(self):
        whole, parts, before = self.ask(views.jobs).jobs, [], None
        while True:
            part = self.ask(views.jobs, before, 2)
            parts += part.jobs
            if not part.more:
                break
            before = part.jobs[-1].id
        self.assertEqual(tuple(parts), whole)
        first = self.ask(views.library, 0, 7)
        self.assertEqual((len(first.items), first.more), (7, False))
        part = self.ask(views.library, 2, 3)
        self.assertEqual(([i.id for i in part.items], part.more), ([3, 4, 5], True))
        self.assertTrue(self.ask(views.review, 1).more)

    def test_a_view_cannot_write_and_never_makes_a_store(self):
        with self.assertRaises(sqlite3.OperationalError):
            self.ask(lambda db: db.execute("DELETE FROM job_event"))
        with tempfile.TemporaryDirectory() as empty:
            with self.assertRaises(sqlite3.OperationalError):
                views.ask(empty, views.jobs)
            self.assertEqual(list(pathlib.Path(empty).iterdir()), [])

    def test_an_empty_library_has_an_answer(self):
        with tempfile.TemporaryDirectory() as empty:
            Store(empty).close()
            self.assertEqual(views.ask(empty, views.library), views.Library(0, False, ()))
            self.assertEqual(views.ask(empty, views.review), views.Review(0, False, (), ()))
            self.assertEqual(views.ask(empty, views.changes, 0), ())

    def test_made_up_data_never_goes_into_a_folder_that_holds_something(self):
        with self.assertRaises(StoreError):
            demo.fill(self.folder)


if __name__ == "__main__":
    unittest.main()
