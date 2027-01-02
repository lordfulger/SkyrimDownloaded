"""A mod's installer (FOMOD): reading it and choosing its options as MO2's installer would,
with the list and My setup in place of the clicks."""

import unittest

from skyrimdl import fomod
from skyrimdl.setup import Setup

HEAD = '<?xml version="1.0" encoding="UTF-8"?>\n<config xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'


def xml(body: str) -> bytes:
    return (HEAD + "<moduleName>Test</moduleName>" + body + "</config>").encode("utf-8")


def option(name, files="", kind="Optional", flags="", patterns=""):
    if patterns:
        descriptor = (f'<typeDescriptor><dependencyType><defaultType name="{kind}"/>'
                      f"<patterns>{patterns}</patterns></dependencyType></typeDescriptor>")
    else:
        descriptor = f'<typeDescriptor><type name="{kind}"/></typeDescriptor>'
    return (f'<plugin name="{name}"><description>d</description>'
            + (f"<files>{files}</files>" if files else "")
            + (f"<conditionFlags>{flags}</conditionFlags>" if flags else "") + descriptor + "</plugin>")


def group(name, kind, *options, order="Explicit"):
    return f'<group name="{name}" type="{kind}"><plugins order="{order}">{"".join(options)}</plugins></group>'


def step(name, *groups, visible=""):
    return (f'<installStep name="{name}">' + (f"<visible>{visible}</visible>" if visible else "")
            + f'<optionalFileGroups order="Explicit">{"".join(groups)}</optionalFileGroups></installStep>')


def steps(*some, order="Explicit"):
    return f'<installSteps order="{order}">{"".join(some)}</installSteps>'


def folder(source, destination=""):
    return f'<folder source="{source}" destination="{destination}"/>'


def file_dep(name, state="Active"):
    return f'<fileDependency file="{name}" state="{state}"/>'


def when(dependency, kind):
    return f'<pattern><dependencies>{dependency}</dependencies><type name="{kind}"/></pattern>'


KNOWN = [
    {"id": 100, "name": "Immersive Armors", "files": ["Hothtrooper44_ArmorCompilation.esp"]},
    {"id": 200, "name": "Unofficial Skyrim Special Edition Patch - USSEP", "files": ["Unofficial Skyrim Special Edition Patch.esp"]},
    {"id": 300, "name": "Lux", "files": ["Lux.esp", "Lux - Master plugin.esm"]},
    {"id": 400, "name": "Cloaks and Capes", "files": ["Cloaks&Capes.esp"]},
]


def choose(data, known=KNOWN, setup=None, state=None, own=0, **more):
    return fomod.choose(fomod.parse(data), file_state=state or (lambda name: "Missing"),
                        known=fomod.Known(known), setup=setup or Setup(), own_id=own, **more)


def picked(result):
    return {(p.group, name) for p in result.picks for name in p.picked}


def sources(result):
    return [f.source for f in result.files]


class ReadTests(unittest.TestCase):
    def test_required_files_and_steps(self):
        inst = fomod.parse(xml('<requiredInstallFiles><folder source="Core" destination=""/>'
                               '<file source="a.esp"/></requiredInstallFiles>'
                               + steps(step("One", group("G", "SelectAny", option("A", folder("A")))))))
        self.assertEqual([(f.source, f.destination, f.is_folder) for f in inst.required],
                         [("Core", "", True), ("a.esp", "a.esp", False)])     # no destination: the source
        self.assertEqual([(s.name, [g.name for g in s.groups]) for s in inst.steps], [("One", ["G"])])
        self.assertEqual(inst.steps[0].groups[0].options[0].files[0].seq, 3)   # counted in reading order

    def test_utf16_and_a_wrong_header(self):
        body = '<?xml version="1.0" encoding="utf-16"?><config><moduleName>X</moduleName></config>'
        self.assertEqual(fomod.parse(body.encode("utf-16")).steps, [])
        self.assertEqual(fomod.parse(body.encode("utf-8")).steps, [])          # says utf-16, is utf-8

    def test_not_an_installer_is_left_to_mo2(self):
        for data in (b"", b"not xml at all <", b"<other/>"):
            with self.assertRaises(fomod.Unsure):
                fomod.parse(data)
        with self.assertRaises(fomod.Unsure):       # MO2 refuses a group type it doesn't know
            fomod.parse(xml(steps(step("S", group("G", "SelectSome", option("A"))))))

    def test_an_entry_with_no_source_does_nothing(self):
        inst = fomod.parse(xml('<requiredInstallFiles><folder source="" destination=""/></requiredInstallFiles>'))
        self.assertEqual(inst.required, [])

    def test_options_are_sorted_by_name_unless_explicit(self):
        inst = fomod.parse(xml(steps(step("S", group("G", "SelectAny", option("B"), option("A"),
                                                     order="Ascending")))))
        self.assertEqual([o.name for o in inst.steps[0].groups[0].options], ["A", "B"])


