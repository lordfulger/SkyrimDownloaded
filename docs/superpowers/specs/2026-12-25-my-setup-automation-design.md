# "My setup": answer once, install everything

Design, 25 December 2026. Status: waiting for approval.

## What it's for

The user is building a list of about 3,000 mods. Today the app stops for every mod with more
than one file (Choose options), and MO2 stops again for every mod with an installer window
(FOMOD). At 3,000 mods that is thousands of clicks, most of them the same few answers given
over and over ("CBBE", "2K", "the ESL one", "patch for the mod I have").

The user wants to answer a long set of questions about their setup **once**, and have the app
recognise each mod's options and pick, download and install everything from those answers,
stopping only where it truly can't tell.

In their words: game version, body types, texture resolution, the kinds of options mods usually
have, auto patching, "so it can all be automated", "auto recognize and install everything".

## Goals

1. **My setup**: one questionnaire, saved, editable any time, that records how this player wants
   their game. Shareable with a list.
2. **Recognition**: every file on a mod's Files tab, and every option in a mod's installer
   (FOMOD), is read for what it *is* (a body type, a texture size, a patch for mod X, a
   translation...).
3. **Decision**: files and installer options are picked from the answers. Each decision
   records its reason in plain words.
4. **No stopping by default**: a run never waits on a question. What couldn't be decided takes
   the mod author's default and goes on one **Check these** list to look at afterwards.
5. **Choose options only shows what needs the user.** Decided mods are not walked through.

## Not goals

- Guaranteeing the result works in game. Compatibility checks stay advice.
- Resolving conflicts between mods, or load order beyond LOOT.
- Mods that aren't on Nexus.
- Installer automation for Vortex. MO2 only (Vortex has no add-on hook for this).
- Using an AI service to decide.

## Would make it a failure even if it "works"

- A wrong variant installed with no trace of why (wrong body, wrong game version).
- An answer in My setup overriding something the user set by hand: a `| file=` / `| match=`
  rule in the list, or a pick made in Choose options.
- Still stopping hundreds of times.
- A mod's installer failing silently: if automatic answering goes wrong, MO2's own window must
  open instead.

## Constraints

- Python standard library only in the app (Pillow is the one extra). No archive libraries: the
  app never unpacks mod archives itself.
- Nexus request allowance: recognition must work from what a lookup already fetches (mod page
  + Files tab). No extra request per mod.
- The MO2 add-on is one Python file written into MO2's plugins folder; it must run on PyQt6
  and PyQt5 and can't import the app's code. Shared logic has to be written so it can be
  included in the add-on's source.
- Real MO2 can't be run in development. Everything in the add-on is tested against a stand-in
  for MO2's API and real installer files.

## Approaches

### How answers are collected

| | What | Trade-off |
|---|---|---|
| A | A fixed questionnaire with a built-in vocabulary of option kinds | Predictable, testable, explains itself. Misses unusual options. |
| B | A plus **questions from your list**: after a lookup, the mods still undecided are grouped by the words their options differ in, and each group becomes one question ("41 mods offer *Vanilla* or *Requiem*") whose answer is remembered | Scales to what 3,000 real mods actually contain. More to build. |
| C | Send option text to an AI service | Handles anything, but needs an account and money, and can't explain or repeat its choices. |

**Picked: B**, built as A first. The user handed over the how; C works against "explain every
decision" and adds a cost per run.

### Where installer (FOMOD) windows get answered

| | What | Trade-off |
|---|---|---|
| 1 | The app's MO2 add-on registers as an **installer** that MO2 asks before its own FOMOD installer. It reads the mod's `fomod/ModuleConfig.xml`, picks options by the same rules, and hands MO2 the chosen files | Uses MO2's supported add-on interface (`IPluginInstallerSimple`; MO2's own FOMOD installer has priority 90 or 110, a higher number goes first). Can't be tried on real MO2 during development. |
| 2 | The app unpacks archives and installs into MO2's mods folder itself | Needs 7z/rar libraries, only works in "Download here" mode, and duplicates MO2. |
| 3 | Drive MO2's installer window with simulated clicks | Breaks with every MO2 update or window layout. |

**Picked: 1.** Corrects an earlier statement in this project that FOMOD choices can't be
automated: they can't be *filled into MO2's window*, but an add-on can *be* the installer.

