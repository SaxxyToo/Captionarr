"""C30: the class of a source decides on a spelling, then its scope. A personal choice survives. Names are made up."""

import itertools
import random
import unittest
from dataclasses import replace

from captionarr.glossary import CLASSES, Choice, Scope, Spelling, candidates, resolve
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
        for heard in ("Orrin", "Ory", "orange", "Oranges", ""):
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


if __name__ == "__main__":
    unittest.main()