class AnswerTests(unittest.TestCase):
    """What you chose yourself goes before everything the picker thinks."""
    DATA = xml(steps(step("S", group("Look", "SelectExactlyOne", option("Red", folder("r")), option("Blue", folder("b"))),
                          group("Patches", "SelectAny", option("Lux", folder("l")), option("Hat", folder("h"))))))

    def answer(self, data=None, **answers):
        return choose(data or self.DATA, answers={f"S > {where}": {"picked": picked, "of": of}
                                                  for where, (picked, of) in answers.items()})

    def test_your_answer_is_taken(self):
        self.assertEqual(len(choose(self.DATA).unsure), 1)                      # red or blue?
        result = self.answer(Look=(["Blue"], ["Red", "Blue"]), Patches=(["Hat"], ["Lux", "Hat"]))
        self.assertEqual(picked(result), {("Look", "Blue"), ("Patches", "Hat")})   # (not Lux, which is in the list)
        self.assertEqual(result.unsure, [])
        self.assertEqual({(p.reason, p.certain) for p in result.picks}, {(fomod.YOURS, True)})

    def test_nothing_is_an_answer_too(self):
        self.assertEqual(picked(self.answer(Patches=([], ["Lux", "Hat"]))), {("Look", "Red")})
        # ...to the same question, not to another one of that name
        self.assertIn(("Patches", "Lux"), picked(self.answer(Patches=([], ["A", "B"]))))

    def test_an_answer_that_no_longer_fits_is_left_out(self):
        for look in (["Green"], [], ["Red", "Blue"]):
            self.assertEqual(len(self.answer(Look=(look, ["Red", "Blue"])).unsure), 1, look)
        data = xml(steps(step("S", group("Look", "SelectExactlyOne", option("Red", folder("r")),
                                         option("Blue", folder("b"), kind="NotUsable"), option("Pink", folder("p"))))))
        self.assertNotIn(("Look", "Blue"), picked(self.answer(data, Look=(["Blue"], ["Red", "Blue"]))))

    def test_what_the_installer_requires_stays(self):
        data = xml(steps(step("S", group("Patches", "SelectAny", option("Base", folder("l"), kind="Required"),
                                         option("Hat", folder("h"))))))
        self.assertEqual(picked(self.answer(data, Patches=([], ["Base", "Hat"]))), {("Patches", "Base")})

    def test_two_groups_of_one_name_are_two_questions(self):
        g = group("Look", "SelectExactlyOne", option("Red", folder("r")), option("Blue", folder("b")))
        result = self.answer(xml(steps(step("S", g, g))), Look=(["Blue"], ["Red", "Blue"]))
        self.assertEqual([p.picked for p in result.picks], [["Blue"], ["Red"]])
        self.assertEqual([p.where for p in result.picks], ["S > Look", "S > Look (2)"])

    def test_the_author_s_words_and_picture(self):
        data = xml(steps(step("S", group("G", "SelectAny",
                                         '<plugin name="A"><description>\n Long\nhair </description><image path="fomod\\a.png"/>'
                                         '<typeDescriptor><type name="Optional"/></typeDescriptor></plugin>'))))
        a, = fomod.parse(data).steps[0].groups[0].options
        self.assertEqual((a.about, a.image), ("Long\nhair", "fomod\\a.png"))


class ReadAndUnderstoodTests(unittest.TestCase):
    """A notice to tick before the installer shows its real choices (JK's Windhelm Outskirts Patch Collection)."""

    def notice(self, name, kind="SelectAny", *more):
        return xml(steps(
            step("Notice", group("Warning notice", kind, option(name, flags='<flag name="ok">On</flag>'), *more)),
            step("Patches", group("Patches", "SelectAny", option("Lux", folder("lux")), option("Embers XD", folder("e"))),
                 visible='<flagDependency flag="ok" value="On"/>')))

    def test_it_is_ticked_and_the_patches_follow(self):
        for name in ("I'VE READ AND UNDERSTAND", "I have read and understood", "I\u2019ve read this", "I understand",
                     "I agree", "I accept the terms", "Yes, I have read the description"):
            self.assertIn(("Patches", "Lux"), picked(choose(self.notice(name))), name)

    def test_also_when_it_is_one_or_none(self):
        self.assertIn(("Patches", "Lux"), picked(choose(self.notice("I have read this", "SelectAtMostOne", option("No")))))

    def test_not_what_only_sounds_like_it(self):
        for name in ("I want red hair", "Readme", "Understand the Dragon Language", "I read the description and want no patches"):
            self.assertEqual(sources(choose(self.notice(name))), [], name)


