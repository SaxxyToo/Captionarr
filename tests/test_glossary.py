"""C30: the class of a source decides on a spelling, then its scope. A personal choice survives. Names are made up."""

import itertools
import pathlib
import random
import sqlite3
import tempfile
import unittest
from dataclasses import replace

from captionarr import backup
from captionarr import store as st
from captionarr.glossary import CLASSES, Choice, Scope, Spelling, choices, choose, reset, resolve
from captionarr.migrations import MIGRATIONS, SPELLINGS
from captionarr.names import select
from captionarr.recognition import Word
from captionarr.repair import Answer, Candidate, Doubt, readings, settle
from tests.test_recognition import Fresh
from tests.test_repair import Made

ALL = Scope(franchise="f")
SHOW = Scope(franchise="f", series="s")
SECOND = Scope(franchise="f", series="s", season=2)
HERE = Scope(franchise="f", series="s", season=2, community_slug="slug")


def said(text, source="approved_community", scope=SHOW, name="gl-1", **more):
    if source == "official_dub_captions":
        more.setdefault("episodes", frozenset({"e1", "e2", "e3"}))
    return Spelling(name, text, source, scope, **more)


def candidates(terms, heard):
    doubts = select(terms, [Word(" " + heard, 0, 1)]).doubts
    return doubts[0].candidates if doubts else ()


