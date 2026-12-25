"""C31: names in a transcript are found, a mishearing is only a doubt, and an unknown name is listed. All made up."""

import random
import unittest
from dataclasses import replace

from captionarr.glossary import Choice, Scope, Spelling, resolve
from captionarr.names import Unknown, hint, select
from captionarr.recognition import Word
from captionarr.repair import Answer, readings, settle
from tests.test_recognition import Fresh
from tests.test_repair import Made

HERE = Scope(series="s")


def said(text):
    return [Word(" " + w, n * 0.5, n * 0.5 + 0.4, 0.5, 0) for n, w in enumerate(text.split())]


def terms(*spellings):
    """Each one is the text, what it is misheard as, and more fields of a spelling."""
    out = []
    for n, (text, misheard, *more) in enumerate(spellings):
        given = {"source": "approved_community", "scope": HERE, "misheard": misheard, **(more[0] if more else {})}
        out.append(Spelling(f"gl-{n}", text, **given))
    return resolve(out, [], HERE)


CAST = terms(
    ("Orrin", ("Orin", "Orange", "oar in")), ("Sable Harbor", ("Table Harbor",)), ("Vess", ("Vest",)),
    ("Harbor Watch", ()), ("Quillon", ("quill on",), {"accepted": ("Quill",)}),
)  # fmt: skip