class AuthorDefaultTests(unittest.TestCase):
    """With nothing known and no answers: what MO2's window would have ticked."""

    def test_pick_one_takes_the_recommended_one_else_the_first(self):
        result = choose(xml(steps(step("S",
                                       group("Size", "SelectExactlyOne", option("Small", folder("s")),
                                             option("Large", folder("l"), kind="Recommended")),
                                       group("Colour", "SelectExactlyOne", option("Red", folder("r")),
                                             option("Blue", folder("b")))))), known=[])
        self.assertEqual(picked(result), {("Size", "Large"), ("Colour", "Red")})
        self.assertEqual(sources(result), ["l", "r"])

    def test_pick_any_takes_required_and_recommended(self):
        result = choose(xml(steps(step("S", group("Extras", "SelectAny",
                                                  option("Must", folder("m"), kind="Required"),
                                                  option("Nice", folder("n"), kind="Recommended"),
                                                  option("Maybe", folder("x")),
                                                  option("Never", folder("z"), kind="NotUsable"))))), known=[])
        self.assertEqual(picked(result), {("Extras", "Must"), ("Extras", "Nice")})

    def test_at_most_one_may_be_none_and_all_takes_all(self):
        result = choose(xml(steps(step("S",
                                       group("Maybe", "SelectAtMostOne", option("A", folder("a")),
                                             option("B", folder("b"))),
                                       group("Every", "SelectAll", option("C", folder("c")),
                                             option("D", folder("d")))))), known=[])
        self.assertEqual(picked(result), {("Every", "C"), ("Every", "D")})

    def test_a_group_of_one_that_must_be_picked_is_picked(self):
        result = choose(xml(steps(step("S", group("Only", "SelectExactlyOne", option("It", folder("i")))))),
                        known=[])
        self.assertEqual(picked(result), {("Only", "It")})

    def test_a_must_pick_group_with_nothing_usable_is_left_to_mo2(self):
        with self.assertRaises(fomod.Unsure):
            choose(xml(steps(step("S", group("G", "SelectExactlyOne", option("A", kind="NotUsable"),
                                             option("B", kind="NotUsable"))))), known=[])


class ConditionTests(unittest.TestCase):
    def test_flags_from_an_earlier_step_show_or_hide_a_later_one(self):
        flag = '<flag name="body">cbbe</flag>'
        data = xml(steps(
            step("Body", group("Body", "SelectExactlyOne", option("CBBE", flags=flag),
                               option("UNP", flags='<flag name="body">unp</flag>'))),
            step("CBBE things", group("C", "SelectAny", option("Extra", folder("c"), kind="Recommended")),
                 visible='<flagDependency flag="body" value="cbbe"/>'),
            step("UNP things", group("U", "SelectAny", option("Extra", folder("u"), kind="Recommended")),
                 visible='<flagDependency flag="body" value="unp"/>')))
        self.assertEqual(sources(choose(data, known=[])), ["c"])
        self.assertEqual(sources(choose(data, known=[], setup=Setup(female_body="unp"))), ["u"])

    def test_files_installed_by_condition(self):
        data = xml(steps(step("S", group("G", "SelectExactlyOne",
                                         option("On", flags='<flag name="x">1</flag>', kind="Recommended"),
                                         option("Off"))))
                   + '<conditionalFileInstalls><patterns>'
                     '<pattern><dependencies operator="And"><flagDependency flag="x" value="1"/></dependencies>'
                     f'<files>{folder("with")}</files></pattern>'
                     '<pattern><dependencies><flagDependency flag="x" value=""/></dependencies>'
                     f'<files>{folder("without")}</files></pattern>'
                     '</patterns></conditionalFileInstalls>')
        self.assertEqual(sources(choose(data, known=[])), ["with"])

    def test_or_and_nested_conditions(self):
        dep = ('<dependencies operator="Or">' + file_dep("A.esp") +
               '<dependencies operator="And">' + file_dep("B.esp") + file_dep("C.esp", "Missing") +
               "</dependencies></dependencies>")
        data = xml(steps(step("S", group("G", "SelectAny", option("P", folder("p"),
                                                               patterns=f'<pattern>{dep}<type name="Recommended"/></pattern>')))))
        have = lambda *names: (lambda n: "Active" if n in names else "Missing")
        self.assertEqual(sources(choose(data, known=[], state=have("B.esp"))), ["p"])
        self.assertEqual(sources(choose(data, known=[], state=have("B.esp", "C.esp"))), [])
        self.assertEqual(sources(choose(data, known=[], state=have("A.esp", "C.esp"))), ["p"])

    def test_files_go_by_priority_then_by_reading_order(self):
        data = xml('<requiredInstallFiles><folder source="late" destination="" priority="5"/>'
                   '<folder source="core" destination=""/></requiredInstallFiles>'
                   + steps(step("S", group("G", "SelectAll", option("A", folder("a"))))))
        self.assertEqual(sources(choose(data, known=[])), ["core", "a", "late"])

    def test_a_game_version_it_cant_check_is_left_to_mo2(self):
        data = xml('<moduleDependencies><gameDependency version="1.6.0"/></moduleDependencies>')
        with self.assertRaises(fomod.Unsure):
            choose(data, known=[])
        self.assertEqual(sources(choose(data, known=[], versions={"game": "1.6.1170.0"})), [])
        with self.assertRaises(fomod.Unsure):       # MO2 refuses to install it at all
            choose(data, known=[], versions={"game": "1.5.97.0"})

    def test_a_page_that_isnt_shown_installs_nothing_even_when_it_comes_first(self):
        # MO2's own window slips here (a hidden first page throws its bookkeeping off by one and
        # that page's pre-ticked options get installed); what the installer means is done instead.
        data = xml(steps(
            step("Hidden", group("G", "SelectExactlyOne", option("Only", folder("A"))),
                 visible='<flagDependency flag="never" value="set"/>'),
            step("Shown", group("G", "SelectAny", option("B", folder("B"), kind="Recommended")))))
        self.assertEqual(sources(choose(data)), ["B"])