## The design

### 0. Three ways to mod (added 25 December, at the user's direction)

The user asked for three distinct methods: "the original way, the new way which is assisted,
and a fully automatic way from just a list. The person puts in their preference and it takes
it from there." One selector on the main window, **How do you want to do this?**, remembered:

| Method | What the app does | Where it stops |
|---|---|---|
| **Manual** (the original way) | Looks up the list and pre-ticks each mod's main file for your game version. My setup is not used to pick. | Choose options walks every mod that has more than one file. Missing requirements are offered in a window. You press each step's button. MO2 shows its own installer windows. |
| **Assisted** | Picks from My setup. Adds required mods. Ticks patches. | Only where it can't tell: Choose options opens on just those mods. You press Start downloads. In MO2 (release 2) installer windows are answered when the answers decide them and open when they don't. |
| **Automatic** | From just the list and My setup: one **Run** button looks up, adds required mods, ticks patches, picks files, checks disk space, downloads and installs. What it couldn't tell takes the author's default and goes on Check these. | Nowhere for a choice. Only for something it can't get past: not logged in, the mod manager not set up or not open, not enough disk space, Nexus requests used up. It ends with a report: what was installed, what to check, what failed. |

This replaces the "When not sure" question below: Assisted asks, Automatic takes the author's
default and lists it. A new user starts on Assisted. Changing the method re-decides mods that
weren't picked by hand, the same way changing an answer does.

The step buttons (Look up, Choose options, Check compatibility, Start downloads) stay in every
method; Automatic adds **Run** in front of them.

### 1. My setup (the questionnaire)

A window with sections down the left and questions on the right. Every question has a
"No preference" answer, which means "use the mod's default, and don't stop". A first-run
prompt offers it; it is under a **My setup** button afterwards. Answers the app can detect are
pre-filled and marked "detected".

| Section | Questions | Detected from |
|---|---|---|
| Game | Version and store (existing). VR. Which Creation Club content is owned: all (Anniversary upgrade) / the four free ones / none | The game's exe; `cc*.esm/.esl` files in the game's Data folder |
| Screen | Aspect ratio (16:9, 16:10, 21:9, 32:9); frame rate (60 / higher) | Windows' current display mode |
| Textures | Size (existing: 1K-8K). Optional different size for bodies and faces. Performance or quality when a mod offers both | |
| Bodies | Female body: vanilla, CBBE, CBBE 3BA (3BBB), BHUNP, UNP family. Male body: vanilla, HIMBO, SOS. Physics: none, CBPC, SMP, both. BodySlide files: yes / no. Nudity: never-nude / allowed | Mods in the list (CBBE, 3BA, BHUNP, HIMBO, XPMSSE, CBPC, SMP, BodySlide) |
| Graphics | Post-processing: ENB, Community Shaders, neither. Parallax: yes / no. Complex material: yes / no. PBR: yes / no | Mods in the list |
| Plugins and files | Prefer ESL-flagged (existing). Packed (BSA) or loose (existing) | |
| Language | English only, or a language to pick translations for | Windows' language |
| Controls | Keyboard and mouse, controller, both | |
| Extras | Optional files: leave off (existing). Update files newer than the main file: take them (new, on). Old / beta / test files: leave off (existing) | |
| Patching | Tick patch files for mods in my list (existing, on). Add mods my list requires (new, on; never optional ones). Add patch mods found between my mods (existing switch in Discover, off) | |

"Mods in the list" answers are not asked at all: lighting mod, weather mod, DynDOLOD, perk
overhauls and so on are known from the list itself, and options naming a mod in the list are
picked the way patch files already are.

The answers are saved in the settings file as one `setup` object and are written into a shared
list (`#! setup:` line) so someone opening the list can take the same answers.

### 2. Recognition: kinds and values

One table, used for Files-tab files and installer options alike. Each **kind** has **values**,
each value a set of ways mod authors write it.

