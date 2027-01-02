"""The installer options that were left as the author has them: what they are, and your answers."""

import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace as N

from skyrimdl import installers, mo2addon, review
from skyrimdl.setup import Setup
from tests import test_connections as base
from tests.test_fomod import file_dep, folder, group, option, step, steps, when, xml

LOOK = xml('<requiredInstallFiles>' + folder("Core") + '</requiredInstallFiles>' + steps(step(
    "Look", group("Hair", "SelectExactlyOne", option("Short", folder("S")), option("Long", folder("L")).replace(
        "<description>d</description>", '<description>Very long</description><image path="fomod\\long.png"/>')),
    group("Extras", "SelectAny", option("Hat", folder("H")),
          option("Gone", folder("H"), patterns=when(file_dep("No.esp", "Missing"), "NotUsable"))))))
FILES = ["fomod/ModuleConfig.xml", "fomod/Long.png", "Core/a.esp", "S/hair.nif", "L/hair.nif", "L/long.nif", "H/hat.nif"]


def archive(path, prefix=""):
    with zipfile.ZipFile(path, "w") as z:
        for name in FILES:
            z.writestr(prefix + name, LOOK if name == FILES[0] else name)
    return path


class AnswersTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "answers.json"

    def test_kept_for_next_time(self):
        answers = review.Answers(self.path)
        self.assertEqual(answers.all(), {})
        answers.put(7, "Look > Hair", ["Long"], ["Short", "Long"])
        answers.put(8, "x", [], ["A"])
        again = review.Answers(self.path)
        self.assertEqual([again.of(7)["Look > Hair"][k] for k in ("picked", "of")], [["Long"], ["Short", "Long"]])
        again.forget(7, "Look > Hair")
        again.forget(7, "never asked")
        self.assertEqual(review.Answers(self.path).all(), {"8": answers.all()["8"]})

    def test_a_broken_file_is_no_answers(self):
        for text in ("{", "[1]", '{"7": 3, "8": {"x": 1}}'):
            self.path.write_text(text)
            self.assertEqual(review.Answers(self.path).all(), {})

    def test_they_go_to_mo2_with_the_plan(self):
        told = mo2addon.installer_options("assisted", Setup(), [], answers={"7": {"a": {"picked": [], "of": []}}})
        self.assertEqual(told["answers"], {"7": {"a": {"picked": [], "of": []}}})