class ListTests(unittest.TestCase):
    """The request: tick what goes with the mods in the list, installed yet or not."""

    PATCHES = xml(steps(step("Patches", group("Compatibility patches", "SelectAny",
                                               option("Immersive Armors", folder("ia"),
                                                      patterns=when(file_dep("Hothtrooper44_ArmorCompilation.esp"),
                                                                    "Recommended")),
                                               option("Some Other Mod", folder("other"),
                                                      patterns=when(file_dep("Other.esp"), "Recommended"))))))

    def test_a_patch_is_ticked_when_the_list_has_the_plugin_it_asks_for(self):
        self.assertEqual(sources(choose(self.PATCHES, known=[])), [])         # what MO2 does today
        result = choose(self.PATCHES)
        self.assertEqual(sources(result), ["ia"])
        self.assertTrue(result.picks[0].certain)
        self.assertIn("in your list", result.picks[0].reason.replace("goes with mods", "goes with a mod"))
        self.assertEqual(result.patches, 1)

    def test_a_mod_whose_files_arent_known_goes_by_its_name(self):
        # Nexus shows no file list for some downloads, and reading a long list's can run out
        # of time: such a mod of the list is known by name only. ("Keyword Patch Collection".)
        data = xml(steps(step("Modded KID Patches", group(
            "Mod Patches", "SelectAny",
            option("Animated Armoury", folder("aa"), patterns=when(file_dep("NewArmoury.esp"), "Recommended")),
            option("Brewer", folder("brewer"), patterns=when(file_dep("Brewer.esp"), "Recommended")),
            option("Footprints", folder("fp"), patterns=when(file_dep("Footprints.esp"), "Recommended")),
            option("Footprints - Heels Addon", folder("heels"),
                   patterns=when(file_dep("footprints-heelsAddon.esp"), "Recommended")),
            option("Keyword Compatibility Framework", folder("kcf"),
                   patterns=when(file_dep("kcf.esm"), "Recommended")),
            option("SunHelm", folder("sunhelm"), patterns=when(file_dep("SunHelmSurvival.esp"), "Recommended"))))))
        listed = [{"id": 1, "name": "Animated Armoury - New Weapons with animations SSE Version", "files": [],
                   "blind": True},
                  {"id": 2, "name": "Footprints", "files": [], "blind": True},
                  {"id": 3, "name": "Keyword Compatibility Framework", "files": ["kcf-extra.dll"], "blind": True},
                  {"id": 4, "name": "Wordkeys", "files": [], "blind": True},
                  {"id": 5, "name": "Brewer", "files": []}]         # textures only, and known to be
        result = choose(data, known=listed)
        self.assertEqual(sources(result), ["aa", "fp", "kcf"])
        self.assertEqual(result.patches, 3)
        self.assertIn("in your list", result.picks[0].reason)
        # A mod whose files are known says itself which plugins it brings: the name adds nothing.
        listed[1] = {"id": 2, "name": "Footprints", "files": ["Footprints.esp"]}
        listed[2] = {"id": 3, "name": "Keyword Compatibility Framework", "files": ["SomethingElse.esp"]}
        self.assertEqual(sources(choose(data, known=listed)), ["aa", "fp"])

    def test_keyword_patch_collection_as_it_really_is(self):
        # The installer of Nexus mod 92529 (names, groups, conditions as in its ModuleConfig.xml),
        # and what a 3,751-file list has of it, read from the downloaded archives.
        def patch(name, plugin, source):
            return option(name, f'<file source="Patch\\{source}" destination="{source}"/>',
                          patterns=when(file_dep(plugin), "Recommended"))

        def rapier(name, plugin, source):
            both = ('<dependencies operator="And">' + file_dep("Fishing Rods are Rapiers.esp") + file_dep(plugin)
                    + "</dependencies>")
            return option(name, f'<file source="Optional\\{source}" destination="{source}"/>',
                          patterns=f'<pattern>{both}<type name="Recommended"/></pattern>')
        data = xml(steps(
            step("Modded KID Patches",
                 group("Info", "SelectExactlyOne", option("Info")),
                 group("Mod Patches", "SelectAny",
                       patch("Animated Armoury", "NewArmoury.esp", "AA.ini"),
                       option("Auto Bound Weapon (no auto-detect)", '<file source="Patch\\ABW.ini" destination="ABW.ini"/>'),
                       patch("Automatic Animations", "AutomaticAnimations.esp", "AutoAnim.ini"),
                       patch("Brewer", "Brewer.esp", "Brewer.ini"),
                       patch("Cooking Categories Improvement", "NeaterCookingCategories.esp", "Cooking.ini"),
                       patch("Footprints", "Footprints.esp", "Footprints.ini"),
                       patch("Footprints - Heels Addon", "footprints-heelsAddon.esp", "Heels.ini"),
                       patch("Keyword Compatibility Framework", "kcf.esm", "KCF.ini"),
                       patch("Keywords Fixed", "KeywordsFixed.esp", "KF.ini"),
                       patch("SunHelm", "SunHelmSurvival.esp", "SunHelm.ini"),
                       patch("Weapon Keyword Unification Project", "wkup.esm", "WKUP.ini")),
                 group("Mod Patches (NSFW)", "SelectAny",
                       patch("Flower Girls", "FlowerGirls SE.esm", "FG.ini"),
                       patch("SLab", "SexLab.esm", "SL.ini"))),
            step("Optional Modded KID Tweaks",
                 group("Info", "SelectAll", option("Info")),
                 group("Elden Catalyst", "SelectAtMostOne",
                       option("Bound Weapons", '<file source="Optional\\Elden.ini" destination="Elden.ini"/>')),
                 group("Fishing Rods count as Rapiers", "SelectAny",
                       rapier("OCF Keyword", "OCF.esp", "OCF-Rapier.ini"),
                       rapier("Animated Armoury Keyword", "NewArmoury.esp", "AA-Rapier.ini"),
                       rapier("Keyword Compatibility Framework Keyword", "kcf.esm", "KCF-Rapier.ini")))))
        listed = [
            {"id": 15394, "name": "Animated Armoury - New Weapons with animations SSE Version",
             "files": ["NewArmoury.esp"]},
            {"id": 3808, "name": "Footprints", "files": ["Footprints.bsa", "Footprints.esp"]},
            {"id": 54924, "name": "SPID for Footprints", "files": ["Footprints.esp"]},
            {"id": 79564, "name": "Keyword Compatibility Framework", "files": ["kcf.esm"]},
            {"id": 81469, "name": "Object Categorization Framework", "files": ["OCF.esp"]},
            {"id": 92529, "name": "Keyword Patch Collection", "files": ["OCF-Patch_CACO.esp"]},
            {"id": 1, "name": "Sensual Needs for Flower Girls or SexLab or Ostim", "files": ["SensualNeeds.esp"]},
            {"id": 2, "name": "Realistic PBR Footprints", "files": []},
        ]
        result = choose(data, known=listed, own=92529)
        self.assertEqual(sources(result), ["Patch\\AA.ini", "Patch\\Footprints.ini", "Patch\\KCF.ini"])
        self.assertEqual(result.patches, 3)
        self.assertEqual(result.unsure, [])
        # 1.20 and 1.21 knew no file of any mod (Nexus's lists of them had gone): nothing was ticked.
        self.assertEqual(sources(choose(data, known=[dict(mod, files=[]) for mod in listed], own=92529)), [])
        # Not downloaded yet, so known by name only: the three named exactly after a mod of the list.
        result = choose(data, known=[dict(mod, files=[], blind=True) for mod in listed], own=92529)
        self.assertEqual(sources(result), ["Patch\\AA.ini", "Patch\\Footprints.ini", "Patch\\KCF.ini"])

    def test_a_name_alone_isnt_enough_where_two_mods_are_asked_for(self):
        both = '<dependencies operator="And">' + file_dep("Other.esp") + file_dep("Lux.esp") + "</dependencies>"
        data = xml(steps(step("S", group("Patches", "SelectAny", option(
            "Footprints", folder("p"), patterns=f'<pattern>{both}<type name="Recommended"/></pattern>')))))
        blind = [{"id": 2, "name": "Footprints", "files": [], "blind": True}]
        self.assertEqual(sources(choose(data, known=blind)), [])

    def test_installed_plugins_count_as_they_do_in_mo2(self):
        result = choose(self.PATCHES, known=[], state=lambda n: "Active" if n == "Other.esp" else "Missing")
        self.assertEqual(sources(result), ["other"])

    def test_a_plugin_named_with_another_letter_case_or_a_folder(self):
        data = xml(steps(step("S", group("G", "SelectAny", option("P", folder("p"), patterns=when(
            file_dep("data\\\\LUX.ESP"), "Recommended"))))))
        self.assertEqual(sources(choose(data)), ["p"])

    def test_missing_means_not_in_the_list_either(self):
        data = xml(steps(step("S", group("Version", "SelectExactlyOne",
                                         option("Without Lux", folder("plain"),
                                                patterns=when(file_dep("Lux.esp", "Missing"), "Recommended")),
                                         option("For Lux", folder("lux"),
                                                patterns=when(file_dep("Lux.esp"), "Recommended"))))))
        self.assertEqual(sources(choose(data)), ["lux"])
        self.assertEqual(sources(choose(data, known=[])), ["plain"])

    def test_one_of_several_goes_by_the_plugin_that_is_there(self):
        # (From a real installer: a patch for one of two door-knocking mods, or none.)
        data = xml(steps(step("Patches", group("Door Knocking", "SelectExactlyOne",
                                               option("Simply Knock", folder("simply"),
                                                      patterns=when(file_dep("SimplyKnock.esp"), "Recommended")),
                                               option("Simpler Knock", folder("simpler"),
                                                      patterns=when(file_dep("SimplerKnock.esp"), "Recommended")),
                                               option("None", patterns=when(
                                                   file_dep("SimplyKnock.esp") + file_dep("SimplerKnock.esp"),
                                                   "Optional"), kind="Recommended")))))
        nothing = choose(data, known=[])
        self.assertEqual((sources(nothing), nothing.unsure), ([], []))
        installed = choose(data, known=[], state=lambda n: "Active" if n == "SimplerKnock.esp" else "Missing")
        self.assertEqual((sources(installed), installed.unsure), (["simpler"], []))
        listed = choose(data, known=[{"id": 7, "name": "Simply Knock SE", "files": ["SimplyKnock.esp"]}])
        self.assertEqual((sources(listed), listed.unsure, listed.patches), (["simply"], [], 1))

    def test_a_file_that_must_be_missing_is_no_sign_of_a_mod(self):
        # (From a real installer: "nothing could be detected" is ticked when a file reads as missing.)
        data = xml(steps(step("S", group("Which do you use?", "SelectExactlyOne",
                                         option("Choose below", patterns=when(file_dep("Nope.bsa", "Missing"),
                                                                              "Recommended")),
                                         option("Community Shaders", folder("cs"),
                                                patterns=when(file_dep("SKSE\\Plugins\\CommunityShaders.dll"),
                                                              "Recommended"))))))
        self.assertEqual(sources(choose(data, known=[])), [])
        shaders = [{"id": 9, "name": "Community Shaders", "files": ["SKSE/Plugins/CommunityShaders.dll"]}]
        self.assertEqual(sources(choose(data, known=shaders)), ["cs"])

    def test_a_patch_named_after_a_mod_in_the_list_is_ticked(self):
        data = xml(steps(step("Patches", group("Patches", "SelectAny",
                                               option("Immersive Armors Patch", folder("ia")),
                                               option("USSEP patch", folder("ussep")),
                                               option("Cloaks and Capes", folder("cc")),
                                               option("Frostfall Patch", folder("frost"))))))
        result = choose(data)
        self.assertEqual(sources(result), ["ia", "ussep", "cc"])
        self.assertEqual(result.patches, 3)

    def test_a_patch_for_two_mods_needs_both(self):
        data = xml(steps(step("Patches", group("Patches", "SelectAny",
                                               option("Immersive Armors + USSEP", folder("both")),
                                               option("Immersive Armors + Frostfall", folder("half"))))))
        result = choose(data)
        self.assertEqual(sources(result), ["both"])
        self.assertTrue(any("Immersive Armors + Frostfall" in note for note in result.unsure), result.unsure)

    def test_a_mod_s_own_name_is_no_reason(self):
        data = xml(steps(step("Options", group("Extras", "SelectAny", option("Immersive Armors extras",
                                                                              folder("x"))))))
        self.assertEqual(sources(choose(data, own=100)), [])
        self.assertEqual(sources(choose(data, own=999)), ["x"])

    def test_without_a_mod_is_not_for_it(self):
        data = xml(steps(step("S", group("USSEP", "SelectExactlyOne",
                                         option("No USSEP", folder("no")),
                                         option("With USSEP", folder("yes"))))))
        self.assertEqual(sources(choose(data)), ["yes"])
        self.assertEqual(sources(choose(data, known=[])), ["no"])                 # the author's default

    def test_the_game_s_own_names_are_no_mod(self):
        known = KNOWN + [{"id": 5, "name": "Skyrim - Extended Cut", "files": ["Update.esm"]},
                         {"id": 6, "name": "Immersive", "files": []}]
        data = xml(steps(step("Patches", group("Patches", "SelectAny",
                                               option("Skyrim Immersive Creatures Patch", folder("sic")),
                                               option("Dawnguard", folder("dg"))))))
        self.assertEqual(sources(choose(data, known=known)), [])

    def test_a_short_name_only_counts_among_patches(self):
        lux = xml(steps(step("Look", group("Glow", "SelectAny", option("Lux", folder("glow"))))))
        self.assertEqual(sources(choose(lux)), [])
        patch = xml(steps(step("Look", group("Patches", "SelectAny", option("Lux", folder("glow"))))))
        self.assertEqual(sources(choose(patch)), ["glow"])

    def test_patching_switched_off_in_my_setup_keeps_the_author_s_ticks(self):
        result = choose(self.PATCHES, setup=Setup(tick_patches=False))
        self.assertEqual(sources(result), [])