Example rows (the full table is the builder's to write, from real mods):

| Kind | Values and how they're written |
|---|---|
| female body | cbbe: "CBBE"; 3ba: "3BA", "3BBB", "CBBE 3BA"; bhunp: "BHUNP", "UUNP Next"; unp: "UNP", "UNPB", "UUNP", "7B"; vanilla: "vanilla body" |
| male body | himbo: "HIMBO"; sos: "SOS", "Schlongs"; vanilla |
| physics | cbpc: "CBPC"; smp: "SMP", "HDT-SMP", "FSMP"; none: "no physics" |
| post-processing | enb: "ENB", "ENB Light"; cs: "Community Shaders", "CS"; none: "no ENB", "non-ENB" |
| surface | parallax: "Parallax"; complex: "Complex Material", "CM"; pbr: "PBR"; plain: "no parallax" |
| aspect | "16:9", "21:9", "ultrawide", "32:9", "16:10" |
| controls | "gamepad", "controller", "keyboard" |
| quality | performance: "Performance", "Lite", "Low", "Potato"; quality: "Quality", "Ultra", "HQ", "Full" |
| nudity | never-nude: "Never Nude", "Underwear", "SFW"; nude: "Nude", "NSFW" |
| language | existing translation detector |
| texture size, game version, ESL, packed/loose, old/beta | existing detectors, moved into this table |
| mod in list | any other mod's name or initials (existing matcher from the compatibility check) |

Reading an option gives a set of (kind, value) pairs. An option that says nothing has none.

### 3. Decision rules

For a group of alternatives (several main files; or one installer group of the "pick one"
type), in this order:

1. An option whose value **contradicts** an answer is out (CBBE option, BHUNP answer).
2. Among the rest, the option that **matches the most answers** wins.
3. A tie, or no option matching anything: if the alternatives differ only in a kind the user
   answered "No preference" to, or in nothing recognised, take the **author's default** (the
   primary file on Nexus; the Recommended/Required or else first option in an installer) and
   record it under **Check these** with the alternatives that were passed over.
4. If every option is out, the same: author's default, and Check these says why.

For optional, independent things (optional files; installer groups of the "any" type):

1. A patch or add-on for a mod in the list: on. For a mod not in the list: off.
2. It contradicts an answer: off. It matches an answer and its group has nothing else
   matching: on.
3. Otherwise the author's default: off for Nexus optional files; in installers, on only if
   marked Required or Recommended.

Hand-made choices always win: list rules, picks made in Choose options, and (new) answers
from "questions from your list".

**What counts as hand-made.** Today the app can't tell: picks it made itself come back as "your
earlier choice" on the next lookup, and Accept the rest marks them the same way. From this
release each pick records who made it: `hand` (ticked in Choose options or the files list, or
a list rule), `setup` (decided by My setup), or `kept` (carried over from before). Only `hand`
is protected. For lists made before this release, where everything looks hand-made, the first
**Apply my setup** asks once: "Keep the N picks already made, or decide everything again from
your answers?" Editing My setup later re-decides every mod that isn't `hand`.

**No usable default.** These never hold a run; the mod is left out and listed under Check
these with the reason:
- every main file is for another game version (never install a wrong-version file on a guess);
- the list pins a file that Nexus has removed and names no replacement (with a replacement
  named by Nexus, the replacement is taken and listed);
- the mod has no current files.

Each decision stores a one-line reason, shown where the file's status is shown today: "CBBE 3BA
(your body)", "2K (your texture size)", "patch for Lux, which is in your list", "author's
default - couldn't tell *Version A* from *Version B*".

In the **Assisted** method, rule 3/4 cases are asked in Choose options (Nexus files) or left to
MO2's own installer window (installers). In **Automatic** they take the author's default and
are listed. **Manual** doesn't use these rules at all.

### 4. Choose options and Check these

- **Choose options** opens only on mods that need the user in Assisted (none in Automatic;
  every mod with more than one file in Manual, as before). A **Show all mods** tick gives today's
  walk through everything. The count reads "Mod 12 of 87 to choose".
- **Check these** is a new entry in the files list's **Show:** filter and a count in the
  status bar after a lookup ("2,931 decided by your setup, 69 to check"). Each row says what
  was picked and why it's uncertain. Picking a file by hand, or pressing **Looks right**,
  clears it.

### 5. Installers in MO2 (FOMOD)

The add-on gains a second part, an installer MO2 consults before its own FOMOD installer.

- It only acts on archives listed in the app's install plan, and only when the plan says
  automatic answers are on. Anything else: "not attempted", and MO2 carries on as if the
  add-on weren't there.