class Glossary(unittest.TestCase):
    def one(self, spellings, choices=(), episode=HERE, **more):
        (term,) = resolve(spellings, choices, episode, **more)
        return term

    def test_the_class_decides_in_the_order_of_the_product(self):
        everyone = [said(source, source, ALL) for source in CLASSES[1:]]
        for n in range(len(everyone)):
            term = self.one(reversed(everyone[n:]))
            self.assertEqual((term.text, term.source), (CLASSES[n + 1],) * 2)
            self.assertEqual([s.source for s in term.others], list(CLASSES[n + 2 :]))

    def test_the_class_goes_before_the_scope_and_the_scope_decides_within_a_class(self):
        term = self.one([said("Orin", "wiki_metadata", SECOND), said("Orrin", scope=ALL)])
        self.assertEqual((term.text, term.flags), ("Orrin", ()))
        scopes = [ALL, Scope(franchise="f", season=2), SHOW, SECOND]
        for some in itertools.permutations([said(f"n{n}", scope=s) for n, s in enumerate(scopes)]):
            term = self.one(some)
            self.assertEqual((term.text, [s.text for s in term.others]), ("n3", ["n2", "n1", "n0"]))
            self.assertEqual(term.flags, ())  # a narrower spelling is meant to differ
        self.assertEqual(self.one([said("Orrin", scope=Scope(community_slug="slug"))]).text, "Orrin")

    def test_another_show_or_season_is_not_touched(self):
        for scope in (Scope(franchise="g"), Scope(series="t"), Scope(franchise="f", series="s", season=1)):
            self.assertEqual(resolve([said("Orrin", scope=scope)], [Choice("Oren", scope, name="gl-1")], HERE), ())
        # What is not known about an episode is not guessed.
        self.assertEqual(resolve([said("Orrin", scope=SECOND)], [], SHOW), ())

    def test_a_personal_choice_wins_at_every_scope_and_the_narrower_choice_wins_over_it(self):
        entry = said("Orrin", scope=SECOND)
        wide, narrow = Choice("Oren", ALL, name="gl-1"), Choice("Orren", SECOND, name="gl-1")
        term = self.one([entry], [wide])
        self.assertEqual((term.text, term.source, term.inherited, term.flags), ("Oren", "personal", "Orrin", ()))
        for both in ([wide, narrow], [narrow, wide]):
            self.assertEqual(self.one([entry], both).text, "Orren")
        self.assertEqual(self.one([replace(entry, scope=ALL)], [wide, narrow], SHOW).text, "Oren")

    def test_a_personal_choice_survives_a_new_release_and_can_be_reset(self):
        mine = [Choice("Oren", SHOW, name="gl-1")]
        old, new = [said("Orrin")], [said("Orryn", name="gl-7")]
        self.assertEqual(self.one(old, mine).text, "Oren")
        changed = self.one([said("Orryn")], mine)
        self.assertEqual((changed.text, changed.inherited), ("Oren", "Orryn"))
        moved = self.one(new, mine, successors={"gl-1": "gl-4", "gl-4": "gl-7"})
        self.assertEqual((moved.name, moved.text, moved.inherited, moved.flags), ("gl-7", "Oren", "Orryn", ()))
        reset = self.one(new, successors={"gl-1": "gl-7"})
        self.assertEqual((reset.text, reset.source, reset.inherited), ("Orryn", "approved_community", "Orryn"))
        with self.assertRaises(ValueError):
            resolve(new, mine, HERE, successors={"gl-1": "gl-4", "gl-4": "gl-1"})

    def test_a_choice_stays_when_its_entry_is_gone_and_says_so(self):
        term = self.one([], [Choice("Oren", SHOW, name="gl-1")])
        self.assertEqual((term.text, term.inherited, term.flags), ("Oren", None, ("entry_gone",)))
        # An entry for another season is not gone. It only says nothing here.
        elsewhere = said("Orrin", scope=Scope(series="s", season=1))
        self.assertEqual(self.one([elsewhere], [Choice("Oren", SHOW, name="gl-1")]).flags, ())

    def test_a_choice_for_a_term_finds_its_entry_later(self):
        mine = [Choice("Oren", SHOW, term="Orrin")]
        alone = self.one([], mine)
        self.assertEqual((alone.name, alone.text, alone.flags), (None, "Oren", ()))
        joined = self.one([said("Orrin")], mine)
        self.assertEqual((joined.name, joined.text, joined.inherited), ("gl-1", "Oren", "Orrin"))
        self.assertEqual(len(resolve([said("Orrin", scope=ALL)], mine, HERE)), 2)  # the scope belongs to it
        twins = resolve([said("Orrin"), said("Orrin", name="gl-2")], mine, HERE)
        self.assertEqual([(t.name, t.text) for t in twins], [("gl-1", "Orrin"), ("gl-2", "Orrin"), (None, "Oren")])

    def test_dub_captions_need_more_than_one_episode(self):
        wiki, dub = said("Orin", "wiki_metadata"), said("Orrin", "official_dub_captions", episodes=frozenset({"e1"}))
        term = self.one([dub, wiki])
        self.assertEqual((term.text, term.flags), ("Orin", ()))
        self.assertEqual(self.one([dub]).flags, ("unverified",))
        term = self.one([replace(dub, episodes=frozenset({"e1", "e2"})), wiki])
        self.assertEqual((term.text, term.flags), ("Orrin", ("sources_differ",)))

    def test_an_episode_that_will_be_scored_never_supplies_a_spelling(self):
        dub = said("Orrin", "official_dub_captions", episodes=frozenset({"e1", "e2"}))
        wiki = said("Orin", "wiki_metadata")
        self.assertEqual(self.one([dub, wiki], withheld={"e9"}).text, "Orrin")
        self.assertEqual(self.one([dub, wiki], withheld={"e2"}).text, "Orin")
        self.assertEqual(resolve([dub], [], HERE, withheld={"e1", "e2"}), ())  # not even as a suggestion
        self.assertEqual(self.one([dub, wiki], withheld=["e1", "e2"]).others, ())

    def test_equal_sources_that_differ_are_a_conflict_with_a_steady_answer(self):
        some = [said("Orrin", "wiki_metadata"), said("Orin", "wiki_metadata"), said("Oren", "wiki_metadata", ALL)]
        answers = {(t.text, t.flags) for t in (self.one(p) for p in itertools.permutations(some))}
        self.assertEqual(answers, {("Orin", ("conflict",))})
        same = self.one([said("Orrin", "wiki_metadata"), said("Orrin", "wiki_metadata")])
        self.assertEqual(same.flags, ())
        few = said("Aren", "official_dub_captions", episodes=frozenset({"e8", "e9"}))
        most = self.one([few, said("Orrin", "official_dub_captions")])
        self.assertEqual((most.text, most.flags), ("Orrin", ("conflict",)))
        two = self.one([said("Orrin")], [Choice("Oren", SHOW, "gl-1"), Choice("Aren", SHOW, "gl-1")])
        self.assertEqual((two.text, two.flags), ("Aren", ("conflict",)))

    def test_a_suggestion_is_shown_but_never_used(self):
        term = self.one([said("Orrin", "suggestion", misheard=("Orange",))])
        self.assertEqual((term.text, term.inherited, term.flags), ("Orrin", None, ("unverified",)))
        self.assertEqual(candidates([term], "Orange"), ())
        meant = self.one([said("Orrin", "translation_evidence", misheard=("Orange",))])
        self.assertEqual((meant.text, candidates([meant], "Orange")), ("Orrin", ()))
        weak = said("Orin", "suggestion", misheard=("Orange",), accepted=("Ory",))
        term = self.one([said("Orrin"), weak])
        self.assertEqual((term.misheard, term.accepted, term.flags), ((), (), ()))

    def test_a_mishearing_is_only_ever_a_candidate(self):
        entry = said("Orrin", accepted=("Ory",), misheard=("Orange", "Ory"))
        terms = resolve([entry, said("Orane", name="gl-2", misheard=("Orange", "Orrin", "Ory"))], [], HERE)
        self.assertEqual({c.text for c in candidates(terms, "Orange")}, {"Orrin", "Orane"})
        for heard in ("Orrin", "Ory", "orange", ""):
            self.assertEqual(candidates(terms, heard), ())
        # The spelling that a personal choice replaced is proposed too, and so is the one of a weaker source.
        term = self.one([said("Orrin"), said("Orin", "wiki_metadata")], [Choice("Oren", SHOW, "gl-1")])
        self.assertEqual([candidates([term], h) for h in ("Orrin", "Orin")], [(Candidate("Oren", "glossary"),)] * 2)

    def test_what_is_not_a_spelling_is_refused_without_naming_it(self):
        secret = "Zyphquorl"
        bad = [
            ([said(secret, "personal")], []),
            ([said(secret, "guess")], []),
            ([said(secret, episodes=frozenset({"e1"}))], []),
            ([said(secret, "official_dub_captions", episodes=frozenset())], []),
            ([said(secret + "\nx")], []),
            ([said(secret * 20)], []),
            ([said(secret, misheard=("",))], []),
            ([said(secret, name="")], []),
            ([said(secret, scope=Scope(season=2))], []),
            ([], [Choice(secret, SHOW)]),
            ([], [Choice(secret, SHOW, "gl-1", secret)]),
            ([], [Choice(" " + secret, SHOW, "gl-1")]),
            ([], [Choice(secret, Scope(), "gl-1")]),
        ]
        for spellings, choices in bad:
            with self.subTest(spellings=len(spellings)), self.assertRaises(ValueError) as caught:
                resolve(spellings, choices, HERE)
            self.assertNotIn(secret, str(caught.exception))
        shown = repr(resolve([said(secret, accepted=(secret + "a",))], [Choice(secret + "b", SHOW, term=secret)], HERE))
        self.assertNotIn(secret, shown)

    def test_the_answer_never_depends_on_the_order_of_the_input(self):
        rng = random.Random(30)
        for _ in range(300):
            scopes, texts = (ALL, SHOW, SECOND, Scope(series="t")), ("a", "b", "c")
            some = [
                said(rng.choice(texts), rng.choice(CLASSES[1:]), rng.choice(scopes), rng.choice(("gl-1", "gl-2")))
                for _ in range(rng.randrange(6))
            ]
            mine = [
                Choice(rng.choice(texts), rng.choice(scopes), rng.choice(("gl-1", "gl-3")))
                for _ in range(rng.randrange(3))
            ]
            first = resolve(some, mine, HERE)
            rng.shuffle(some), rng.shuffle(mine)
            again = resolve(some, mine, HERE)
            short = [[(t.name, t.text, t.source, t.flags) for t in some] for some in (first, again)]
            self.assertEqual(*short)
            for t in first:  # by the plain rule: no spelling that holds here is of a stronger class
                self.assertTrue(all(CLASSES.index(t.source) <= CLASSES.index(o.source) for o in t.others))
                self.assertEqual(t.source == "personal", any(c.name == t.name and c.scope.covers(HERE) for c in mine))