class GameVersionTests(unittest.TestCase):
    """An option named for a game version goes by the game you have, whatever else it names."""

    AE = {"game": "1.6.1170.0"}
    SE = {"game": "1.5.97.0"}

    def one(self, *names, kind="SelectExactlyOne", versions=AE, **more):
        data = xml(steps(step("S", group("Options", kind, *(
            option(name, folder(f"o{i}")) for i, name in enumerate(names))))))
        return choose(data, versions=versions, **more)

    def test_an_option_for_another_version_isnt_ticked_for_a_mod_it_names(self):
        # Skyrim Landscape and Water Fixes, as it really is
        names = ("Parallax SLaWF meshes", "v1.5.97 .esm-s and USSEP")
        self.assertEqual(sources(self.one(*names, kind="SelectAny")), [])
        self.assertEqual(sources(self.one(*names, kind="SelectAny", versions=self.SE)), ["o1"])
        self.assertEqual(sources(self.one(*names, kind="SelectAny", versions={})), ["o1"])     # can't say

    def test_one_of_several_versions_is_the_one_for_your_game(self):
        names = ("SE (1.5.97)", "AE 1.6.640", "AE 1.6.1130+")
        self.assertEqual(sources(self.one(*names)), ["o2"])
        self.assertEqual(self.one(*names).unsure, [])
        self.assertEqual(sources(self.one(*names, versions=self.SE)), ["o0"])
        self.assertEqual(sources(self.one("Skyrim SE", "Skyrim AE", versions=self.SE)), ["o0"])
        self.assertEqual(sources(self.one("Skyrim SE", "Skyrim AE")), ["o1"])
        self.assertEqual(sources(self.one("None", "1.5.97", "1.6.1170")), ["o2"])
        self.assertEqual(sources(self.one("Skyrim VR", "SE and AE")), ["o1"])

    def test_any_of_several_versions_ticks_yours(self):
        self.assertEqual(sources(self.one("1.5.97", "1.6.1170", "Extras", kind="SelectAny")), ["o1"])
        self.assertEqual(sources(self.one("1.5.97", "1.6.1170", kind="SelectAtLeastOne")), ["o1"])

    def test_when_none_is_for_your_version_it_says_so(self):
        result = self.one("1.5.97", "1.6.640")
        self.assertEqual(sources(result), ["o0"])                       # the author's default
        self.assertIn("none of them is for your game version (1.6.1170)", result.unsure[0])

    def test_creation_club_content_isnt_a_game_version(self):
        known = KNOWN + [{"id": 7, "name": "Anniversary Armory", "files": ["AnnArm.esp"]}]
        self.assertEqual(sources(self.one("Anniversary Armory AE patch", "Other", kind="SelectAny", known=known,
                                          versions=self.SE)), ["o0"])

    def test_what_the_author_requires_stays(self):
        data = xml(steps(step("S", group("Options", "SelectAny",
                                         option("Core (1.5.97)", folder("core"), kind="Required")))))
        self.assertEqual(sources(choose(data, versions=self.AE)), ["core"])


