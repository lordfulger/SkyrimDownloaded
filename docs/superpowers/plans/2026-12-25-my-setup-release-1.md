# My setup, release 1 (Nexus file picks) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The user answers one questionnaire ("My setup"); the app recognises what each file on a mod's Files tab is and picks files from those answers without stopping, listing what it couldn't tell under "Check these".

**Architecture:** Two new pure modules with no imports from the rest of the app (so release 2 can embed them in the MO2 add-on): `skyrimdl/setup.py` (the answers and the recognition table) and `skyrimdl/decide.py` (the decision rules over generic options). `selection.choose` calls them when the target carries a setup; `ModPlan` records who made each pick and why it's uncertain. The Auto-pick window is replaced by a My setup window.

**Tech Stack:** Python 3.10+ standard library, Tk/ttk, `unittest` (`python -m unittest discover -s tests -t .`). GUI checks: `xvfb-run -a python3.12 <script>` (only `python3.12` has tkinter here).

**Spec:** `docs/superpowers/specs/2026-12-25-my-setup-automation-design.md` (sections 1-4; sections 5-6 are releases 2 and 3).

## Global Constraints

- Standard library only. No archive libraries; the app never unpacks mod archives.
- No extra Nexus request per mod: recognition uses only what a lookup already fetched.
- `setup.py` and `decide.py` import nothing from `skyrimdl` and only `re`, `dataclasses`, `typing` from the standard library.
- Every question has a "No preference" answer, stored as `""`, meaning "use the mod's default, don't stop".
- Hand-made choices always win: list rules (`| file=`, `| match=`, `| main`, `| all`, `| primary`, `| skip`) and picks with `picked_by == "hand"` are never changed by My setup.
- Three methods (spec section 0), stored as `Settings.method`: `"manual"`, `"assisted"` (default) or `"automatic"`. Manual: `GameTarget.setup` is `None` and `smart` is off (the original behaviour). Assisted: setup with `when_unsure="ask"`. Automatic: setup with `when_unsure="default"`. `when_unsure` is set from the method, never asked.
- In Automatic a run never waits for a choice: uncertain picks take the author's default and get a `check` reason.
- A mod whose main files are all for another game version is left out and listed, never installed on a guess.
- Tk is only touched on the main thread; background work reports through `self.events`.
- User-facing text says "requires" (not "needs"), and plain words: no "facet", "heuristic", "FOMOD" without "installer".
- Version becomes `1.18.0` in `skyrimdl/__init__.py` and `pyproject.toml`.

## Review Focus