class InRepair(Fresh):
    def test_dialogue_changes_only_by_a_choice(self):
        heard = [Word(" " + w, n * 0.5, n * 0.5 + 0.4, 0.5, 0) for n, w in enumerate("Ask Orange about it.".split())]
        transcript = self.heard(words=heard)
        terms = resolve([said("Orrin", misheard=("Orange",))], [], HERE)
        doubt = Doubt(1, 1, "a known mishearing", candidates(terms, "Orange"))
        kept, chosen = Made(Answer(None, "fruit")), Made(Answer(0, "a person"), name="b")
        for chooser, text in ((None, []), (kept, []), (chosen, ["Orrin"])):
            decided = settle(self.store, transcript, [doubt], chooser)
            self.assertEqual([r.text for r in readings(self.store, transcript, decided)], text)


class Linked(unittest.TestCase):
    """The table of decision 0011 for entries that share a name. ``read`` stands in for the reader of C65."""

    WIDE = {"id": "gl-1", "name": "nm-1", "term": "Orrin", "scope": ALL}
    NARROW = {"id": "gl-2", "name": "nm-1", "term": "Orryn", "scope": SECOND}
    FIRST = Scope(franchise="f", series="s", season=1)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = st.Store(pathlib.Path(folder.name) / "state")
        self.addCleanup(self.store.close)

    def read(self, entries, episode=HERE):
        way = {old: e["id"] for e in entries for old in e.get("supersedes", ())}
        way |= {e["id"]: e["name"] for e in entries if "name" in e}
        spellings = [said(e["term"], scope=e["scope"], name=e["id"]) for e in entries]
        return resolve(spellings, choices(self.store), episode, successors=way)

    def texts(self, *entries, episode=HERE):
        return sorted((t.text, t.inherited) for t in self.read(entries, episode))

    def alone(self, entry):
        return {k: v for k, v in entry.items() if k != "name"}

    def test_a_personal_franchise_spelling_holds_once_and_a_reset_shows_each_scope(self):
        choose(self.store, Choice("Oren", ALL, name="gl-1"))
        self.assertEqual(self.texts(self.WIDE, self.NARROW), [("Oren", "Orryn")])
        self.assertEqual(self.texts(self.WIDE, self.NARROW, episode=self.FIRST), [("Oren", "Orrin")])
        (term,) = self.read([self.WIDE, self.NARROW])
        self.assertEqual([c.name for c in term.choices], ["gl-1"])  # the entry it was made with
        self.assertEqual(reset(self.store, term.choices), 1)
        self.assertEqual(self.texts(self.WIDE, self.NARROW), [("Orryn", "Orryn")])
        self.assertEqual(self.texts(self.WIDE, self.NARROW, episode=self.FIRST), [("Orrin", "Orrin")])

    def test_without_the_field_every_entry_stands_alone_whatever_its_spelling(self):
        choose(self.store, Choice("Oren", ALL, name="gl-1"))
        same = {**self.NARROW, "term": "Orrin"}
        for other in (self.alone(same), {**same, "name": "nm-2"}):
            self.assertEqual(self.texts(self.alone(self.WIDE), other), [("Oren", "Orrin"), ("Orrin", "Orrin")])

    def test_two_linked_choices_are_both_kept_and_part_again_on_a_rollback(self):
        apart = self.alone(self.WIDE), self.alone(self.NARROW)
        for wide, narrow, holds in ((ALL, SECOND, "narrow"), (ALL, ALL, "narrow"), (SECOND, ALL, "wide")):
            with self.subTest(wide=wide, narrow=narrow):
                choose(self.store, Choice("wide", wide, name="gl-1"))
                choose(self.store, Choice("narrow", narrow, name="gl-2"))
                before = self.texts(*apart)
                self.assertEqual(before, [("narrow", "Orryn"), ("wide", "Orrin")])
                (term,) = self.read([self.WIDE, self.NARROW])
                self.assertEqual((term.text, {c.text for c in term.choices}), (holds, {"wide", "narrow"}))
                self.assertEqual(self.texts(*apart), before)
                reset(self.store, choices(self.store))

    def test_a_choice_follows_a_replaced_entry_to_its_name(self):
        choose(self.store, Choice("Oren", ALL, name="gl-1"))
        new = {**self.WIDE, "id": "gl-9", "term": "Orrine", "supersedes": ["gl-1"]}
        self.assertEqual(self.texts(new, self.NARROW), [("Oren", "Orryn")])
        self.assertEqual([c.name for c in choices(self.store)], ["gl-1"])

    def test_a_choice_follows_through_releases_that_were_skipped(self):
        later = {**self.WIDE, "id": "gl-8", "term": "Orrine", "supersedes": ["gl-1"]}
        last = {**self.WIDE, "id": "gl-9", "term": "Orrane", "supersedes": ["gl-1", "gl-8"]}
        choose(self.store, Choice("Oren", ALL, name="gl-1"))
        for release, below in ((self.WIDE, "Orrin"), (last, "Orrane"), (later, "Orrine"), (self.WIDE, "Orrin")):
            self.assertEqual(self.texts(release), [("Oren", below)])  # skipped forward, then rolled back step by step
        # Only the last step is not enough. The build of a release has to stop this.
        (gone, other) = self.read([{**last, "supersedes": ["gl-8"]}])
        self.assertEqual((gone.text, gone.flags, other.text), ("Oren", ("entry_gone",), "Orrane"))
        (term,) = self.read([last])
        self.assertEqual(reset(self.store, term.choices), 1)
        for release, below in ((last, "Orrane"), (self.WIDE, "Orrin")):
            self.assertEqual(self.texts(release), [(below, below)])

    def test_the_choice_of_a_vanished_entry_waits_for_a_person_and_moves_nowhere(self):
        choose(self.store, Choice("Oren", ALL, name="gl-1"))
        gone, other = self.read([{**self.NARROW, "term": "Orrin"}])
        self.assertEqual((gone.name, gone.text, gone.inherited, gone.flags), ("gl-1", "Oren", None, ("entry_gone",)))
        self.assertEqual((other.text, other.choices), ("Orrin", ()))