class NothingPickedTests(unittest.TestCase):
    """You picked the file, so an installer that would leave nothing of it gets its first choice."""

    def test_one_of_a_group_that_may_be_left_empty(self):
        # Left Hand Ring Icon for SkyUI SE, as it really is
        no_skyui = when(f'<dependencies operator="Or">{file_dep("SkyUI_SE.esp", "Inactive")}'
                        f'{file_dep("SkyUI_SE.esp", "Missing")}</dependencies>', "NotUsable")
        data = xml(steps(step("", group("", "SelectAtMostOne", option("Icon", folder("a"), patterns=no_skyui),
                                        option("Icon and Sort", folder("b"), patterns=no_skyui)))))
        active = {"state": lambda name: "Active"}
        self.assertEqual(sources(choose(data, **active)), [])
        result = choose(data, something=True, **active)
        self.assertEqual(sources(result), ["a"])
        self.assertEqual(len(result.unsure), 1)
        self.assertEqual(sources(choose(data, something=True)), [])             # no SkyUI: none can be used

    def test_not_one_for_a_mod_you_dont_have_or_another_version(self):
        data = xml(steps(step("", group("Patches", "SelectAtMostOne", option("No USSEP", folder("a")),
                                        option("1.5.97", folder("b"))))))
        self.assertEqual(sources(choose(data, something=True, versions={"game": "1.6.1170"})), [])

    def test_only_the_first_such_group_and_only_when_nothing_else_is_installed(self):
        both = [group(g, "SelectAtMostOne", option(g + "1", folder(g + "1")), option(g + "2", folder(g + "2")))
                for g in ("x", "y")]
        self.assertEqual(sources(choose(xml(steps(step("", *both))), something=True)), ["x1"])


