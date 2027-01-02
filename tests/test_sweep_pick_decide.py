"""Size, ESL and BSA pick between the forms of one thing, not between different things."""
import unittest

from skyrimdl.decide import Opt, decide_each, decide_one
from skyrimdl.fomod import _extras
from skyrimdl.setup import Setup


def opts(*names):
    return [Opt(i, name, i == 0, _extras(name)) for i, name in enumerate(names)]


class OneOfThemTests(unittest.TestCase):
    def pick(self, *names, **setup):
        return decide_one(opts(*names), Setup(**setup))

    def test_a_form_doesnt_choose_between_different_things(self):
        for names in (("Main File", "Alternate Perk Tree - ESL"), ("Book Covers Original - Loose", "Book Covers Desaturated - BSA"),
                      ("Noble Farmhouses 4K", "Noble Whiterun 2K")):
            with self.subTest(names=names):
                d = self.pick(*names, texture="2K")
                self.assertEqual((d.picked, d.certain), ([0], False))

    def test_it_does_choose_between_forms_of_one_thing(self):
        for names in (("Rocks 4K", "Rocks 2K"), ("Rocks - Loose", "Rocks - BSA"), ("Regular", "ESL flagged"), ("Rocks v1.2", "Rocks ESL v1.1"),
                      ("4K (recommended)", "2K"), ("Non-ESL", "ESL"), ("Rocks 1K - Loose", "Rocks 2K - BSA")):
            with self.subTest(names=names):
                d = self.pick(*names, texture="2K")
                self.assertEqual((d.picked, d.certain), ([1], True))

    def test_the_authors_thing_in_your_form(self):
        d = self.pick("Foo Vanilla 4K", "Foo Vanilla 2K", "Foo Mossy 2K", "Foo Mossy 4K", texture="2K")
        self.assertEqual((d.picked, d.certain), ([1], False))
        self.assertIn("Foo Mossy", d.reason)

    def test_not_esl_and_no_bsa_are_what_they_say(self):
        self.assertEqual(_extras("Non-ESL"), frozenset())
        self.assertEqual(_extras("ESP (not ESL flagged)"), frozenset())
        self.assertEqual(_extras("Loose files (no BSA)"), {("archive", "loose")})
        self.assertEqual(self.pick("Foo - BSA", "Foo - Loose files (no BSA)", archive="loose").picked, [1])
        self.assertEqual(self.pick("Foo - BSA", "Foo - Loose files (no BSA)").picked, [0])


class EachTests(unittest.TestCase):
    def pick(self, *names, already=frozenset(), **setup):
        return decide_each(opts(*names), Setup(**setup), lambda o: False, already).picked

    def test_a_form_doesnt_leave_another_thing_off(self):
        self.assertEqual(self.pick("CBBE Bodyslide - Armor", "CBBE Bodyslide - Clothes ESL", female_body="cbbe", bodyslide="yes"), [0, 1])
        self.assertEqual(self.pick("ENB Light - candles", "ENB Light - lanterns ESL", post="enb"), [0, 1])
        self.assertEqual(self.pick("ENB Light - candles", "ENB Light - candles ESL", post="enb"), [1])

    def test_your_body_beats_one_that_also_works(self):
        names = ("Witch Slayer CBBE BodySlide", "Witch Slayer 3BA BodySlide")
        for already in (frozenset(), {("female_body", "3ba")}):
            self.assertEqual(self.pick(*names, already=already, female_body="3ba", bodyslide="yes"), [1])
        self.assertEqual(self.pick("CBBE Bodyslide - Armor", "3BA Bodyslide - Clothes", female_body="3ba", bodyslide="yes"), [0, 1])


if __name__ == "__main__":
    unittest.main()