class TickedTests(unittest.TestCase):
    """What the add-on in MO2 wrote down about the options it ticked."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def test_out_of_the_log_of_earlier_versions(self):
        (self.dir / mo2addon.OPTIONS_LOG).write_text(
            "What SkyrimDownloaded decided (the last run).\n(?) = left.\n\n"
            "Hair - Mod   [2 for mods in your list]\n"
            "    Look > Hair: Long, dark   - your setup  (?)\n"
            "    Options > Extras: nothing   - nothing says so\n"
            "    note: Look > Hair: something\n"
            "Other   data folder: Data\n"
            "By Hand\n    A > B: C   - why\n"
            "By Hand   -> MO2's own window: broken\n", encoding="utf-8")
        self.assertEqual(review.ticked(self.dir), {"hair - mod": {"Look > Hair": "Long, dark", "Options > Extras": "nothing"}})

    def test_the_lasting_record_goes_first_and_its_last_line_counts(self):
        (self.dir / mo2addon.OPTIONS_LOG).write_text("Mod\n    A > B: Old   - x\nAlso\n    A > B: C   - x\n", encoding="utf-8")
        (self.dir / mo2addon.TICKED_FILE).write_text(
            '{"mod": "Mod", "ticked": {"A > B": ["One"]}}\n{"mod": "Mod", "ticked": {"A > B": ["Two"]}}\n'
            '{"mod": "Hand", "ticked": {"A > B": ["Two"]}}\n{"mod": "Hand"}\nnonsense\n[1]\n', encoding="utf-8")
        self.assertEqual(review.ticked(self.dir), {"mod": {"A > B": ["Two"]}, "also": {"A > B": "C"}})

    def test_nothing_there(self):
        self.assertEqual(review.ticked(self.dir), {})


class ScanTests(unittest.TestCase):
    setUp, add = base.ScanTests.setUp, base.ScanTests.add

    def styled(self, files=None, mod_id=7, file_id=70, name="Hair Mod"):
        plan, opt = self.add(mod_id, file_id, name, files)
        archive(self.downloads / opt.file_name)
        return plan

    def scan(self, answers=None, **more):
        (self.profile / "modlist.txt").write_text("\n".join(self.on))
        return review.scan(self.inst, self.inst / "mods", self.downloads, self.jobs, known=[], setup=Setup(),
                           game=(1, 6, 1170), answers=answers or {}, **more)

    def test_what_was_left_as_the_author_has_it(self):
        plan = self.styled()
        self.add(1, 11, "Plain", ["p.esp"])
        report = self.scan()
        item, = report.items
        self.assertEqual((item.plan, item.file_id, item.installed), (plan, 70, False))
        q, = item.questions
        self.assertEqual((q.where, q.one, q.none, q.picked, q.answered), ("Look > Hair", True, False, [0], False))
        self.assertEqual([(c.name, c.about, c.image, c.able) for c in q.options],
                         [("Short", "d", "", True), ("Long", "Very long", "fomod/Long.png", True)])
        self.assertEqual((report.read, report.unread), (2, 0))

    def test_what_is_installed_is_what_is_picked(self):
        self.styled(["a.esp", "hair.nif", "long.nif"])
        item, = self.scan().items
        self.assertTrue(item.installed)
        self.assertEqual(item.questions[0].picked, [1])         # you took Long in MO2's own window

    def test_an_answer(self):
        self.styled()
        answers = {"7": {"Look > Hair": {"picked": ["Long"], "of": ["Short", "Long"]}}}
        report = self.scan(answers)
        item, = report.items
        q, = item.questions
        self.assertEqual((q.picked, q.answered), ([1], True))
        self.assertEqual(report.open, 0)
        # one given just now
        report.again(item, {"7": {}})
        self.assertEqual((item.questions[0].answered, report.open), (False, 1))

    def test_different_from_what_is_installed(self):
        self.styled(["a.esp", "hair.nif"])
        answers = {"7": {"Look > Hair": {"picked": ["Long"], "of": ["Short", "Long"]}}}
        item, = self.scan(answers).items
        self.assertTrue(item.differs)
        answers["7"]["Look > Hair"]["picked"] = ["Short"]
        item, = self.scan(answers).items
        self.assertFalse(item.differs)

    def same_names(self, answer, at):
        """Two options that install files of the same names: which one is there can't be seen."""
        data = xml(steps(step("S", group("Color", "SelectExactlyOne", option("Red", folder("S")), option("Blue", folder("Core2"))),
                              group("Notes", "SelectAny", option("Just a flag", flags='<flag name="a">1</flag>')))))
        plan, opt = self.add(9, 90, "Colors", ["hair.nif"])
        with zipfile.ZipFile(self.downloads / opt.file_name, "w") as z:
            for name, text in (("fomod/ModuleConfig.xml", data), ("S/hair.nif", "r"), ("Core2/hair.nif", "b")):
                z.writestr(name, text)
        of = {"Color": ["Red", "Blue"], "Notes": ["Just a flag"]}
        item, = self.scan({"9": {f"S > {k}": {"picked": v, "of": of[k], "at": at} for k, v in answer.items()}}).items
        return item

    def test_another_color_is_to_be_installed(self):
        self.assertTrue(self.same_names({"Color": ["Blue"]}, time.time() + 60).differs)

    def test_another_color_installed_since(self):
        self.assertFalse(self.same_names({"Color": ["Blue"]}, time.time() - 600).differs)

    def test_the_color_it_had_anyway(self):
        self.assertFalse(self.same_names({"Color": ["Red"]}, time.time() + 60).differs)

    def test_an_option_without_files_is_nothing_to_install(self):
        self.assertFalse(self.same_names({"Color": ["Red"], "Notes": ["Just a flag"]}, time.time() + 60).differs)

    def test_files_that_another_option_brings_too(self):
        # Long brings hair.nif as Short does
        self.styled(["a.esp", "hair.nif", "long.nif"])
        answers = {"7": {"Look > Hair": {"picked": ["Long"], "of": ["Short", "Long"], "at": time.time() + 60}}}
        self.assertFalse(self.scan(answers).items[0].differs)

    def colors(self, done, files=("hair.nif",), answers=None, core=""):
        """What is installed of two colors whose files have the same names."""
        data = xml(core + steps(step("S", group("Color", "SelectExactlyOne", option("Red", folder("S")),
                                                option("Blue, dark", folder("B"))))))
        plan, opt = self.add(9, 90, "Colors", list(files))
        with zipfile.ZipFile(self.downloads / opt.file_name, "w") as z:
            for name, text in (("fomod/ModuleConfig.xml", data), ("S/hair.nif", "r"), ("B/hair.nif", "b"), ("All/hair.nif", "a")):
                z.writestr(name, text)
        self.name = self.on[0].lstrip("+")
        item, = self.scan(answers, done=done(self.name) if done else None).items
        return item

    def test_names_that_do_not_tell_say_so(self):
        q, = self.colors(None).questions
        self.assertEqual((q.picked, q.known), ([0], False))

    def test_the_add_on_s_own_record_tells(self):
        q, = self.colors(lambda name: {name.lower(): {"S > Color": ["Blue, dark"]}}).questions
        self.assertEqual((q.picked, q.known), ([1], True))

    def test_a_record_whose_files_are_gone_is_an_old_one(self):
        q, = self.colors(lambda name: {name.lower(): {"S > Color": ["Red"]}}, files=["other.nif"]).questions
        self.assertFalse(q.known)

    def test_the_record_and_your_answer(self):
        at = time.time() - 600
        for picked, differs in (("Red", True), ("Blue, dark", False)):
            self.setUp()
            item = self.colors(lambda name: {name.lower(): {"S > Color": ["Blue, dark"]}}, answers={"9": {"S > Color": {
                "picked": [picked], "of": ["Red", "Blue, dark"], "at": at}}})
            self.assertEqual(item.differs, differs, picked)

    def test_an_option_you_chose_that_plainly_is_not_there(self):
        # ...though it can't be told what is, of the others ("Flag" has no files)
        data = xml(steps(step("S", group("Extras", "SelectAny", option("Flag", ""), option("Hat", folder("S")), option("Cap", folder("B"))))))
        plan, opt = self.add(9, 90, "Extras", ["cap.nif"])
        with zipfile.ZipFile(self.downloads / opt.file_name, "w") as z:
            for name, text in (("fomod/ModuleConfig.xml", data), ("S/hat.nif", "r"), ("B/cap.nif", "a")):
                z.writestr(name, text)
        for picked, differs in ((["Hat", "Cap"], True), ([], True), (["Cap"], False)):
            item, = self.scan({"9": {"S > Extras": {"picked": picked, "of": ["Flag", "Hat", "Cap"], "at": 1}}}).items
            self.assertEqual(item.differs, differs, picked)

    def test_the_record_is_there_for_the_last_mod_too(self):
        for n in range(3):
            self.styled(["a.esp", "hair.nif"], mod_id=20 + n, file_id=200 + n, name=f"Hair {n}")

        def slow(path, cache=None):
            time.sleep(0.05)            # (the first ones are done and counted by then)
            return installers.read(path, cache=cache)
        self.assertEqual(len(self.scan(reader=slow, workers=1).items), 3)

    def test_files_everybody_gets_say_nothing_about_an_option(self):
        # Extra's file comes with the mod itself: it isn't ticked because it is there
        data = xml("<requiredInstallFiles>" + folder("All") + "</requiredInstallFiles>" + steps(step("S", group(
            "Kind", "SelectExactlyOne", option("Plain", ""), option("Extra", folder("S"))))))
        plan, opt = self.add(9, 90, "Kinds", ["hair.nif"])
        with zipfile.ZipFile(self.downloads / opt.file_name, "w") as z:
            for name, text in (("fomod/ModuleConfig.xml", data), ("S/hair.nif", "r"), ("All/hair.nif", "a")):
                z.writestr(name, text)
        q, = self.scan().items[0].questions
        self.assertEqual((q.picked, q.known), ([0], False))
        answer = {"9": {"S > Kind": {"picked": ["Plain"], "of": ["Plain", "Extra"], "at": time.time() + 60}}}
        self.assertFalse(self.scan(answer).items[0].differs)

    def test_a_picture_out_of_the_archive(self):
        self.styled()
        item, = self.scan().items
        self.assertEqual(item.picture(item.questions[0].options[1]), b"fomod/Long.png")
        self.assertIsNone(item.picture(item.questions[0].options[0]))

    def test_stopped_or_gone(self):
        self.styled(["a.esp"])
        self.assertTrue(self.scan(cancel=N(is_set=lambda: True)).stopped)
        (self.downloads / self.jobs[0].option.file_name).unlink()
        report = self.scan()
        self.assertEqual((report.items, report.unread), ([], 1))


if __name__ == "__main__":
    unittest.main()