class ShortNameTests(unittest.TestCase):
    """The short names a mod goes by - not those of the mods its title says it is for."""

    def ticked(self, title, name):
        data = xml(steps(step("S", group("Patches", "SelectAny", option(name, folder("x"))))))
        return sources(choose(data, known=[{"id": 1, "name": title, "files": []}])) == ["x"]

    def test_a_mod_for_others_isnt_those_others(self):
        for title in ("DynDOLOD TexGen Fixes (Beyond Reach-Gray Cowl-Summerset Isle-Extended Cut-ELFX)",
                      "Rudy ENB SE for Obsidian Weathers - LUX - ELFX", "Better Lanterns for ELFX"):
            self.assertFalse(self.ticked(title, "ELFX Exteriors"), title)

    def test_a_mod_s_own_short_name_counts(self):
        for title in ("ELFX - Exteriors", "Enhanced Lights and FX (ELFX)", "Enhanced Lights and FX - ELFX",
                      "Enhanced Lights and FX - ELFX SE", "ELFX Shadows"):
            self.assertTrue(self.ticked(title, "ELFX Patch"), title)


class PluginKindTests(unittest.TestCase):
    NAV = ("Navigator (ESL version)", "Navigator (ESPFE version)")

    def pick(self, *files):
        data = xml(steps(step("S", group("Patches - Navigator", "SelectAtMostOne", option(self.NAV[0], folder("esl")),
                                         option(self.NAV[1], folder("esp"))))))
        return choose(data, known=[{"id": 1, "name": "Navigator - Navmesh Fixes", "files": list(files)}])

    def test_the_patch_is_for_the_plugin_the_list_has(self):
        for name, source in (("Navigator-NavFixes.esl", "esl"), ("Navigator-NavFixes.esp", "esp")):
            result = self.pick(name)
            self.assertEqual((sources(result), result.unsure), ([source], []))
        self.assertTrue(self.pick("Navigator-NavFixes.esl", "Navigator-NavFixes.esp").unsure)   # both: can't tell