class Names(unittest.TestCase):
    def doubts(self, text, given=CAST):
        words = said(text) if isinstance(text, str) else text
        return [(d.first, d.last, [c.text for c in d.candidates]) for d in select(given, words).doubts]

    def unknown(self, text, given=CAST):
        return {u.text: len(u.places) for u in select(given, said(text)).unknown}

    def test_a_term_is_shown_with_its_source_and_its_places(self):
        found = select(CAST, said("We saw Orrin. Then Orrin's ship left Sable Harbor, and Orin fell.")).found
        self.assertEqual([(f.term.text, f.heard, f.doubted) for f in found], [
            ("Orrin", ((2, 2), (4, 4)), ((10, 10),)), ("Sable Harbor", ((7, 8),), ()),
        ])  # fmt: skip
        self.assertEqual({f.term.source for f in found}, {"approved_community"})

    def test_a_known_mishearing_is_a_doubt_whatever_stands_around_it(self):
        for text, place, instead in (
            ('He said "Orin!"', (2, 2), "Orrin"),
            ("Not Orin's fault", (1, 1), "Orrin's"),
            ("Not Orin’s fault", (1, 1), "Orrin’s"),
            ("The Orins' house", (1, 1), "Orrins"),
            ("Ask oar in now", (1, 2), "Orrin"),
            ("Ask ORIN now", (1, 1), "Orrin"),
            ("At Table Harbor, today", (1, 2), "Sable Harbor"),
        ):
            with self.subTest(text):
                self.assertEqual(self.doubts(text), [(*place, [instead])])

    def test_what_is_right_stays(self):
        for text in ("Orrin", "Orrin's", "Orrins", "Quill is here", "Sable Harbor", "Sable Harbor's"):
            with self.subTest(text):
                self.assertEqual(self.doubts(text), [])
        (found,) = select(CAST, said("Quill is here")).found  # another accepted form
        self.assertEqual((found.term.text, found.heard), ("Quillon", ((0, 0),)))
        # Right for one name and a mishearing of another.
        both = terms(("Orrin", ("Orin",)), ("Orin", ()))
        self.assertEqual(self.doubts("Orin left", both), [])
        self.assertEqual(self.doubts("The Orins left", terms(("Orin", ()), ("Vess", ("Orins",)))), [])
        (found,) = select(both, said("Orin left")).found
        self.assertEqual(found.term.text, "Orin")

    def test_the_longest_match_counts(self):
        given = terms(
            ("Sable Harbor", ()), ("Arbor", ("Harbor",)), ("Kest", ("Table",)), ("Mott Vale", ("Table Vale",)),
        )  # fmt: skip
        self.assertEqual(self.doubts("in Sable Harbor and in Harbor", given), [(5, 5, ["Arbor"])])
        self.assertEqual(self.doubts("near Table Vale or Table", given), [(1, 2, ["Mott Vale"]), (4, 4, ["Kest"])])

    def test_one_name_written_in_two_ways_is_one_name(self):
        given = terms(("D’Arn", ("Dé Arn",)))
        self.assertEqual([f.heard for f in select(given, said("with D'Arn and D’Arn")).found], [((1, 1), (3, 3))])
        self.assertEqual(self.doubts("with De\u0301 Arn", given), [(1, 2, ["D’Arn"])])

    def test_words_do_not_join_across_a_mark(self):
        self.assertEqual(self.doubts("Take the oar. In we go"), [])
        self.assertEqual(self.doubts("at the Table, Harbor"), [])

    def test_a_mark_that_stands_alone_is_never_part_of_a_name(self):
        for more in ((), (("Sable Harbor", ()),), (("One Two Three Four", ()),)):
            given = terms(("Orrin", ("Orin",)), *more)
            for text, at in (("We saw . Orin next", 3), ("We saw Orin . Then", 2), ("- Orin -", 1), (". . Orin", 2)):
                with self.subTest(text, more=len(more)):
                    self.assertEqual(self.doubts(text, given), [(at, at, ["Orrin"])])
            found = select(given, said("We saw . Orrin . Then")).found
            self.assertEqual([f.heard for f in found], [((3, 3),)])

    def test_an_accent_can_be_a_sign_of_its_own(self):
        apart = "Rene\u0301"
        given = terms(("René", ()), ("Zoé", (apart,)))
        (found,) = select(given[:1], said(f"We met {apart}, {apart} and René, René")).found
        self.assertEqual(found.heard, ((2, 2), (3, 3), (5, 5), (6, 6)))
        self.assertEqual(self.doubts(f"met {apart}, and René's", given[1:]), [(1, 1, ["Zoé"]), (3, 3, ["Zoé's"])])
        self.assertEqual(self.unknown(f"met {apart} Tull", ()), {"René Tull": 1})
        # q with an accent has no single sign, so it stays apart.
        self.assertEqual(self.doubts("met Maq\u0301.", terms(("Orrin", ("Maq\u0301",)))), [(1, 1, ["Orrin"])])
        self.assertEqual(self.doubts("met Maq\u0301.", terms(("Orrin", ("Maq",)))), [])

    def test_a_right_name_is_never_part_of_a_doubt(self):
        given = terms(("Ann", ()), ("Emery", ("Ann Marie", "Marie Ann", "Marie")), ("Joss", ("Marie Ann Cole",)))
        for text in ("Ann Marie", "Marie Ann", "Marie Ann Cole"):
            doubts = self.doubts(text, given)
            self.assertEqual([d[2] for d in doubts], [["Emery"]], text)
            self.assertEqual(text.split()[doubts[0][0]], "Marie")
        # A longer right name stays whole.
        given = terms(("Ann", ()), ("Ann Marie", ()), ("Emery", ("Marie",)))
        self.assertEqual(self.doubts("Ann Marie and Marie", given), [(3, 3, ["Emery"])])
        # A suggestion protects nothing.
        given = terms(("Ann", (), {"source": "suggestion"}), ("Emery", ("Ann Marie",)))
        self.assertEqual(self.doubts("Ann Marie", given), [(0, 1, ["Emery"])])

    def test_a_small_word_is_not_a_name(self):
        given = terms(("Light", ("Lite",)), ("ka", ()))
        selection = select(given, said("turn the light on, Light, my ka"))
        self.assertEqual([(f.term.text, f.heard) for f in selection.found], [("Light", ((4, 4),)), ("ka", ((6, 6),))])
        self.assertEqual(selection.doubts, ())
        self.assertEqual(self.doubts("an orange, Orange"), [(2, 2, ["Orrin"])])
        small = terms(("Quillon", ("quill on",)))
        self.assertEqual(self.doubts("quill on Quill on", small), [(0, 1, ["Quillon"]), (2, 3, ["Quillon"])])

    def test_an_s_is_an_ending_only_of_a_name_in_capitals(self):
        given = terms(("Orrin", ("orange",)), ("Alexis", ("Alex",)))
        self.assertEqual(self.doubts("two oranges fell", given), [])
        self.assertEqual(self.doubts("The Oranges fell", given), [(1, 1, ["Orrins"])])
        self.assertEqual(self.doubts("The Alexs fell", given), [])  # HISSING: no bare s after an x
        self.assertEqual(self.doubts("The Rinxs fell", terms(("Orrin", ("Rinx",)))), [])
        self.assertEqual(self.doubts("The Alicks fell", terms(("Alexis", ("Alick",)))), [])  # nor "Alexiss"
        self.assertEqual(self.doubts("It is Alick's", terms(("Alexis", ("Alick",)))), [(2, 2, ["Alexis's"])])

    def test_a_name_as_it_is_goes_before_the_plural_of_another(self):
        given = terms(("Kessa", ()), ("Kessas", ()))
        for text, name in (("Kessas", "Kessas"), ("Kessa", "Kessa"), ("Kessa's", "Kessa"), ("Kessas'", "Kessas")):
            self.assertEqual([f.term.text for f in select(given, said(f"with {text} here")).found], [name], text)
        self.assertEqual([f.term.text for f in select(given[:1], said("with Kessas here")).found], ["Kessa"])
        # Two names that are spelled alike cannot be told apart, so both are shown.
        self.assertEqual(len(select(terms(("Kessa", ()), ("Kessa", ())), said("with Kessas here")).found), 2)

    def test_two_names_with_one_mishearing_are_both_offered(self):
        given = terms(("Orrin", ("Orin",)), ("Oryn", ("Orin",)))
        self.assertEqual(self.doubts("Orin left", given), [(0, 0, ["Orrin", "Oryn"])])

    def test_a_suggestion_is_shown_and_never_offered(self):
        given = terms(("Orrin", ("Orin",), {"source": "suggestion"}), ("Vess", ("Orrin",)))
        (orrin,) = select(given[:1], said("Then Orrin left with Orin")).found
        self.assertEqual((orrin.heard, orrin.doubted, orrin.term.flags), (((1, 1),), (), ("unverified",)))
        self.assertEqual(self.doubts("Then Orrin left with Orin", given), [(1, 1, ["Vess"])])
        self.assertEqual(self.doubts("with Orin", [replace(given[0], misheard=("Orin",))]), [])

    def test_a_word_in_pieces_is_one_word(self):
        words = [Word(" the", 0, 1), Word(" Zif", 1, 2), Word("-Corl", 2, 3), Word(" ran", 3, 4)]
        self.assertEqual(self.doubts(words, terms(("Zyph-Corl", ("Zif-Corl",)))), [(1, 2, ["Zyph-Corl"])])

    def test_an_unknown_name_is_listed_and_not_doubted(self):
        text = "Now Mox, Orrin met Brakka Tull. Then Brakka Tull's crew ran, and I left with Denna and Orin."
        self.assertEqual(self.unknown(text), {"Brakka Tull": 2, "Mox": 1, "Denna": 1})
        self.assertEqual(next(iter(self.unknown(text))), "Brakka Tull")  # the most frequent first
        self.assertEqual([d[2] for d in self.doubts(text)], [["Orrin"]])
        self.assertEqual(select((), said("met Brakka Tull")).unknown, (Unknown("Brakka Tull", ((1, 2),)),))

    def test_what_is_no_sign_of_a_name(self):
        self.assertEqual(self.unknown("Brakka left. Then I'm sure I’ll go. Yes, I will"), {})  # starts of sentences
        self.assertEqual(self.unknown("the Captain and a captain, two Boats and one boat"), {})
        self.assertEqual(self.unknown("met Brakka, Tull and - Mox"), {"Brakka": 1, "Tull": 1, "Mox": 1})

    def test_nothing_private_is_printed(self):
        selection = select(CAST, said("Then Orin met Brakka"))
        for text in ("Orrin", "Orin", "Brakka"):
            self.assertNotIn(text, repr(selection))

    def test_nothing_to_find_is_no_error(self):
        odd = (terms(("!!", ())), said("!!"))
        for given, words in (((), []), (CAST, []), ((), said("a word")), (CAST, said("... - !")), odd):
            self.assertEqual(select(given, words).doubts, ())

    def test_the_same_input_gives_the_same_answer_and_doubts_never_overlap(self):
        rng = random.Random(31)
        pool = "Orrin Orin Orange oar in Table Sable Harbor Watch Vest quill on the Brakka, ran. Orin's Tull".split()
        for _ in range(300):
            words = said(" ".join(rng.choices(pool, k=rng.randrange(25))))
            first = select(CAST, words)
            self.assertEqual(first, select(CAST, list(words)))
            places = sorted([p for f in first.found for p in f.heard] + [(d.first, d.last) for d in first.doubts])
            self.assertTrue(all(a[1] < b[0] for a, b in zip(places, places[1:], strict=False)))
            shuffled = list(CAST)
            rng.shuffle(shuffled)
            again = select(shuffled, words)
            self.assertEqual({(f.term.text, f.heard, f.doubted) for f in again.found},
                             {(f.term.text, f.heard, f.doubted) for f in first.found})  # fmt: skip
            self.assertEqual(again.unknown, first.unknown)