- The plan file carries what the add-on needs to decide without the app: the setup answers,
  the recognition table, the names (and known plugin file names) of every mod in the list.
- It reads `fomod/ModuleConfig.xml` (often UTF-16), walks the steps in order honouring
  visibility conditions and flags, decides each group with the rules above, then collects
  required files, the chosen options' files, and conditional files, and returns that file
  tree to MO2.
- **Plain archives too.** MO2 also stops with a name prompt for every ordinary mod (unless its
  Simple Installer is set to silent). For archives in the plan whose layout MO2's own checker
  accepts (game files at the top, or inside one wrapping folder), the add-on installs them
  silently under the plan's name. Layouts it doesn't recognise (BAIN packages, odd folders):
  it steps aside.
- **Conditions on other mods' plugins.** An installer that asks "is plugin X active?" is
  installed **after** every mod that asks nothing, so the plugins it asks about are already
  there; the usual arranging step then puts everything in list order (installing and ordering
  are already separate steps). A plugin that still isn't there counts as not active, as in
  MO2's own installer.
- Any error, an installer feature it doesn't understand, or (with "stop and ask") any
  undecided group: it steps aside and MO2's own window opens for that mod.
- **Changing answers after installing.** Installer options can only be read at install time,
  so a mod installed on the author's default, or before a My setup answer changed, is not
  redone automatically. Check these lists it with "installed on defaults: reinstall from MO2
  to choose", and the next run answers it from the current setup. Automatic reinstalling is
  not in this design.
- What it picked for each mod, and why, is written next to the plan. The app shows it in the
  finish report and adds uncertain ones to Check these. A mod can be reinstalled with MO2's own
  window from MO2 as always.
- A switch in My setup ("Answer installer windows from my setup", on) and the matching add-on
  setting in MO2 turn it off.

### 6. Questions from your list

After a lookup, mods under Check these are grouped by the words their alternatives differ in
(the word-difference logic that "same pick as for..." uses today). Groups of three or more
mods become questions in a **Questions from your list** page of My setup, biggest group first:
"41 mods offer *Vanilla* or *Requiem*: which? / decide each time". The answer is stored as a
custom kind in the user's own table and applied everywhere, installers included.

## Order of work

Three releases, each usable alone:

1. **My setup, recognition, decisions for Nexus files, Choose options showing only what needs
   you, Check these.** All testable in development.
2. **Installers in MO2.** Tested against a stand-in for MO2 and real installer files; the
   first real run is on the user's PC, which is why stepping aside on any doubt is part of the
   design.
3. **Questions from your list.**

The three methods and Automatic's **Run** button are part of release 1. Until release 2,
Automatic still meets MO2's own windows while installing; the app says so when Run starts.

## Decisions made on the user's behalf (not yet confirmed by them)

- The questionnaire's sections and questions above.
- What each of the three methods does and where it stops (section 0), and that new users
  start on Assisted.
- Update files newer than the main file are taken.
- Required mods are added automatically; optional ones never.
- Installer automation is MO2 only.
- The three-release order.
- Existing picks: asked once (keep or decide again); only real hand picks are protected after.
- A mod with nothing for the user's game version is left out and listed, not installed.
- Ordinary mods are installed silently by the add-on too, not only installer windows.
- A mod installed on defaults is not reinstalled automatically when answers change.

## What it's built and tested from

- Files-tab names and descriptions: fetched live from Nexus for a few hundred popular mods of
  each kind (bodies, armour, textures, UI, ENB-related); file lists don't need a login. A
  sample is saved under `tests/data` so the table's tests don't need the network.
- Installer files: public `ModuleConfig.xml` files (many mod authors keep theirs on GitHub)
  saved under `tests/data/fomod`, plus hand-written ones for each feature of the format.
- Release 2 writes what it picked for every installer to a log, so the first real runs show
  where the table falls short.

## Left to the builder

- The full recognition table and its tests, from real mod file names and installers.
- The questionnaire window's layout.
- How shared logic is packaged for both the app and the add-on.
- The plan file's new fields and version number.
- Names of settings, and migration of today's Auto-pick settings into My setup (the Auto-pick
  window goes away; its three settings become answers).