class SetupTests(unittest.TestCase):
    BODY = xml(steps(step("Body", group("Body type", "SelectExactlyOne",
                                        option("Vanilla", folder("vanilla")),
                                        option("CBBE", folder("cbbe")),
                                        option("CBBE 3BA", folder("3ba")),
                                        option("BHUNP", folder("bhunp"))),
                          group("Textures", "SelectExactlyOne",
                                option("4K", folder("4k")), option("2K", folder("2k")), option("1K", folder("1k"))))))

    def test_my_setup_answers_pick(self):
        result = choose(self.BODY, known=[], setup=Setup(female_body="3ba", texture="2K"))
        self.assertEqual(sources(result), ["3ba", "2k"])
        self.assertEqual(result.unsure, [])

    def test_no_answer_is_the_author_s_default_and_said_so(self):
        result = choose(self.BODY, known=[])
        self.assertEqual(sources(result), ["vanilla", "4k"])
        self.assertEqual(len(result.unsure), 2)

    def test_a_tick_box_that_fits_an_answer_is_ticked(self):
        data = xml(steps(step("S", group("Extras", "SelectAny", option("ENB Light", folder("enb")),
                                         option("Community Shaders", folder("cs")),
                                         option("Readme", folder("doc"))))))
        self.assertEqual(sources(choose(data, known=[], setup=Setup(post="enb"))), ["enb"])
        self.assertEqual(sources(choose(data, known=[])), [])


class LayOutTests(unittest.TestCase):
    FILES = ["fomod/ModuleConfig.xml", "Core/a.esp", "Core/textures/x.dds", "Core/textures/sub/y.dds",
             "Opt/textures/x.dds", "loose.txt"]

    def item(self, source, destination, is_folder=True, priority=0, seq=0):
        return fomod.FileItem(source, destination, priority, is_folder, seq)

    def test_folders_and_files_land_where_mo2_would_put_them(self):
        placed, missing = fomod.lay_out([self.item("Core", ""), self.item("loose.txt", "docs/", False),
                                         self.item("loose.txt", "readme.txt", False),
                                         self.item("Opt\\textures", "textures\\")], self.FILES)
        self.assertEqual(missing, [])
        self.assertEqual(placed, {"a.esp": ("a.esp", "Core/a.esp"),
                                  "textures/x.dds": ("textures/x.dds", "Opt/textures/x.dds"),   # the later one
                                  "textures/sub/y.dds": ("textures/sub/y.dds", "Core/textures/sub/y.dds"),
                                  "docs/loose.txt": ("docs/loose.txt", "loose.txt"),
                                  "readme.txt": ("readme.txt", "loose.txt")})

    def test_any_letter_case_and_a_folder_around_everything(self):
        files = ["My Mod/" + f for f in self.FILES]
        placed, missing = fomod.lay_out([self.item("CORE\\Textures", "Textures")], files, base="My Mod")
        self.assertEqual(sorted(placed), ["textures/sub/y.dds", "textures/x.dds"])
        self.assertEqual(placed["textures/x.dds"], ("Textures/x.dds", "My Mod/Core/textures/x.dds"))

    def test_what_isnt_in_the_archive_is_reported(self):
        placed, missing = fomod.lay_out([self.item("Nope", ""), self.item("gone.esp", "", False)], self.FILES)
        self.assertEqual((placed, missing), ({}, ["Nope", "gone.esp"]))

    def test_an_empty_folder_is_there(self):
        placed, missing = fomod.lay_out([self.item("Empty", "")], self.FILES, folders=["Empty"])
        self.assertEqual((placed, missing), ({}, []))


if __name__ == "__main__":
    unittest.main()