class Hints(unittest.TestCase):
    """Which names a second hearing is given, by what the translation says."""

    CAST = terms(
        ("Mira Vale", ("Mirror",)), ("Orrin", ("Orange",)), ("Hope", ()), ("Sable-Harbor", ()),
        ("Quillon", (), {"accepted": ("Quill",)}), ("Prince of Tull", ()),
    )  # fmt: skip

    def sent(self, *lines, given=CAST):
        return [(n.text, n.times) for n in hint(given, lines).names]

    def test_only_names_of_this_episode_the_most_frequent_first(self):
        found = self.sent("Orrin's here!", "Wait, Orrin-san.", "Mira Vale? No.")
        self.assertEqual(found, [("Orrin", 2), ("Mira Vale", 1)])
        self.assertEqual(self.sent("Sable Harbor", "the Sable-Harbor—Quill"), [("Sable-Harbor", 2), ("Quill", 1)])
        self.assertEqual(self.sent("Nobody."), [])
        self.assertEqual(self.sent(), [])

    def test_a_part_of_a_name_is_sent_as_it_stands_there(self):
        self.assertEqual(self.sent("Mira!", "Lord Vale", "Tull", "the prince"), [("Mira", 1), ("Tull", 1), ("Vale", 1)])
        two = terms(("Mira Vale", ()), ("Orrin Vale", ()), ("Vess", ()), ("Vess Tan", ()), ("Al Of The", ()))
        (vale,), (vess,), none = (hint(two, [line]).names for line in ("Vale", "Vess", "Al Of The Tan of"))
        self.assertEqual([t.text for t in vale.terms], ["Mira Vale", "Orrin Vale"])
        self.assertEqual([t.text for t in vess.terms], ["Vess"])  # the whole name, not a part of the other
        self.assertEqual([n.text for n in none], ["Al Of The", "Tan"])
        self.assertEqual(self.sent("Al, Of, The", given=two), [])  # too short, or says nothing alone

    def test_a_word_that_is_also_written_small_is_not_sent(self):
        self.assertEqual(self.sent("Hope is here.", "I hope so. Orrin?"), [("Orrin", 1)])
        self.assertEqual(hint(self.CAST, ["Hope is here.", "I hope so."]).common, ("Hope",))
        self.assertEqual(self.sent("an orrin", "mira vale", "Mira vale"), [])
        self.assertEqual(self.sent("Hope is here."), [("Hope", 1)])

    def test_other_episodes_tell_ordinary_words_and_the_order_and_bring_no_name(self):
        here = ["Hope and Orrin", "Mira Vale", "Mira Vale"]
        self.assertEqual(self.sent(*here), [("Mira Vale", 2), ("Hope", 1), ("Orrin", 1)])
        found = hint(self.CAST, here, ["I hope so.", "Orrin! Orrin!", "Quill, Sable Harbor", "Tull"])
        self.assertEqual([(n.text, n.times) for n in found.names], [("Orrin", 1), ("Mira Vale", 2)])
        self.assertEqual(found.common, ("Hope",))
        self.assertEqual(hint(self.CAST, [], here), hint(self.CAST, []))  # nothing without its own translation
        self.assertEqual(hint(self.CAST, ["Orrin"], ["Hope, I hope"]).common, ())  # not a word of this episode

    def test_another_episode_adds_no_source_to_a_name(self):
        given = resolve([Spelling("1", "Orrin", "wiki_metadata", HERE), Spelling("2", "Orrin", "wiki_metadata", HERE),
                         Spelling("2", "Olin", "official_localization", HERE)], [], HERE)  # fmt: skip
        found = hint(given, ["Olin"], ["Orrin"]).names
        self.assertEqual([[t.name for t in n.terms] for n in found], [["2"]])

    def test_no_name_goes_over_two_lines_or_a_comma(self):
        self.assertEqual(self.sent("Mira", "Vale", "Mira, Vale"), [("Mira", 2), ("Vale", 2)])

    def test_a_translation_shows_who_is_there_and_not_how_the_name_is_spelled(self):
        here = {"source": "wiki_metadata", "scope": HERE}
        both = [Spelling("1", "Orrin", **here), Spelling("1", "Olin", "translation_evidence", HERE),
                Spelling("1", "Oren", "suggestion", HERE), Spelling("2", "Olin Vale", **here),
                Spelling("3", "Hope", **here), Spelling("3", "Nozomi", "translation_evidence", HERE)]  # fmt: skip
        given = resolve(both, [], HERE)
        self.assertEqual(self.sent("Olin!", given=given), [("Orrin", 1)])
        self.assertEqual(self.sent("Oren and Orange!", given=given), [])
        self.assertEqual(self.sent("Nozomi", given=given), [("Hope", 1)])
        self.assertEqual(self.sent("Nozomi, I hope", given=given), [])
        other = [Spelling("1", "Velda", **here), Spelling("1", "Grace", "official_localization", HERE)]
        self.assertEqual(self.sent("Grace", given=resolve(other, [], HERE)), [("Velda", 1)])
        self.assertEqual(self.sent("Grace, say grace", given=resolve(other, [], HERE)), [])
        mine = resolve(both, [Choice("Orryn", HERE, name="1")], HERE)
        self.assertEqual(self.sent("Olin and Orrin", given=mine), [("Orryn", 2)])
        self.assertEqual([t.source for t in hint(mine, ["Olin"]).names[0].terms], ["personal"])

    def test_a_name_that_only_a_translation_or_a_suggestion_has_is_never_sent(self):
        for source in ("translation_evidence", "suggestion"):
            given = terms(("Orrin", ("Orange",), {"source": source}))
            self.assertEqual(self.sent("Orrin", "Orange", given=given), [])

    def test_the_order_of_the_input_does_not_matter_and_nothing_private_is_printed(self):
        lines = ["Mira Vale", "Orrin", "Mira", "Quill and Hope", "Sable Harbor", "a hope"]
        first = hint(self.CAST, lines)
        again = hint(self.CAST[::-1], lines[::-1])
        self.assertEqual([(n.text, n.times) for n in again.names], [(n.text, n.times) for n in first.names])
        self.assertEqual(again.common, first.common)
        for text in ("Mira", "Orrin", "Hope", "Quill"):
            self.assertNotIn(text, repr(first))


class Chosen(Fresh):
    def test_only_a_choice_changes_the_words_and_unknown_names_stay(self):
        transcript = self.heard(words=said("Is it Orin's? Brakka, ask oar in."))
        doubts = select(CAST, said("Is it Orin's? Brakka, ask oar in.")).doubts
        self.assertEqual(readings(self.store, transcript, settle(self.store, transcript, doubts, None)), [])
        yes = Made(Answer(0, "a person"), Answer(0, "a person"))
        read = readings(self.store, transcript, settle(self.store, transcript, doubts, yes))
        self.assertEqual([(r.first, r.last, r.text) for r in read], [(2, 2, "Orrin's?"), (5, 6, "Orrin.")])


if __name__ == "__main__":
    unittest.main()