class Kept(unittest.TestCase):
    """Personal choices in the database."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = pathlib.Path(folder.name)
        self.store = st.Store(self.root / "state")
        self.addCleanup(self.store.close)

    def term(self, *spellings, store=None, **more):
        (term,) = resolve(spellings, choices(store or self.store), HERE, **more)
        return term

    def texts(self):
        return [c.text for c in choices(self.store)]

    def test_a_kept_choice_survives_a_restart_and_a_new_release_until_it_is_reset(self):
        choose(self.store, Choice("Oren", SHOW, name="gl-1"))
        with st.Store(self.root / "state") as again:
            self.assertEqual(self.term(said("Orrin"), store=again).text, "Oren")
        term = self.term(said("Orryn", name="gl-7"), successors={"gl-1": "gl-7"})
        self.assertEqual((term.text, term.inherited), ("Oren", "Orryn"))
        self.assertEqual(reset(self.store, term.choices), 1)
        after = self.term(said("Orryn", name="gl-7"), successors={"gl-1": "gl-7"})
        self.assertEqual((after.text, after.source, after.choices), ("Orryn", "approved_community", ()))
        self.assertEqual(reset(self.store, term.choices), 0)

    def test_the_newest_choice_in_a_scope_holds_and_a_reset_does_not_bring_back_an_older_one(self):
        for text in ("Orren", "Aren", "Oren"):
            choose(self.store, Choice(text, SHOW, name="gl-1"))
        self.assertEqual(self.texts(), ["Oren"])
        reset(self.store, choices(self.store))
        self.assertEqual(self.texts(), [])
        choose(self.store, Choice("Aren", SHOW, name="gl-1"))
        self.assertEqual(self.texts(), ["Aren"])

    def test_choices_for_other_scopes_and_other_names_stay(self):
        scopes = (ALL, SHOW, SECOND, Scope(community_slug="slug"), Scope(series="s"))
        for n, scope in enumerate(scopes):
            choose(self.store, Choice(f"n{n}", scope, name="gl-1"))
        choose(self.store, Choice("other", SHOW, name="gl-2"))
        choose(self.store, Choice("term", SHOW, term="gl-1"))  # a term may look like a name
        choose(self.store, Choice("term two", SHOW, term="gl-2"))
        self.assertEqual(self.texts(), ["n0", "n1", "n2", "n3", "n4", "other", "term", "term two"])
        self.assertEqual({c.scope for c in choices(self.store) if c.name == "gl-1"}, set(scopes))
        self.assertEqual(reset(self.store, [choices(self.store)[1]]), 1)
        self.assertEqual(self.texts(), ["n0", "n2", "n3", "n4", "other", "term", "term two"])

    def test_of_two_equally_narrow_choices_the_newer_one_holds_and_both_can_be_taken_back(self):
        # One was made before the name had an entry, the other one after.
        for first, second in itertools.permutations([("Orren", {"term": "Orrin"}), ("Aren", {"name": "gl-1"})]):
            for text, about in (first, second):
                choose(self.store, Choice(text, SHOW, **about))
            term = self.term(said("Orrin"))
            self.assertEqual((term.text, term.flags, len(term.choices)), (second[0], (), 2))
            self.assertEqual(reset(self.store, term.choices), 2)
            self.assertEqual(self.term(said("Orrin")).text, "Orrin")

    def test_a_choice_changed_since_it_was_read_is_not_taken_back(self):
        choose(self.store, Choice("Orren", SHOW, name="gl-1"))
        shown = choices(self.store)
        choose(self.store, Choice("Oren", SHOW, name="gl-1"))
        self.assertEqual(reset(self.store, shown), 0)
        self.assertEqual(self.texts(), ["Oren"])

    def test_a_choice_shown_before_the_table_was_made_anew_is_not_taken_back(self):
        # The numbers start again after a step back, so an old number can belong to another choice.
        choose(self.store, Choice("Orren", SHOW, name="gl-1"))
        shown = choices(self.store)
        st.migrate(self.store.db, self.store.folder, MIGRATIONS.index(SPELLINGS))
        st.migrate(self.store.db, self.store.folder)
        choose(self.store, Choice("Oren", SHOW, name="gl-1"))
        self.assertEqual([c.order for c in shown], [c.order for c in choices(self.store)])
        self.assertEqual(reset(self.store, shown), 0)
        self.assertEqual(self.texts(), ["Oren"])

    def test_what_a_reset_would_bring_back_is_shown_with_its_open_questions(self):
        choose(self.store, Choice("Oren", SHOW, name="gl-1"))
        term = self.term(said("Orrin"), said("Orryn"))
        self.assertEqual((term.flags, term.inherited, term.inherited_flags), ((), "Orrin", ("conflict",)))
        term = self.term(said("Orrin", "suggestion"))
        self.assertEqual((term.inherited, term.inherited_flags), (None, ("unverified",)))

    def test_what_cannot_be_kept_is_refused_and_nothing_is_written(self):
        for text, scope, about in (
            ("two\nlines", SHOW, {"name": "gl-1"}),
            ("\ud800", SHOW, {"name": "gl-1"}),
            ("Oren", Scope(season=2), {"name": "gl-1"}),
            ("Oren", Scope(series=""), {"name": "gl-1"}),
            ("Oren", Scope(series="s", season=True), {"name": "gl-1"}),
            ("Oren", Scope(series="s", season=-1), {"name": "gl-1"}),
            ("Oren", SHOW, {}),
            ("Oren", SHOW, {"name": "gl-1", "term": "Orrin"}),
        ):
            with self.subTest(text=ascii(text), scope=scope, about=about), self.assertRaises(ValueError) as error:
                choose(self.store, Choice(text, scope, **about))
            self.assertIs(type(error.exception), ValueError)  # and not the one of the encoder, which holds the text
            self.assertNotIn("Oren", str(error.exception))
        self.assertEqual(self.store._all("SELECT * FROM spelling_choice"), [])

    def test_the_history_never_changes(self):
        choose(self.store, Choice("Oren", SHOW, name="gl-1"))
        for change in ("UPDATE spelling_choice SET text = 'x'", "DELETE FROM spelling_choice"):
            with self.subTest(change=change), self.assertRaises(sqlite3.IntegrityError):
                self.store.db.execute(change)
        self.assertEqual(self.texts(), ["Oren"])

    def test_choices_come_back_from_a_backup(self):
        choose(self.store, Choice("Oren", SECOND, name="gl-1"))
        choose(self.store, Choice("Aren", ALL, term="Arin"))
        reset(self.store, choices(self.store)[1:])
        backup.snapshot(self.store, self.root / "copy")
        reset(self.store, choices(self.store))
        backup.apply(self.root / "copy", self.root / "new")
        backup.activate(self.root / "new")
        with st.Store(self.root / "new") as new:
            self.assertEqual([(c.text, c.scope, c.name) for c in choices(new)], [("Oren", SECOND, "gl-1")])

    def test_an_older_database_gets_the_table_and_a_step_back_leaves_a_copy(self):
        step = MIGRATIONS.index(SPELLINGS)
        choose(self.store, Choice("Oren", SHOW, name="gl-1"))
        st.migrate(self.store.db, self.store.folder, step)
        self.assertEqual(self.store._all("SELECT name FROM sqlite_master WHERE name LIKE 'spelling%'"), [])
        (copy,) = self.store.folder.glob("before-change-*.db")
        kept = sqlite3.connect(copy)
        self.addCleanup(kept.close)
        self.assertEqual(kept.execute("SELECT text FROM spelling_choice").fetchall(), [("Oren",)])
        st.migrate(self.store.db, self.store.folder)
        self.assertEqual(self.texts(), [])


if __name__ == "__main__":
    unittest.main()