1. **A file that names two values of one kind** ("CBBE and UNP textures", "ENB / non-ENB"): it fits either answer and must not be ruled out. Test in Task 2.
2. **Short names that are also ordinary words or other mods** ("SOS" in "Sounds of Skyrim", "CS" in a mod's initials, "Lite" inside "Elite", "UNP" inside "unpacked"): must not be recognised. Test in Task 1.
3. **Everything ruled out, or nothing recognised**: the mod still gets the author's default and a `check` reason; never zero files without a reason. Test in Task 2 and Task 3.
4. **Old saved data**: a session file or settings file written by 1.17 (no `picked_by`, no `setup`) loads; a setup with unknown keys or values from a newer version loads with those ignored. Test in Task 3 and Task 4.
5. **3,000 mods**: applying a changed setup to 3,000 looked-up mods takes under 3 seconds and the window stays usable. Test in Task 3.

---

### Task 1: Answers and recognition (`setup.py`)

**Files:**
- Create: `skyrimdl/setup.py`
- Create: `tests/data/files_sample.json` (real Files-tab names; see Step 1)
- Test: `tests/test_setup.py`

**Interfaces:**
- Produces:
  - `@dataclass class Setup` with these fields and defaults, all `str` unless noted: `cc_content=""` ("all" | "free" | "none"), `aspect=""` ("16:9" | "16:10" | "21:9" | "32:9"), `fps=""` ("60" | "high"), `texture=""` ("1K" | "2K" | "4K" | "8K"), `body_texture=""`, `quality=""` ("performance" | "quality"), `female_body=""` ("vanilla" | "cbbe" | "3ba" | "bhunp" | "unp"), `male_body=""` ("vanilla" | "himbo" | "sos"), `physics=""` ("none" | "cbpc" | "smp" | "both"), `bodyslide=""` ("yes" | "no"), `nudity=""` ("never" | "allowed"), `post=""` ("enb" | "cs" | "none"), `parallax=""` ("yes" | "no"), `complex_material=""`, `pbr=""`, `esl="yes"`, `archive="packed"` ("packed" | "loose" | ""), `language="english"`, `controls=""` ("keyboard" | "controller" | "both"), `optional_files="off"`, `updates="take"` ("take" | "off"), `old_files="off"`, `tick_patches: bool = True`, `add_required: bool = True`, `when_unsure="default"` ("default" | "ask"), `detected: list = []` (field names that were filled by detection, for the "detected" mark).
  - `Setup.to_dict() -> dict`, `Setup.from_dict(d: dict | None) -> Setup` (unknown keys dropped; a value not allowed for its field becomes the field's default).
  - `CHOICES: dict[str, list[tuple[str, str]]]`: for each field, its allowed values with the label shown to the user, e.g. `CHOICES["female_body"] == [("", "No preference"), ("vanilla", "Vanilla"), ("cbbe", "CBBE"), ("3ba", "CBBE 3BA (3BBB)"), ("bhunp", "BHUNP"), ("unp", "UNP family")]`.
  - `KINDS: dict[str, dict[str, list[str]]]`: kind -> value -> the ways authors write it. Kinds: `female_body`, `male_body`, `physics`, `bodyslide`, `nudity`, `post`, `surface`, `aspect`, `fps`, `controls`, `quality`.
  - `recognise(text: str) -> frozenset[tuple[str, str]]`: the (kind, value) pairs a name or description states.
  - `wanted(setup: Setup) -> dict[str, frozenset[str]]`: for each kind the user answered, the values that fit. `3ba` fits `{"3ba", "cbbe"}` with `3ba` preferred (see `decide`); `physics == "both"` fits `{"cbpc", "smp"}`; `parallax/complex_material/pbr` map onto kind `surface` (a "yes" adds the value to the fitting set, a "no" on all three gives `{"plain"}`).

- [ ] **Step 1: Save real file names to test against.** Fetch file names and descriptions for about 150 well-known mods from Nexus's v2 API (no login needed: `{ modFiles(modId: N, gameId: 1704) { fileId name description category primary } }` at `https://api.nexusmods.com/v2/graphql`), covering body mods (CBBE 198, 3BA 30174, BHUNP 31126, HIMBO 46311, SOS/schlongs, XPMSSE 1988), armour and clothing replacers with body variants, texture overhauls, UI mods with aspect variants (SkyUI 12604, Dear Diary 23010, TrueHUD), ENB-related mods (ENB Light 22574, Particle Patch, Lux 43158, Community Shaders 86492), and mods with parallax / complex material / PBR variants. Save as `tests/data/files_sample.json`: `[{"mod_id": int, "mod": str, "files": [{"name": str, "description": str, "category": str}]}]`. If the network is refused, write the file by hand from memory of real file names (at least 120 files) and say so in the commit message.

- [ ] **Step 2: Write the failing tests** in `tests/test_setup.py`:

```python
class RecogniseTests(unittest.TestCase):
    def test_bodies(self):
        self.assertIn(("female_body", "3ba"), recognise("Armor Replacer - CBBE 3BA (3BBB)"))
        self.assertIn(("female_body", "cbbe"), recognise("CBBE SE textures 2K"))
        self.assertIn(("female_body", "bhunp"), recognise("BHUNP Bodyslide files"))
        self.assertIn(("female_body", "unp"), recognise("UNPB version"))
        self.assertIn(("male_body", "himbo"), recognise("HIMBO refit"))
        self.assertIn(("male_body", "sos"), recognise("SOS compatible meshes"))

    def test_graphics_and_screen(self):
        self.assertIn(("post", "enb"), recognise("ENB Light patch"))
        self.assertIn(("post", "none"), recognise("Non-ENB version"))
        self.assertIn(("post", "cs"), recognise("Community Shaders version"))
        self.assertIn(("surface", "parallax"), recognise("2K Parallax"))
        self.assertIn(("surface", "complex"), recognise("Complex Material meshes"))
        self.assertIn(("surface", "pbr"), recognise("PBR textures"))
        self.assertIn(("aspect", "21:9"), recognise("Ultrawide 21x9"))
        self.assertIn(("aspect", "16:9"), recognise("16-9 version"))
        self.assertIn(("controls", "controller"), recognise("Gamepad layout"))
        self.assertIn(("quality", "performance"), recognise("Performance version"))
        self.assertIn(("physics", "smp"), recognise("HDT-SMP hair"))
        self.assertIn(("nudity", "never"), recognise("Never Nude"))

    def test_ordinary_words_are_not_recognised(self):          # Review Focus 2
        for text in ("Sounds of Skyrim - Civilization", "SoS - The Wilds", "Elite Guard Armor",
                     "Unpacked BSA", "CSI Whiterun", "Scs Patch", "Benben's Hair", "Simply Bigger Trees"):
            self.assertEqual(recognise(text), frozenset(), text)

    def test_two_values_in_one_name(self):
        got = recognise("CBBE and UNP textures")
        self.assertTrue({("female_body", "cbbe"), ("female_body", "unp")} <= got)

    def test_real_names_dont_crash_and_mostly_say_something(self):
        sample = json.loads((Path(__file__).parent / "data" / "files_sample.json").read_text(encoding="utf-8"))
        names = [f["name"] for m in sample for f in m["files"]]
        self.assertGreaterEqual(len(names), 120)
        for n in names:
            recognise(n)


class SetupTests(unittest.TestCase):
    def test_round_trip_and_unknown_values(self):                # Review Focus 4
        s = Setup(female_body="3ba", texture="2K")
        self.assertEqual(Setup.from_dict(s.to_dict()), s)
        loaded = Setup.from_dict({"female_body": "from-the-future", "new_question": "x", "texture": "4K"})
        self.assertEqual((loaded.female_body, loaded.texture), ("", "4K"))
        self.assertEqual(Setup.from_dict(None), Setup())

    def test_wanted(self):
        w = wanted(Setup(female_body="3ba", physics="both", parallax="yes", pbr="no"))
        self.assertEqual(w["female_body"], frozenset({"3ba", "cbbe"}))
        self.assertEqual(w["physics"], frozenset({"cbpc", "smp"}))
        self.assertIn("parallax", w["surface"])
        self.assertNotIn("pbr", w["surface"])
        self.assertNotIn("male_body", w)                         # not answered
        self.assertEqual(wanted(Setup(parallax="no", complex_material="no", pbr="no"))["surface"],
                         frozenset({"plain"}))
```

- [ ] **Step 3: Run** `python -m unittest tests.test_setup -v`. Expected: import error for `skyrimdl.setup`.

- [ ] **Step 4: Implement `skyrimdl/setup.py`.** One compiled pattern per (kind, value), built once at import from `KINDS`; every written form matches only as a whole token (not inside a longer word; `-`, `_`, `.`, `x` between digits count as separators for aspect ratios). "SOS" is recognised only when written in capitals and not followed by a dash-separated title ("SoS - The Wilds" is Sounds of Skyrim); "CS" only as "Community Shaders" or "CS version/patch/compatible". After the table passes the fixed tests, read through every name in `files_sample.json` whose `recognise` result is empty but which visibly states one of the kinds, and extend `KINDS` until none is left; add each addition as an assertion in `test_bodies` / `test_graphics_and_screen`.

- [ ] **Step 5: Run** `python -m unittest tests.test_setup -v`. Expected: all pass.

- [ ] **Step 6: Commit** `skyrimdl/setup.py tests/test_setup.py tests/data/files_sample.json` with message "My setup: answers and recognition table".

### Task 2: Decision rules (`decide.py`)

**Files:**
- Create: `skyrimdl/decide.py`
- Test: `tests/test_decide.py`

**Interfaces:**
- Consumes: `setup.recognise`, `setup.wanted`, `setup.Setup` (Task 1).
- Produces:
  - `class Opt(NamedTuple): id: object; text: str; default: bool = False; extra: frozenset = frozenset()` - one alternative. `extra` carries (kind, value) pairs worked out by the caller (texture size, ESL, packed/loose, "mod_in_list": "yes"/"no").
  - `@dataclass class Decision: picked: list; certain: bool; reason: str; passed_over: list[str]` (`passed_over`: texts of alternatives not taken, for Check these).
  - `decide_one(options: list[Opt], setup: Setup) -> Decision` - exactly one of the alternatives (spec section 3, first list).
  - `decide_each(options: list[Opt], setup: Setup, default_on: Callable[[Opt], bool]) -> Decision` - independent on/off things (spec section 3, second list); `picked` holds the ones that are on.
  - `label(kind: str, value: str, setup: Setup) -> str` - the words for a reason: `label("female_body", "3ba", s) == "CBBE 3BA (your body)"`, `label("texture", "2K", s) == "2K (your texture size)"`.

- [ ] **Step 1: Write the failing tests** in `tests/test_decide.py`:

```python
def opts(*texts, default=0):
    return [Opt(i, t, i == default) for i, t in enumerate(texts)]

class DecideOneTests(unittest.TestCase):
    def test_answer_picks_and_explains(self):
        d = decide_one(opts("Armor - UNP", "Armor - CBBE", "Armor - BHUNP"), Setup(female_body="cbbe"))
        self.assertEqual((d.picked, d.certain), ([1], True))
        self.assertIn("CBBE (your body)", d.reason)

    def test_3ba_prefers_3ba_then_cbbe(self):
        self.assertEqual(decide_one(opts("X CBBE", "X 3BA"), Setup(female_body="3ba")).picked, [1])
        d = decide_one(opts("X UNP", "X CBBE"), Setup(female_body="3ba"))
        self.assertEqual((d.picked, d.certain), ([1], True))

    def test_most_answers_wins(self):
        s = Setup(female_body="cbbe", parallax="yes")
        self.assertEqual(decide_one(opts("CBBE", "CBBE Parallax", "UNP Parallax"), s).picked, [1])

    def test_two_values_in_one_name_fit_either(self):            # Review Focus 1
        d = decide_one(opts("CBBE and UNP textures", "BHUNP textures"), Setup(female_body="unp"))
        self.assertEqual((d.picked, d.certain), ([0], True))

    def test_tie_takes_the_default_and_says_so(self):            # Review Focus 3
        d = decide_one(opts("Version A", "Version B", default=1), Setup(female_body="cbbe"))
        self.assertEqual((d.picked, d.certain), ([1], False))
        self.assertIn("author's default", d.reason)
        self.assertEqual(d.passed_over, ["Version A"])

    def test_everything_ruled_out_takes_the_default(self):       # Review Focus 3
        d = decide_one(opts("X UNP", "X BHUNP"), Setup(female_body="cbbe"))
        self.assertEqual((d.picked, d.certain), ([0], False))
        self.assertIn("none of them", d.reason)

    def test_no_preference_never_decides(self):
        d = decide_one(opts("X CBBE", "X UNP", default=1), Setup())
        self.assertEqual((d.picked, d.certain), ([1], False))

    def test_extra_pairs_count(self):
        o = [Opt(0, "Rocks", extra=frozenset({("texture", "1K")})), Opt(1, "Rocks", True, frozenset({("texture", "2K")}))]
        self.assertEqual(decide_one(o, Setup(texture="1K")).picked, [0])

class DecideEachTests(unittest.TestCase):
    def test_mods_in_list_answers_and_defaults(self):
        o = [Opt("a", "Patch for Lux", extra=frozenset({("mod_in_list", "yes")})),
             Opt("b", "Patch for ELFX", extra=frozenset({("mod_in_list", "no")})),
             Opt("c", "ENB Light meshes"), Opt("d", "Non-ENB meshes"), Opt("e", "Extra hats")]
        d = decide_each(o, Setup(post="enb"), default_on=lambda opt: False)
        self.assertEqual(d.picked, ["a", "c"])
```

- [ ] **Step 2: Run** `python -m unittest tests.test_decide -v`. Expected: import error.

- [ ] **Step 3: Implement `skyrimdl/decide.py`.** For each option: pairs = `recognise(text) | extra`. Per answered kind: the option *contradicts* if it states that kind and none of its values is in the fitting set; it *matches* if one is. Score = number of matched kinds, with the preferred value (first in `wanted`'s ordering: `3ba` before `cbbe`; the user's `texture` exactly) breaking ties. `decide_one`: drop contradicting options; the single best score > 0 wins with `certain=True`; otherwise the option with `default=True` (else the first) with `certain=False`, reason `"author's default - couldn't tell <A> from <B>"` (texts shortened to what differs, at most three named), or `"author's default - none of them fits your setup (<answer labels>)"` when all were dropped. `decide_each`: `mod_in_list` "yes" on, "no" off; contradicts off; matches on when no other option in the list matches the same kind better; otherwise `default_on(opt)`.

- [ ] **Step 4: Run** `python -m unittest tests.test_decide -v`. Expected: all pass.

- [ ] **Step 5: Commit** `skyrimdl/decide.py tests/test_decide.py`, message "My setup: decision rules".

### Task 3: Picking Nexus files from the setup

**Files:**
- Modify: `skyrimdl/gameversion.py` (`GameTarget`), `skyrimdl/selection.py` (`Choice`, `choose`, `_auto_pick`), `skyrimdl/engine.py` (`ModPlan`, `rechoose`), `skyrimdl/session.py`
- Test: `tests/test_setup_picks.py`; existing `tests/test_variants.py`, `tests/test_review_fixes.py` keep passing

**Interfaces:**
- Consumes: `Setup`, `decide_one`, `decide_each`, `Opt`, `label` (Tasks 1-2).
- Produces:
  - `GameTarget.setup: Setup | None = None`. When set, it replaces the `smart` / `skip_extras` / `only_real_choices` / `prefer` / `avoid` fields for picking (those fields stay, used only when `setup is None`, so the command line keeps working).
  - `Choice.check: str = ""` (why the pick is uncertain; empty when certain) and `Choice.by: str = "setup"`.
  - `ModPlan.picked_by: str = ""` - `"hand"`, `"setup"`, `"kept"` or `""` (not looked up); `ModPlan.check: str = ""`. `ModPlan.chosen_by_user` becomes a property: `picked_by in ("hand", "kept")`, with a setter that sets `"hand"` / `""` so existing GUI code that assigns it keeps working.
  - `engine.rechoose(plan, remembered=None, target=None)` sets `picked_by` and `check` from the `Choice`; a remembered pick gives `picked_by == "kept"`.
  - `engine.apply_setup(plans: list[ModPlan], target: GameTarget, keep_kept: bool) -> tuple[int, int]` - re-decides every plan whose `picked_by` is not `"hand"` (and not `"kept"` when `keep_kept`), skipping errors and list-rule mods; returns `(decided, to_check)`.
  - Session: `picked_by` and `check` saved per plan; a plan saved without `picked_by` loads as `"kept"` if its old `chosen` flag was true, else `"setup"`.

- [ ] **Step 1: Write the failing tests** in `tests/test_setup_picks.py` (helper `opt(fid, name, cat=1, primary=False, desc="")` as in `tests/test_variants.py`; `target(**answers)` returns `GameTarget(setup=Setup(**answers))`):

```python
def test_body_variant_is_picked_without_asking(self):
    files = [opt(1, "Armor UNP", primary=True), opt(2, "Armor CBBE 3BA"), opt(3, "Armor BHUNP")]
    c = choose(parse_line("1")[0], files, target=target(female_body="3ba"))
    self.assertEqual((c.selected, c.needs_choice, c.check), ([2], False, ""))
    self.assertIn("CBBE 3BA (your body)", c.reason)

def test_unsure_takes_the_primary_and_lists_it(self):
    files = [opt(1, "Fences Version 1"), opt(2, "Fences Version 2", primary=True)]
    c = choose(parse_line("1")[0], files, target=target(female_body="cbbe"))
    self.assertEqual((c.selected, c.needs_choice), ([2], False))
    self.assertIn("Fences Version 1", c.check)

def test_ask_when_unsure_setting(self):
    files = [opt(1, "Fences Version 1", primary=True), opt(2, "Fences Version 2")]
    c = choose(parse_line("1")[0], files, target=target(when_unsure="ask"))
    self.assertTrue(c.needs_choice)

def test_texture_size_esl_and_packed_still_apply(self):
    files = [opt(1, "Rocks 1K - Loose", primary=True), opt(2, "Rocks 2K - BSA"), opt(3, "Rocks 2K - Loose")]
    c = choose(parse_line("1")[0], files, target=target(texture="2K"))
    self.assertEqual((c.selected, c.check), ([2], ""))

def test_optional_files(self):
    files = [opt(1, "Main", primary=True), opt(2, "ENB Light patch", 3), opt(3, "Non-ENB patch", 3),
             opt(4, "Russian translation", 3), opt(5, "Extra hats", 3)]
    c = choose(parse_line("1")[0], files, target=target(post="enb"))
    self.assertEqual(c.selected, [1, 2])

def test_update_file_newer_than_main_is_taken(self):
    files = [opt(1, "Main", primary=True, up=100), opt(2, "Hotfix", 2, up=200), opt(3, "Old hotfix", 2, up=50)]
    self.assertEqual(choose(parse_line("1")[0], files, target=target()).selected, [1, 2])
    self.assertEqual(choose(parse_line("1")[0], files, target=target(updates="off")).selected, [1])

def test_nothing_for_your_game_version_is_left_out_and_listed(self):
    t = GameTarget(parse_version("1.6.1170"), setup=Setup())
    files = [opt(1, "Thing for 1.5.97", primary=True), opt(2, "Readme", 5)]
    c = choose(parse_line("1")[0], files, target=t)
    self.assertEqual((c.selected, c.needs_choice), ([], False))
    self.assertIn("game version", c.check)

def test_list_rules_and_hand_picks_win(self):
    files = [opt(1, "Armor UNP", primary=True), opt(2, "Armor CBBE")]
    self.assertEqual(choose(parse_line("1 | match=UNP")[0], files, target=target(female_body="cbbe")).selected, [1])
    plan = ModPlan(ListEntry("skyrimspecialedition", 1), options=files, selected=[1], picked_by="hand")
    self.assertEqual(apply_setup([plan], target(female_body="cbbe"), keep_kept=False), (0, 0))
    self.assertEqual(plan.selected, [1])

def test_kept_picks_follow_the_keep_answer(self):
    files = [opt(1, "Armor UNP", primary=True), opt(2, "Armor CBBE")]
    plan = ModPlan(ListEntry("skyrimspecialedition", 1), options=files, selected=[1], picked_by="kept")
    apply_setup([plan], target(female_body="cbbe"), keep_kept=True)
    self.assertEqual(plan.selected, [1])
    apply_setup([plan], target(female_body="cbbe"), keep_kept=False)
    self.assertEqual((plan.selected, plan.picked_by), ([2], "setup"))

def test_old_sessions_load(self):                                 # Review Focus 4
    # a plan dict as 1.17 wrote it: "chosen": True, no "picked_by"
    self.assertEqual(session._plan_from(OLD_PLAN_CHOSEN).picked_by, "kept")
    self.assertEqual(session._plan_from(OLD_PLAN_AUTO).picked_by, "setup")

def test_three_thousand_mods_are_quick(self):                    # Review Focus 5
    plans = [ModPlan(ListEntry("skyrimspecialedition", i), options=[opt(i * 10, "X UNP", primary=True),
             opt(i * 10 + 1, "X CBBE"), opt(i * 10 + 2, "Russian", 3)], picked_by="setup") for i in range(3000)]
    start = time.perf_counter()
    self.assertEqual(apply_setup(plans, target(female_body="cbbe"), keep_kept=True)[0], 3000)
    self.assertLess(time.perf_counter() - start, 3.0)
```

- [ ] **Step 2: Run** `python -m unittest tests.test_setup_picks -v`. Expected: failures (`GameTarget` has no `setup`).

- [ ] **Step 3: Implement.** In `choose`, after the list-rule steps (unchanged) and the remembered-pick step (unchanged, but its `Choice.by` is `"kept"`), when `target.setup` is set call a new `_setup_pick(files, current, target, note) -> Choice`:
  1. Group main files into alternatives with the existing `real_choices` / `_alike` (forms of one file count once); build `Opt`s whose `extra` holds texture size (`("texture", "2K")`, using `body_texture` for files `recognise`d as a body or skin when it is set), `("esl", "yes")`, `("archive", "packed"|"loose")`, and `default=is_primary`. `decide_one` picks the main file; then the existing `prefer_texture` / `prefer_variants` pick its best form.
  2. Optional and misc files go through `decide_each` with `default_on=lambda o: False`; translations for a `language` other than the user's, readmes, sources and old/beta files are removed first when `old_files`/`optional_files` say off (existing `extra_kind`). A file `recognise`d as a translation for the user's own non-English `language` is on.
  3. Update-category files uploaded after the picked main file are added when `updates == "take"`.
  4. `Choice.check` = the `Decision.reason` when not certain, plus the names passed over; `needs_choice = (not certain) and setup.when_unsure == "ask"`.
  The two "no usable default" cases already in `choose` (no file for the game version; every main file for another version) return `Choice([], needs_choice=False, reason=..., check=...)` when `target.setup` is set with `when_unsure == "default"`; a pinned file removed from Nexus with a replacement named in `file_updates` is handled by the existing updates code and is out of this task.
  Patches for mods in the list stay where they are (`compat.patches_to_tick`, run after the lookup); this task doesn't compute `mod_in_list`.

- [ ] **Step 4: Run** `python -m unittest discover -s tests -t .`. Expected: all pass (existing tests use `GameTarget` without `setup` and must not change).

- [ ] **Step 5: Commit**, message "Pick Nexus files from My setup; record who picked and what to check".

### Task 4: Saving, sharing and detecting the answers

**Files:**
- Modify: `skyrimdl/config.py`, `skyrimdl/sharing.py`
- Create: `skyrimdl/detect.py`
- Test: `tests/test_setup_store.py`

**Interfaces:**
- Consumes: `Setup` (Task 1).
- Produces:
  - `Settings.setup: dict` (default `{}`), `Settings.setup_done: bool = False` (the first-run prompt was answered), `Settings.get_setup() -> Setup`, `Settings.set_setup(s: Setup) -> None`. `get_setup()` on settings with an empty `setup` migrates: `texture <- texture_size`; `optional_files`/`old_files` "off" if `skip_extras` else `""`; `when_unsure` = "default" if `only_real_choices` else "ask"; everything else default.
  - `Settings.method: str = "assisted"`; a settings file from 1.17 loads as `"assisted"` when its `auto_pick` was true, else `"manual"`.
  - `Settings.game_target()` returns a `GameTarget` with `texture=setup.texture` and, by method: manual `setup=None, smart=False`; assisted `setup` with `when_unsure="ask"`; automatic `setup` with `when_unsure="default"`.
  - `sharing.export_text(...)` adds one line `#! setup: <compact JSON of the answers that aren't in detected>`; `sharing.shared_setup(text: str) -> Setup | None` reads it.
  - `detect.detect(plans, game_dir: Path | None, screen: tuple[int, int] | None, locale_name: str) -> dict[str, str]` - field -> value for what can be known: `cc_content` from `cc*.esm`/`cc*.esl` in `<game_dir>/Data` (74 or more files "all", exactly the four free ones "free", none "none"); `female_body`, `male_body`, `physics`, `bodyslide`, `post` from the Nexus mod IDs in the list (CBBE 198, 3BA 30174, BHUNP 31126, HIMBO 46311, CBPC 21224, FSMP 57339, BodySlide 201, ENB Helper 23174, Community Shaders 86492); `aspect` from the screen size (nearest of the four); `language` from the locale name.
  - `detect.fill(setup: Setup, found: dict[str, str]) -> Setup` - sets only fields still at "No preference" and records them in `setup.detected`.

- [ ] **Step 1: Write the failing tests** in `tests/test_setup_store.py`: migration (`Settings(texture_size="2K", skip_extras=False, only_real_choices=False).get_setup()` gives `texture == "2K"`, `optional_files == ""`, `when_unsure == "ask"`); settings round trip through `save`/`load` in a temp folder; a settings file from 1.17 (no `setup` key) loads; `export_text` then `shared_setup` returns the same answers minus detected ones, and a list without the line returns `None`; `detect` with a temp Data folder holding `ccBGSSSE001-Fish.esm`, `ccQDRSSE001-SurvivalMode.esl`, `ccBGSSSE037-Curios.esl`, `ccBGSSSE025-AdvDSGS.esm` gives `cc_content == "free"`; plans for mods 30174 and 21224 give `female_body == "3ba"`, `physics == "cbpc"`; screen `(3440, 1440)` gives `"21:9"`, `(1920, 1080)` `"16:9"`; `fill` leaves an answered field alone and lists filled ones in `detected`.

- [ ] **Step 2: Run** `python -m unittest tests.test_setup_store -v`. Expected: failures.

- [ ] **Step 3: Implement** as the Interfaces block states.

- [ ] **Step 4: Run** the whole suite. Expected: all pass.

- [ ] **Step 5: Commit**, message "My setup: save, share and detect answers".

### Task 5: The My setup window

**Files:**
- Create: `skyrimdl/gui/setup_window.py`
- Modify: `skyrimdl/gui/app.py` (button, first-run prompt), `skyrimdl/gui/plan.py` (replace `auto_pick_settings`), `skyrimdl/gui/manager_panel.py` (`_target_game`, `_target_key`), `skyrimdl/gui/dialogs.py` (remove `AutoPickDialog`), `skyrimdl/gui/persist.py`
- Test: `tests/test_setup_window.py` (skipped when tkinter is missing)

**Interfaces:**
- Consumes: `Setup`, `CHOICES`, `Settings.get_setup/set_setup`, `detect.detect/fill`, `engine.apply_setup`.
- Produces:
  - `class SetupWindow(tk.Toplevel)`: `SetupWindow(master, setup: Setup, found: dict[str, str])`; after it closes, `.result` is the new `Setup` or `None` if cancelled. Sections listed on the left in the spec's order (Game, Screen, Textures, Bodies, Graphics, Plugins and files, Language, Controls, Extras, Patching, When not sure); one readonly drop-down per question built from `CHOICES`; a muted "detected" beside pre-filled ones; buttons **Save and apply** and **Cancel**. Uses `remember_size(self, "setup", "900x640")`.
  - `App.open_setup()` (button **My setup…** where **Auto-pick…** was): runs detection, opens the window, saves, then applies. If any plan has `picked_by == "kept"` it first asks once (`askyesnocancel`): "Keep the N picks already made, or decide everything again from your answers?" Yes keeps, No re-decides. Then `apply_setup`, `auto_tick_patches` if a compatibility report exists, refresh, and the status line `"{decided} decided by your setup, {to_check} to check"`.
  - A **How do you want to do this?** selector on the main window (three radio buttons: Manual, Assisted, Automatic, each with a one-line description from spec section 0) bound to `Settings.method`; changing it calls the same apply step as saving My setup. **My setup…** is greyed in Manual.
  - Game version, store and texture size stay on the main window as they are; the window shows the same values and writes them back to those controls.
  - First run (`settings.setup_done` false, shown once after login): `askyesno` "Answer a few questions about your setup so mods can be picked for you?" Yes opens the window; either way `setup_done` becomes true.

- [ ] **Step 1: Write the failing test**: build `SetupWindow(root, Setup(female_body="cbbe"), {"post": "enb"})`, assert the Bodies drop-down shows "CBBE", the Graphics one shows the ENB label with a "detected" mark, set the texture drop-down to "4K", call `.save()`, assert `.result.texture == "4K"`, `.result.female_body == "cbbe"`, `.result.post == "enb"` and `"post" in .result.detected`.

- [ ] **Step 2: Run** `xvfb-run -a python3.12 -m unittest tests.test_setup_window -v`. Expected: import error.

- [ ] **Step 3: Implement** as the Interfaces block states. Remove `AutoPickDialog` and the **Auto-pick…** button; `_target_game()` builds the target from `self.settings.game_target()` values plus the on-window version/store/texture; `_target_key` includes `json.dumps(setup.to_dict(), sort_keys=True)`.

- [ ] **Step 4: Run** the whole suite with `python3.12` under `xvfb-run`, and drive the window once from a script (open, change an answer, Save and apply on a looked-up list of the fake server's mods; screenshot). Expected: tests pass; the status line shows the decided / to-check counts.

- [ ] **Step 5: Commit**, message "My setup window replaces Auto-pick".

### Task 6: Choose options shows only what needs you; Check these

**Files:**
- Modify: `skyrimdl/gui/plan.py` (`walk_choices`, `_fill_tree`, `_matches`, `_toggle`), `skyrimdl/gui/dialogs.py` (`ChoiceDialog`), `skyrimdl/gui/common.py` (`SHOW_FILTERS`), `skyrimdl/gui/modlist.py` (`_requirements_done`)
- Test: `tests/test_choose_scope.py` (tk; skipped without tkinter)

**Interfaces:**
- Consumes: `ModPlan.picked_by`, `ModPlan.check` (Task 3).
- Produces:
  - `walk_choices()` with no arguments walks only plans with `needs_choice` (plus ones skipped for now). `ChoiceDialog` gets a **Show all mods** tick (off; not remembered) that reopens the walk over every mod with more than one visible file, at the same mod. The count reads `"Mod 12 of 87 to choose"`, or `"Mod 12 of 1431"` with the tick on. With nothing to choose: status line "Nothing needs you: every mod was decided by your setup or by you." and the dialog doesn't open (Show all is then offered through the right-click menu's existing **Choose options from here**).
  - `SHOW_FILTERS` gains `"Check these"` after `"Still to choose"`; it matches plans with a non-empty `check`.
  - A plan with `check` shows status `"? " + plan.check + " · " + reason` in the files list; ticking or unticking one of its files by hand, or the right-click menu's new **Looks right**, clears `check` and sets `picked_by = "hand"`.
  - Every place the GUI sets a pick by hand (`ChoiceDialog.commit`, `accept_rest`, `_include`, `PlanMixin._toggle`, `bulk`) sets `picked_by = "hand"` and clears `check`.
  - After a lookup's requirements step (`_requirements_done`), the status line ends with `"· {n} decided by your setup, {m} to check"`, and Choose options opens by itself only if some mod has `needs_choice`.

- [ ] **Step 1: Write the failing test**: with four plans (one `needs_choice`, one decided by setup with `check`, one decided certain, one hand-picked), assert the list `walk_choices` would open equals just the first; assert `_matches` with the "Check these" filter keeps only the second; assert that toggling a file of the second clears its `check` and sets `picked_by == "hand"`.

- [ ] **Step 2: Run** it. Expected: fails (walk includes all four).

- [ ] **Step 3: Implement** as the Interfaces block states. Factor the list-building out of `walk_choices` into `choices_to_walk(show_all: bool) -> tuple[list, int]` so the test can call it without opening a window.

- [ ] **Step 4: Run** the whole suite; drive the app against the fake server (look up, confirm Choose options doesn't open when nothing needs choosing, apply the Check these filter, press Looks right). Expected: pass.

- [ ] **Step 5: Commit**, message "Choose options: only mods that need you; Check these list".

### Task 7: Automatic method: the Run button

**Files:**
- Create: `skyrimdl/gui/run_all.py` (`RunMixin`, added to `App`)
- Modify: `skyrimdl/gui/app.py` (button, mixin), `skyrimdl/gui/modlist.py`, `skyrimdl/gui/downloads.py` (hooks below)
- Test: `tests/test_run_all.py` (tk; skipped without tkinter)

**Interfaces:**
- Consumes: `lookup`, `_requirements_done`, `check_compatibility`, `start`, `_finished`, `requirements_to_add` (Task 8), `Settings.method`.
- Produces:
  - `RunMixin.run_all()` behind a **Run ▶** button shown only in Automatic, left of Look up mods. It drives the existing steps as a small state machine held in `self._run_stage` (`""`, `"lookup"`, `"download"`): each existing completion handler (`_requirements_done`, `_finished`) calls `self._run_next()` when a run is active.
  - During a run the yes/no prompts of those steps are answered by the method instead of shown: options not chosen -> use what's ticked; files already installed in MO2 -> skip them; "Ready?" -> go; failed downloads -> retried once more, then reported. These go through one helper `self._ask(kind: str, title, text) -> bool` that returns the Automatic answer during a run and shows the box otherwise.
  - Hard stops end the run with one message saying what to fix: not logged in; mod manager folders missing; MO2 not running in "Mod manager downloads" mode (no `ModOrganizer.exe` process); not enough disk space; Nexus requests used up; the list has no mods.
  - It ends with a report window (reuse the text-report style of `ListCheckDialog`): downloaded / installed counts, **Check these** (count, and a button that sets the Show filter to it), failed downloads, mods left out and why. `Run.started` writes one line to the log.
  - Until release 2 the Ready step's text adds: "MO2 will still show its own windows for mods with installer options."

- [ ] **Step 1: Write the failing test**: against the fake Nexus server with a temp MO2 folder in "Download here" mode and method `"automatic"`, put four mod IDs in the list, call `run_all()`, pump the event loop until `_run_stage == ""` (30 s limit), and assert: no `messagebox` function was called except the final report; every job is `DONE` or `SKIPPED`; the archives are in the downloads folder; a plan whose files tie has a non-empty `check`.
- [ ] **Step 2: Run** it. Expected: `App` has no `run_all`.
- [ ] **Step 3: Implement** as the Interfaces block states.
- [ ] **Step 4: Run** the whole suite. Expected: all pass. Also assert in the same test file that with method `"assisted"` the Run button isn't mapped and `start()` still shows its prompts.
- [ ] **Step 5: Commit**, message "Automatic method: Run does the whole list".

### Task 8: Add required mods automatically; docs; release

**Files:**
- Modify: `skyrimdl/gui/modlist.py` (`_requirements_done`), `README.md`, `skyrimdl/__init__.py`, `pyproject.toml`
- Test: `tests/test_setup_picks.py` (one more test), existing GUI drive scripts

**Interfaces:**
- Consumes: `Setup.add_required`, `compat.optional_note`, `add_to_list`. (Build this task's helper before Task 7, which uses it. In Manual nothing is added automatically.)
- Produces: in `_requirements_done`, when `setup.add_required` is on, missing requirements that are on Nexus, not external, not DLC and not `optional_note` are added with `add_to_list(..., "# Added requirements")` without the Missing requirements window, the status line names how many were added, and the lookup runs again (the existing `lookup_if_added`). Optional ones, outside ones and DLC still show the window, and only when there is at least one of them that wasn't declined before. With `add_required` off: today's behaviour.

- [ ] **Step 1: Write the failing test** for a pure helper `engine.requirements_to_add(missing, add_required: bool) -> tuple[list, list]` (auto-added, still-to-show): a required Nexus mod goes to the first list; one whose notes say "Optional compatibility patch", an external one and a DLC go to the second; with `add_required=False` everything goes to the second.

- [ ] **Step 2: Run** it. Expected: fails.

- [ ] **Step 3: Implement** the helper and use it in `_requirements_done`.

- [ ] **Step 4: Update `README.md`**: add a "Three ways to mod" section (the table from spec section 0) near the top of "Using the window"; replace the Auto-pick paragraphs under "Choose options" with a "My setup" section (the questions table from the spec, "No preference", detection, Check these, Looks right, what counts as a hand pick, the keep-or-decide-again question, sharing); update the Choose options step (only mods that need you, Show all mods); add "Check these" to the Show filter list. Set version `1.18.0`.

- [ ] **Step 5: Run** the whole suite and every GUI drive script used in this plan. Expected: all pass.

- [ ] **Step 6: Commit and release**: commit, push to `claude/trusting-gauss-yrev27` and `main`, run the Build workflow with `release=true`, confirm the release lists `SkyrimDownloaded.exe` before `SkyrimDownloadedSetup.exe`.
