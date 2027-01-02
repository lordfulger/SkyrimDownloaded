# SkyrimDownloaded

<p align="center"><img src="assets/logo.png" alt="SkyrimDownloaded" width="480"></p>

Give it a list of Nexus Mods links and it gets every mod into **Mod Organizer 2** or **Vortex** for Skyrim Special/Anniversary Edition, using your own Nexus account (Premium).

It works like a Vortex Collection, but the "collection" is your own list of links. When a mod has more than one file to choose from (1K or 2K textures, main file plus optional patches, and so on), it shows you those options, just as the mod's Files tab would. You tick what you want, and it remembers your choices for next time.

![Flow](https://img.shields.io/badge/list_of_links-%E2%86%92_choose_options_%E2%86%92_MO2_%2F_Vortex-6b4fbb)

## What it does

- **Reads any list of links.** Nexus page links, links to a specific file (`?tab=files&file_id=…`), `nxm://` links, or bare mod numbers all work. You can paste a whole guide (a Reddit post or a web page) and every Nexus link in it is picked up.
- **Shows the download options.** If a mod has several current files, you choose which to get. Each file's description is shown so you can tell "Performance 1K" from "2K" without opening the site.
- **Remembers your answers.** They're saved beside your list (`<list>.choices.json`), so running the list again doesn't ask the same questions.
- **Checks requirements.** If a mod in your list needs another mod that isn't in it (SKSE, Address Library…), it shows a link to that mod's Nexus page, ready to add with one click. Requirements that aren't on Nexus, and DLC or Creations, are listed so you can get them yourself.
  - The links appear after **Look up mods**, at the top of each mod's options window ("Needs"), and in the info panel.
  - **Add to list** adds the mod, and it's looked up straight away.
- **Skips what you already have.** Files already in the mod manager's downloads folder aren't downloaded again.
- **Handles problems.** Removed mods, deleted files, and files replaced by a newer version are flagged instead of stopping the run. Downloads resume after a dropped connection. The Nexus API limit is respected.

## Two ways to get files into your mod manager

| | **Mod manager downloads** (recommended) | **Download here, into its downloads folder** |
|---|---|---|
| Who downloads | MO2 or Vortex, with your Nexus login. The tool sends it an `nxm://` link for each file you chose, the same as clicking "Mod manager download" on the site. | This tool, straight from the Nexus CDN (Premium speed, 3 files at a time). |
| Mod Organizer 2 | Files appear in MO2's **Downloads** tab with full Nexus info. Install them there (installer/FOMOD options run in MO2). | Archives go into the instance's downloads folder **with the `.meta` file MO2 uses**, so MO2 shows them with their Nexus name, version and mod ID. Install from the **Downloads** tab. |
| Vortex | `Vortex.exe --install nxm://…`: Vortex downloads **and installs** each mod, showing its installer options (FOMOD) when it has them. Untick "Install after download" to only download. | Archives go into Vortex's downloads folder for Skyrim SE, then `Vortex.exe --install-archive` installs each one. |

Both need **Premium**. Nexus only gives tools download links for Premium accounts.

## Setup (Windows)

### Option A: install it (recommended)
Download `SkyrimDownloadedSetup.exe` from the [latest release](https://github.com/lordfulger/SkyrimDownloaded/releases/latest) and run it.
- It installs for your Windows user only (in `%LOCALAPPDATA%\Programs\SkyrimDownloaded`), so **no admin rights** are needed. To install for everyone on the PC, pick that when the installer asks.
- You get a **Start menu** entry, and a desktop shortcut if you tick it.
- It **starts faster** than the single .exe (nothing to unpack each time).
- **Updates install themselves:** when there's a new version, the app downloads the new installer, closes, updates and opens again. The update goes over the folder the app is running from, so it keeps working after you move that folder somewhere else (the Start menu shortcut is pointed at the new place by the next update).
- Uninstall it from **Windows Settings → Apps → Installed apps** like any other program. Your settings, lists and login (in `%APPDATA%\SkyrimDownloaded`) are kept.

Already using the single .exe? **Help ▾ → Install on this PC** does it for you.

Windows may say *"Windows protected your PC"* the first time. Click **More info**, then **Run anyway**: the app isn't code-signed yet (see [SIGNING.md](SIGNING.md)).

### Option B: the single .exe (no install)
Download `SkyrimDownloaded.exe` from the same page and run it from anywhere (a USB stick, your mod folder...). It updates itself too.

### Option C: run from source
1. Install Python 3.10 or newer from [python.org](https://www.python.org/downloads/windows/). The installer includes Tk, which the window needs.
2. Download this repo (green **Code** button → *Download ZIP*) and unzip it.
3. Double-click **`SkyrimDownloaded.bat`**.

No extra packages are needed: it uses only Python's standard library. To see mod pictures when running from source, also install Pillow (`py -m pip install pillow`); the `.exe` already includes it.

### Logging in to Nexus
1. Press **Log in with Nexus**. Your browser opens Nexus's API key page (log in there if asked).
2. Click **Copy** next to your **Personal API Key**, or select it and press Ctrl+C.

SkyrimDownloaded spots the key on your clipboard, logs in, and clears the clipboard. It then says *Logged in as … (Premium)* and the button says **✓ Connected**. You only do this once.

You can also paste the key into the box and press **Use key**. Press **✓ Connected** to log in with another account or to log out, which forgets the key.

The key is stored encrypted with your Windows login (DPAPI) in `%APPDATA%\SkyrimDownloaded\settings.json`. You can instead set the `NEXUS_API_KEY` environment variable.

**Why not a sign-in button like MO2's?** That kind of sign-in needs an application ID that Nexus issues to each program, and SkyrimDownloaded doesn't have one yet. Borrowing MO2's or Vortex's would break Nexus's API rules.

### Dark mode
Use **Theme** at the top right: **System** follows Windows' light/dark app setting, or choose **Light** or **Dark**. Dark mode also darkens the title bar on Windows 10 and 11.

## Three ways to mod

Pick one under **How do you want to do this?** (below Your Skyrim). You can switch at any time; picks you made by hand are kept.

| | Manual | Assisted | Automatic |
|---|---|---|---|
| **In short** | The original way: you pick everything | The app picks from your answers, you decide the rest | One **Run** button, from just a list and your answers |
| **Which files** | The main file is ticked; **Choose options** walks every mod with more than one file | Picked from **My setup**. **Choose options** shows only the mods it couldn't tell | Picked from **My setup**. What it couldn't tell gets the author's default and goes under **Check these** |
| **Mods your mods require** | Shown in a window; you tick what to add | Added to the list by themselves. Optional ones, one of several to choose from, and ones for a body or setup that isn't yours are still shown | Added by themselves. The ones not added are listed in the report |
| **Patches for mods in your list** | Ticked | Ticked | Ticked |
| **Questions along the way** | All of them | Only where it matters ("Ready?", not enough disk space...) | None. It stops only for what it can't fix: not logged in, mod manager not set up or not open, not enough disk space, Nexus requests used up |
| **At the end** | The usual Finished message | The usual Finished message | A report: what was downloaded, what to check, what was left out and why |

New installs start on **Assisted**. In **Automatic**, MO2 still shows its own window for mods that have an installer with options (answering those by itself is planned next).

## My setup

**My setup…** (next to the three methods) asks how you want your game, once, so files can be picked for you instead of asked about mod by mod. Every question has **No preference**, which means "take the mod author's default and don't stop".

| Section | Questions | What the answers do |
|---|---|---|
| Game | Creation Club content you own | With "All of it", files that say they're for Creation Club content are taken; with "None" they're left off. With only the four free ones the app can't tell which content a file is for, so the answer changes nothing yet. (Game version and store stay on the main window.) |
| Screen | Screen shape (16:9, 16:10, 21:9, 32:9), frame rate | Picks the right version of interface mods ("Ultrawide", "60 FPS") |
| Textures | Texture size, a separate size for bodies and faces, performance or quality | Picks "2K", "4K", "Lite", "Performance", "Ultra" versions |
| Bodies | Female body (vanilla, CBBE, CBBE 3BA, BHUNP, UNP), male body (vanilla, HIMBO, SOS), physics (none, CBPC, SMP, both), BodySlide files, nude or never nude | Armour, clothing and skin files for another body are left out; yours are taken, with BodySlide files if you want them. With 3BA, a 3BA file is taken first, then a CBBE one |
| Graphics | ENB / Community Shaders / neither, parallax, complex material, PBR | Takes "ENB Light" patches, "CS" versions, parallax / complex material / PBR files, or leaves them off |
| Plugins and files | ESL-flagged plugins, packed (BSA) or loose, optional files, old / beta / test files | The same file in several forms: yours is taken |
| Language | Your language | Other translations are left off; yours is taken. When a mod has several files in your language to choose from, it goes under Check these |
| Controls | Keyboard, controller or both | For interface mods with a version for each |
| Extras | Update files | Hotfixes posted after the main file are taken, unless they're for another body or setup, or are really a patch for another mod |
| Patching | Tick patches for mods in my list; add mods that my mods require | See the table above |

- **Detected for you:** the Creation Club content in your game folder, body / physics / ENB / Community Shaders mods already in your list (CBBE, 3BA, BHUNP, HIMBO, CBPC, FSMP, BodySlide...), your screen's shape and your language are filled in and marked "detected". Change one and it's yours.
- **How a file is recognised:** from its name on the mod's Files tab, in the author's words: "CBBE 3BA", "BHUNP-UNP", "HIMBO", "hdtSMP", "Non-ENB", "Complex Material", "PBR", "Ultrawide", "(60 FPS)", "Lite"... Whole words only, so "Elite" isn't "Lite" and "Sounds of Skyrim" isn't a body.
- **How it decides:** files that contradict an answer are dropped; of the rest, the one matching the most answers wins. Your body, ENB and the like decide first; texture size, ESL and BSA only choose between forms of the same file and never switch an optional file on. One mod split into "Part 1", "Part 2"... is taken whole. A second main file that is an add-on ("... Bodyslide Patches") is taken with the main file when it matches an answer, never instead of it. Optional files are left off unless they match an answer or patch a mod in your list.
- **A main file is never dropped for a word in its name** ("BETA", "Legacy of the Dragonborn"). If the author's main file is a beta and there's another one, the mod goes under Check these.
- **Check these:** when it can't tell two files apart (or none fits), it takes the author's default (the primary file) and marks the mod with **?** and what it couldn't tell. **Show: Check these** lists them. Tick the right file, or **right-click → Looks right** to keep the pick.
- **A mod where no file is for your game version** is left out and listed, never installed on a guess.
- **Your picks always win.** A mod you ticked by hand, or that has a rule in your list (`| file=`, `| match=`, `| main`...), is never changed by My setup. The first time you save it with picks from before (including ones saved by an older version of the app), it asks: keep those, or decide everything again from your answers. "Decide again" also forgets them in the saved choices, so the next lookup doesn't bring them back. The Run report says how many picks were kept from before.
- **In Automatic, a rule in your list that can't be followed** (a linked file that's gone or for another game version, a name that matches nothing, `| ask`) doesn't stop the Run: your setup picks instead and the mod goes under Check these.
- **Sharing:** a shared list carries your answers (not the detected ones), so someone else can start from them.
- The mod's status says why it was picked: "CBBE 3BA (your body), 2K (your texture size)".

## Using the window

1. **Nexus account:** press **Log in with Nexus** (see above).
2. **Mod manager:** pick MO2 or Vortex and one of the two modes, then press **🔍 Find automatically**.
   - It searches this PC for Mod Organizer 2 and Vortex and fills in the folders. If you have more than one Skyrim setup, it asks which one to use.
   - A quick version of the search also runs every time the program starts, filling in anything left blank.
   - "Downloads go to: …" shows where files will land. Use **Browse…** if the search picked the wrong place or found nothing.

   **What the MO2 instance folder is:** an *instance* is one complete MO2 setup: one game, with its own mods, profiles, downloads and settings. Its folder is the one with `ModOrganizer.ini` in it. That file says which game the instance is for and where its `mods`, `profiles` and `downloads` folders are. The tool reads it to know where downloads go, and to check the instance is for Skyrim SE/AE.
   - **Global instances** (made with MO2's "Create a new instance") live in `%LOCALAPPDATA%\ModOrganizer\<name>`.
   - **Portable instances** (and every Wabbajack list) are the folder `ModOrganizer.exe` itself is in.
   - The instance shown in MO2's title bar is the one to pick.

   **How the search works:**
   - It checks which program opens `nxm://` links and the installed-programs list in the registry.
   - It looks at MO2's global instances and Vortex's own settings, which include a moved downloads folder.
   - It searches your drives a few folders deep for `ModOrganizer.exe`, `Vortex.exe` and the marker file Vortex keeps in its downloads folder. This step stops after a minute.
3. **Your Skyrim:** pick your game version, or press **Detect** to read it from your `SkyrimSE.exe` (see below).
   - **Textures:** pick 1K, 2K, 4K or 8K. When a mod offers the same textures in several sizes ("1K", "2K", "2K4K", "2048"...), your size is picked by itself (or the closest: the next size down, then up; a mix like 2K4K counts for 2K and 4K). If those sizes were the only choice, the mod isn't asked about. Files picked in the list (`match=`, `file=`) or by you earlier stay as they are; **Bulk actions → Use my texture size** changes those too.
4. **Mod list:** open a `.txt` file, or type or paste links into the box. Then press **Look up mods**.
   - **List ▾ → Build from my MO2 setup** makes the list from an MO2 profile: the mods in the order of MO2's left pane, under its separators (as `##` headings), with the exact files you have installed (`| file=`). Mods switched off in MO2 and mods not from Nexus are added as comments. Handy for moving a setup into the app or rebuilding it on another PC.
   - **Find** above the box (or **Ctrl+F** while you're in the list) marks every match in the list. **Enter** or **▼** goes to the next one, **Shift+Enter** or **▲** to the one before, **Esc** clears it.
5. **Choose options:** a window steps you through the mods that need a choice, one at a time. Tick the files you want. (In **Automatic**, press **Run ▶** instead: it does steps 4 to 8 by itself and ends with a report.)
   - **Which mods it shows:** in **Assisted** and **Automatic**, only the mods that need you ("Mod 12 of 87 to choose"). Tick **Show all mods** in the window to go through every mod with options instead, at the same mod. In **Manual** it walks every mod with more than one file, as before. With nothing left to choose it says so, and offers to go through everything anyway.
   - When My setup couldn't tell, the line under the mod's name says what it couldn't tell and which file it ticked.
   - **Keys:** 1-9 tick or untick a file (the number is shown before it), **Enter** = Next, **Backspace** = Back, **S** = Skip for now, **Ctrl+F** = find a file.
   - **Same pick for similar mods:** when you pick e.g. "No Snow" or "Version 2" for one mod, that author's other mods still waiting get the file with the same words ticked, marked ★ "Same pick as for …".
   - **Accept the rest** takes what's ticked for every mod still waiting (main file, your texture size, patches, your pick for a similar mod). Mods with nothing ticked stay waiting.
   - **Next** chooses the ticked files and moves on. **Back** goes to the previous mod without choosing anything for the one you're on, unless you changed its ticks.
   - **Done** pauses. The mod on screen isn't chosen for you unless you changed its ticks. Press **Choose options…** later and it carries on at the first mod still waiting, with **Back** for the ones before it. Your place is kept even if you close the app.
   - **Skip for now** puts a mod off; it comes back after all the others. Mods still skipped or waiting stay highlighted in the list.
   - **Leave this mod out** drops it from this download.
   - **Go to a mod:** type its number (as in "Mod 58 of 949") or part of its name in the box next to the count and press **Go** or Enter. Typing a name again finds the next match. **Start from** goes there too and makes it where you begin (with the box empty: the mod on screen). From then on **Next** carries your place along, so **Done** and **Choose options…** later continue where you got to ("continues at mod N"); **Back** and **Go** are only a look and don't move it. Reaching the end clears it. It's kept when you close the app. In the main list, **right-click a mod → Choose options from here** to go over the choices again from that mod onwards.
   - **The mod's Nexus page** is shown on the right: its picture, author, version, last update, endorsements, downloads, summary and full description, with links to the page, its Files tab and its pictures. Drag the divider to resize it; **Hide mod page** / **Show mod page** switches it off and on (remembered).
   - Pictures from the mod's description are shown under the file they're about (e.g. "Version 1", "Desaturated"); click one to open it full size. The mod page panel's **Pictures** link opens the mod's image gallery on Nexus in your browser (Nexus doesn't let programs read the gallery).
   - The wheel, middle-click scrolling and Page Up/Down all scroll the list of files. **Ctrl+F** finds a file in the list (**Enter** for the next match).
   - **Requires** lists the mods this one requires on Nexus (✓ in your list, or **Add to list**); **Optional** lists the ones the author marks as optional, compatible files or patches ("Optional Abandoned Prison compatible file") - add them only if you use those mods.
   - Lines at the top are what the compatibility check found that isn't listed below: a possible conflict (with the sentence from the mod page it's based on), or a requirement found only in the page text. Click a name to open its Nexus page.
   - In the main list, tick or untick a file by clicking its box or double-clicking it. **Choose options…** opens the window again.
   - **Click a mod** to see its Nexus page in the panel on the right: its picture, author, version, last update, endorsements, downloads, summary and full description. The panel also shows its requirements (in your list or not) and its links with your other mods. Click a file to see that file's details.
   - **Search** (or **Ctrl+F**) filters the mods by name, author, your note or file name. **Enter** selects the first mod shown, **Esc** clears it.
   - **Show:** next to Search narrows the list to mods still to choose, **Check these** (picks the app wasn't sure of), mods with problems (errors or warnings), mods with new files on Nexus, mods left out, or patches the app ticked. Bulk actions apply to what's shown.
   - The list keeps which mods are open, the one you picked and where you'd scrolled when it refreshes.
   - **Bulk actions ▾** applies one change to every mod shown (all of them, or just the ones matching the search):
     - tick all suggested patches
     - leave out every optional file
     - untick files for other game versions
     - keep only the main files
     - expand or collapse everything
     - **Undo the last bulk action** (or Ctrl+Z in the list)
     - track every mod on Nexus (the site then tells you about updates), or endorse every mod. One request per mod.
6. **Check list** (optional) checks the whole list before you download:
   - **Plugins in your MO2 profile (exact):** the plugins switched on in MO2's current profile, each found where MO2 would load it from (the mod that wins, Overwrite, or the game's Data folder) and read from its own header - light (ESL-flagged) or regular - the way the game counts them, against the limits of 254 regular and 4096 light. Plugins switched on but with no file are listed.
   - **Plugins in your list (estimate):** counts the regular plugins (.esp / .esm) in the files you picked, from each archive's file list on Nexus, against Skyrim's limit of about 254. Light plugins (.esl, or files that say they're ESL-flagged) don't count. Plugins inside installer options are counted separately ("up to"), as they depend on what you pick there. Nexus no longer has that file list for files uploaded before mid-2026: those are reported as files it couldn't look into. The exact count from your MO2 profile (above) isn't affected.
   - **Disk space:** what the downloads (and, when installing, the installed mods: about 1.5x) need, against the free space on those drives. **Start downloads** also warns you if there isn't enough room.
   - **Already in MO2:** mods already installed in your MO2 instance. **Start downloads** offers to skip files that are installed already (the same file from Nexus).
   - **In the list twice:** the lines a mod is on more than once (it's only downloaded once).
   - **Replaced, merged or not updated in years:** mods whose page says they've been merged into, replaced by or are no longer needed (with links to what replaced them), and mods not updated in over 4 years.
   - **Download size:** now, and with every mod at 1K, 2K, 4K or 8K textures.
7. **Check compatibility** (optional, whenever you like) opens a window with a tab for each kind of link - **Possible conflicts**, **Patches**, **Requires**, **DLC / Creations**, **Works with / optional**, **Mentions** - grouped by mod, each with the words from the mod page it's based on. Type a mod's name at the top to see just its links. It then offers to **review** the mods involved, with suggested patches already ticked (see below).
8. **Start downloads.** For "Mod manager downloads", open MO2 or Vortex on your Skyrim setup first. Links are sent in your list's order, a few downloading at a time: the next goes as soon as one finishes (no fixed wait between links), and each file shows as done when it arrives in the downloads folder. With MO2, each link is given straight to the running MO2 and the app waits until MO2 has read it, so MO2 no longer shows "failed to receive data from secondary process" and drops a link when it's busy. The link is timed so that MO2 takes it at once (1.18.1 held MO2 for 5 seconds per link). If a download still never starts in the mod manager, its link is sent again (twice at most) about a minute and a half later; a file that never starts ends as failed and can be tried again. That covers a link MO2 took but then gave up on, too: MO2 asks Nexus about each file first, and when Nexus answers with an error (MO2 shows "Internal Server Error", for one) no download starts. When downloading here, each file shows its speed and time left, and the bottom bar shows the total. If you stop part way, start again later and it carries on where it left off. A download that breaks off is tried again by itself (up to 3 more times, carrying on from where it got to); files that still fail can be tried again at the end.
9. **Sort with LOOT** once the mods are installed, to sort the load order (see below).

## Keyboard shortcuts

| Where | Keys |
|---|---|
| Main window | **Ctrl+O** open a list, **Ctrl+S** save it, **F5** look up mods, **Ctrl+F** search (in the mod list: find) |
| Files list | **Ctrl+Z** undo the last bulk action, **right-click** a mod: Choose options from here |
| Choose options | **1-9** tick a file, **Enter** next, **Backspace** back, **S** skip for now, **Ctrl+F** find a file |

Help ▾ → Keyboard shortcuts shows them too.

## Picking files for your Skyrim version

Many mods offer separate files for different versions of the game. SSE Engine Fixes, for example, has one for 1.5.97 and one for 1.6.1170, and some mods have a VR build. Set **Your Skyrim** and files for other versions are left out. When only one file is left, it's picked without asking.

- **Detect** reads the version from `SkyrimSE.exe`. It uses your MO2 instance's game folder if it has one, otherwise your Steam or GOG install. With a blank version, Detect runs on its own at start-up.
- **Which Skyrim versions match:** a file made for any version in the same group as yours counts as yours.

  | Group | Versions |
  |---|---|
  | SE | 1.5.97 and other 1.5 versions |
  | early AE | 1.6.353 and before |
  | AE 640 | 1.6.640, including GOG 1.6.659 |
  | AE 1130+ | 1.6.1130, 1.6.1170 and later 1.6 versions |
  | 1.7 | 1.7.99 and 1.7.104 |
  | VR | 1.4.15 |

  Patches inside a group generally work with each other's files, so a plugin made for 1.6.1130 still counts as yours on 1.6.1170. A file made for a **newer** build than yours is left out, even within your group. For example, on 1.6.1130 a file "for 1.6.1179" is hidden.
- **What it reads:** Nexus doesn't record which game version a file is for, so the tool reads the file's **name**:
  - version numbers (`1.5.97`, `1.6.640`, `AE 1170`, `1.6.1130+`, `1.6.640/1170`, `before 1.6.1130`, `640 and older`)
  - the words *AE*, *pre-AE* and *VR*
  - store names (*GOG*, *Game Pass*)

  Files marked *SE/AE*, *SE/AE/VR* or *all versions* are kept for everyone. A name that can be read either way is shown and marked for you to check. A version only mentioned in a file's **description** is shown as a note and doesn't hide the file. The exceptions are descriptions that say it plainly; those files are hidden:
  - it is *for*, *requires* or *needs* a version newer than yours: "Requires 1.6.1170"
  - it doesn't work on yours: "Not works for anniversary edition"
  - it is for one version only: "Compatible only with SkyrimSE.exe 1.6.640"
  - what an SKSE plugin is built for: "SKSE 2.3.1 / SSE (SAE) 1.7.104", "Supported game version: v1.7.104"
- **The build for your version among the old files:** when an author has moved on to a newer Skyrim, the file for yours is often under *Old files* on Nexus. If none of the main files fits and one of those says it is for your version, it is used in the main file's place (shown as *Old file for your version*), and installed over a wrong build you already have.
- **Store:** GOG and Game Pass builds have their own files, so set **from** to where your game came from.
- **Seeing what was left out:** tick **Show files for other game versions**. Each file says what it's for, e.g. "for SE 1.5.97 (not your version)". If every file of a mod looks like it's for another version, nothing is hidden and you're asked to choose (in **Automatic** the mod is left out and listed in the report instead).
- **Changing the version later:** files are picked again right away. Mods where you'd already picked a file for the old version are highlighted for you to check.
- **Command line:** `--game-version 1.6.1170` (or `any`) and `--store gog`. `detect` shows the Skyrim installs it finds.

## Discover mods (on the side)

**Discover ▸** (above the list of mods) opens a panel on the right. It stays open next time.

**For your list:** **Find suggestions** looks on Nexus for mods made for the mods in your list:
- **Patches between your mods:** mods that list two or more of your mods as requirements (and nothing you don't have) - almost always a patch between them.
- **Add-ons for your mods:** mods made for one of them.
- Only mods whose Nexus requirements are all in your list are shown. Translations, removed mods and (unless you tick Adult in Browse) adult mods are left out. Very common requirements like SkyUI or SKSE are skipped as a source (thousands of mods need them).
- **Add to list** (Ctrl+click to pick several), **Add all patches**, **Open page**, or **Hide** (not suggested again). Added mods go under `# Suggested patches` / `# Added from Discover` at the end of the list and are looked up a few seconds later.
- **Add patches by themselves:** when ticked, patches between your mods are added to the list as soon as they're found.
- The first search takes a few minutes for a big list; the answers are saved for a week.

**Goes well with:** **Find mods that go well** looks at Nexus Collections that use your mods (the most endorsed collections for 60 mods spread over your list). Collections that share at least two of your mods count, the more of your mods (for their size) the more they count, and the mods they have in common that you don't are listed, best first. "In" is how many such collections have it; a mod in only one isn't shown. Click one to see which collections and whether it needs anything that's not in your list (marked "needs more"; missing requirements are offered once it's looked up). Takes about a minute the first time; saved for a week.

**Browse Nexus:** the most endorsed, most downloaded, recently updated or newest mods over the last 24 hours, week, month, 3 months, year or all time, and a search box. ✓ marks mods already in your list. **More** loads the next page.

## Installing everything in MO2: collections for MO2, from your own list

Tick **Install after download** in step 2 and press **Start downloads**. Then:

1. Each file is sent to MO2 in your list's order, and MO2 downloads it with your Nexus login. (Or SkyrimDownloaded downloads it, in "Download here" mode.)
2. The **SkyrimDownloaded add-on** inside MO2 installs them by itself **while the rest still downloads**:
   - **in your list's order**: a mod is installed as soon as it and everything above it in the list has arrived, even if MO2 finished the downloads in a different order. One big download near the top holds up the mods below it until it's in.
   - a download that failed doesn't hold up the rest: SkyrimDownloaded tells the add-on it isn't coming
   - **the mods that need you come last** (see *Questions last* below): one installer window doesn't stop the whole list, so it can run overnight
   - a few at a time (25), so MO2 stays usable, and the links go out in the order MO2 installs in
   - **without MO2's "Quick Install" window** (the one that only asks for a name and OK): the mod gets its name from your list, and every mod a name of its own. Installs you start yourself in MO2 show the window as before. Switch: `quick_install` in the same place as `hide_installed` below
   - **setting the data folder for you** when an archive needs it (see *Data folder set for you* below), instead of MO2's window where you would right-click a folder and choose *Set as data directory*
   - a download that isn't a mod archive (a tool's `.exe`, say) is left in the downloads folder for you to run yourself, and listed in the summary
   - **an installed mod's download is hidden in MO2's Downloads tab** (the file stays; right-click > *Un-Hide All* in that tab brings them back), which keeps MO2 quick with thousands of downloads. Switch: MO2's Settings > Plugins > SkyrimDownloaded Installer > `hide_installed`
   - **an older version you have installed is replaced** by the newer one: same name, same place in the order, still switched on or off as it was. MO2's *Mod Exists* window gets its **Replace** pressed for you, but only for the same Nexus mod; for a different mod that happens to have that name the new one gets another name. Files you added to or changed in the old version's folder go with it. Switch: `replace_older` in the same place
   - **what you switched off in MO2 stays off**, and a mod that you merged other files into is never replaced by an update: it is put off and named, so you can decide
   - a damaged download is **not** installed by itself: delete it in MO2's Downloads tab and download it again. Nexus's own number for a file's size is wrong at times, so a `.7z` or `.zip` is judged by whether its end is there
   - **choosing the installer options (FOMOD) for you** with the *Assisted* and *Automatic* methods (see *Installer options* below); with *The original way* you choose in each mod's own options window, at the end
   - **skipping mods that are already installed**, and installing a mod's extra files as separate mods (no merge or replace questions)
3. The mods are then put **under separators in MO2's left pane, in your list's order** (see *Organize under separators* below), and switched on.

#### Questions last

Some mods can't go in without you: an installer whose choices aren't clear, an archive MO2 can't place, or a different mod that already has the name. While the list installs, these are **put off**, and the next mod goes in.

- Once everything else is installed and switched on, the add-on says how many need you and why, and asks whether to go through them now. **Yes** shows their windows one after the other; each mod still lands where your list has it.
- **No** leaves them out and names them in the summary. Press **Install mods** in SkyrimDownloaded whenever you're ready: everything that is installed is skipped, and only these come up again.
- Above the progress bar it says "the last 12 need you: answer the question in MO2" for as long as it waits.
- A mod that fails to install is also put off, and tried once more at the end. Until then MO2's message about it is closed for you, and its question whether to set up a mod's INI tweaks is answered No (they stay in the mod: double-click it > *INI Files*).
- Rather have each window in its place in the list, as before? Switch off `questions_last` in MO2's Settings > Plugins > SkyrimDownloaded Installer.

#### Installer options (FOMOD) chosen for you

Many mods come with an installer window: tick the patches for the mods you have, pick a texture size, and so on. With the **Assisted** and **Automatic** methods the add-on fills that window in itself, without showing it:

- **what goes with a mod in your list is ticked, even if that mod isn't installed yet.** An installer normally looks at what is installed right now, so a patch for a mod further down your list would be missed; here the whole list counts: each mod's name, and the plugin, DLL and BSA files its downloads bring.
  - Those file names are read from **the downloaded archive itself** when it is in MO2's downloads folder (only its index, with Windows' own `tar`; nothing is unpacked), otherwise from Nexus's list of what is in the file (not an API request). Nexus no longer has that list for files uploaded before mid-2026, so for a mod that isn't downloaded yet there may be nothing to read.
  - A mod none of this could tell about is known **by its name**: an option called exactly what that mod is called ("Footprints", in a group of patches) is ticked for it. Press **Install mods** once everything is downloaded and every mod is known by its files.
  - The names are kept for a year; the first time takes a minute or two for a long list, shown above the progress bar.
- **an option named for a game version goes by your game**, whatever else its name says: on 1.6.1170, "AE 1.6.1130+" is taken over "SE (1.5.97)", and "v1.5.97 .esm-s and USSEP" stays off even with USSEP in your list.
- where an installer asks for one of several (a texture size, loose files or a BSA, an ESL-flagged plugin), **My setup** decides, the same answers that pick your Nexus files.
- everything else stays **as the mod's author ticked it**. When that would install nothing at all ("pick one of these, or none"), the first one that suits your setup is taken and marked `(?)`: you picked the file for a reason.
- **Automatic** never shows a window. **Assisted** shows the mod's own window, at the end, whenever a choice wasn't clear, and you choose there as usual.
- Anything it can't work out (an installer file it can't read, files the archive doesn't have, an installer that says it isn't for your setup) is left to **MO2's own window**, exactly as before. It never guesses its way past that.
- The summary at the end says how many were chosen this way, and a file lists **every decision, mod by mod, with the reason**: `%LOCALAPPDATA%\SkyrimDownloaded\mo2-options.txt` (the run before it: `mo2-options-old.txt`). Choices left at the author's default without knowing better are marked `(?)`.
- It only acts while this add-on installs your list. Mods you install yourself in MO2 show their window as always. Switch: MO2's Settings > Plugins > SkyrimDownloaded Installer > `pick_options`. Turning off *Tick patch files for other mods in my list* in My setup keeps the list out of it.

#### Data folder set for you

Some archives aren't packed the way MO2 expects: the mod sits in a folder next to a read-me, or under `Data` next to files for the game folder. MO2 then opens a window and waits for you to point at the right folder. While the add-on installs your list it does that itself, with **every method**:

- **one folder in the archive looks like a game Data folder** (MO2's own test for that: it has `meshes`, `textures`, `scripts`, a plugin, a BSA...), however deep: that folder becomes the mod.
- **files beside a folder named `Data`** are for the game folder, not for a mod (SKSE's loader and DLLs are the usual case). They are left out, and the summary says for how many mods; the file below names them so you can copy them to the game folder yourself.
- beside a folder with any other name, other files (not read-mes or pictures) could be part of the mod, so MO2's window appears and you decide.
- **numbered packages** (BAIN: `00 Core`, `10 Some Patch`), with *Assisted* or *Automatic*: the core packages (the ones MO2's window ticks, names starting `00`) plus the packages named after a mod in your list. *Automatic* leaves the other packages out and marks them `(?)` in the file; *Assisted* shows MO2's window when there is one it can't place.
- nothing in the archive looks like a Data folder, or several do and it isn't a set of packages: MO2's window, as before.
- Every one of these is written to `%LOCALAPPDATA%\SkyrimDownloaded\mo2-options.txt`. Switch: MO2's Settings > Plugins > SkyrimDownloaded Installer > `data_folder`.

**"Plugin not found: X.esp".** MO2 showed this box, and left the plugin switched off, when a mod was switched on while MO2 was still refreshing after an install. The add-on now waits for MO2 to finish before it switches the mods of a round on. Should the box still come up while the add-on is at work, it presses OK for you and switches that plugin on afterwards; the summary says how often. No other box is touched, except this one:

**"failed to restore load order for X.esp".** MO2 shows this when a new master plugin is read before its own master, with every refresh until the order is saved. It does no harm, and the order comes out right. The add-on presses OK for you whenever it comes up, and has MO2 save the order so it doesn't come back.

**MO2 closed halfway.** A mod that was installed but not switched on yet is switched on, with its plugins, the next time MO2 starts.

MO2 has to be restarted once after SkyrimDownloaded updates its add-on (it loads add-ons only when it starts).

**Install mods** (the button next to Start downloads) is for when the files are already downloaded: MO2 installs the ones of your list that are in its downloads folder, now, in your list's order, and skips the ones already installed. Nothing is downloaded, and it doesn't wait for files that aren't there (the summary lists them).

**What MO2 is doing shows in SkyrimDownloaded**, in a line above the progress bar: `MO2: 1,200 of 3,751 installed, waiting for <file> to download`. If the add-on in MO2 doesn't answer, the line (and one message) says so: **restart Mod Organizer 2**. MO2 only loads its add-ons when it starts, so it has to be restarted once after SkyrimDownloaded added or updated the add-on. Trying the failed downloads again keeps the whole install list.

**A download stuck at 0 B/s in MO2** no longer holds up the others: after 5 minutes without a byte it stops counting as one in progress and is listed as failed, with what to do (right-click it in MO2's Downloads tab > Cancel, then try it again). A file MO2 saved under a slightly different name than Nexus gives for it is recognised by its Nexus file id, so it isn't downloaded again.

**Organize under separators** (step 2, on by itself): MO2 gets numbered separators and **every mod goes under the right one**, by what it is on Nexus: 01 Tools and SKSE libraries, 02 Bug fixes, 03 Interface, 04 Audio and music, 05 Textures, models and visuals, 06 Landscape, plants and weather, 07 Creatures and mounts, 08 Bodies, faces and hair, 09 Armour and clothing, 10 Weapons and shields, 11 Items, crafting and alchemy, 12 Animation, 13 Gameplay and combat, 14 Magic, 15 Immersion, 16 Cities, buildings and places, 17 Quests and new lands, 18 NPCs and followers, 19 Miscellaneous, 20 Patches. Only the separators that are needed are made.

- Mods are still downloaded and installed in your list's order, and keep that order under each separator. What is further down wins over what is above it, so patches come last.
- **The mods you already have in MO2 are organized too**, the first time the add-on runs with a new plan (**Install mods** or **Start downloads**). A mod that isn't in your list goes under *21 — NOT IN THE LIST*, at the end. DLC and Creation Club content stay where they are.
- **A mod that is under a separator already stays where you put it**, so you can move things around afterwards. New mods go in between them.
- Before it moves mods you already had, the add-on keeps the old order: the **restore** button above MO2's left pane lists it.
- This is the left pane (which files win). The plugins' load order is LOOT's: **Sort with LOOT** afterwards.
- Your own `##` headings (below) always come first. Switch the tick off and only those are used.

**Separators:** a line in your list starting with `##` becomes an MO2 separator, and the mods below it go under it:

```text
## 01 — EXTERNAL TOOLS AND CLEAN BASE
https://www.nexusmods.com/skyrimspecialedition/mods/...
## 02 — ENGINE, SKSE LIBRARIES, BUG FIXES
https://www.nexusmods.com/skyrimspecialedition/mods/...
```

Missing separators are created. Stage 4 shows the same headings, and **Share…** keeps them.

**The first time:** MO2 needs the add-on. **Start downloads** offers to add it (or use **Add installer to MO2**), and MO2 has to be restarted once after that. Keep MO2 open while it downloads and installs.

**Good to know:**
- When the last download is in, MO2 shows a summary (installed, already installed, not installed).
- A file that's already in the downloads folder isn't sent to MO2 again. If it's there and not all of it (a download that went wrong), it's listed as failed with both sizes instead of being sent again, because MO2 would only ask "Download again?" and keep a second copy: delete it in MO2's Downloads tab and press Start downloads again.
- If nothing has come in for 10 minutes and some downloads are still missing, the ones that are there are installed without waiting for those above them, and the add-on asks whether to finish without the rest. Nothing waits for your answer. (With `while_downloading` off it asks before it installs.)
- **What happened, and when:** `%LOCALAPPDATA%\SkyrimDownloaded\mo2-history.txt` has a line for every mod installed or put off, every box that was answered, and how long each round took. MO2 starts its own log anew each time; this one stays.
- MO2's own setting to check for updates after installing asks Nexus once for every mod. With a long list, switch it off while the list installs.
- An install you cancel isn't tried again by itself; **Tools → SkyrimDownloaded: install downloaded mods** tries it again.
- To install only once everything has arrived, as before 1.19: in MO2, **Settings → Plugins → SkyrimDownloaded Installer → while_downloading** = false.
- **MO2 needs the new add-on for this:** after updating SkyrimDownloaded, **Start downloads** offers to update the add-on in MO2, and MO2 has to be restarted once.
- You can switch automatic installing off in MO2: **Settings → Plugins → SkyrimDownloaded Installer → auto_install**.
- In MO2, **Tools** (the puzzle-piece button) → **SkyrimDownloaded: install downloaded mods** runs it by hand.
- To skip the name question for mods without an installer, set **Settings → Plugins → Simple Installer → silent** to true in MO2.
- Run **Sort with LOOT** afterwards to sort the plugins.

Command line: `python -m skyrimdl mo2-addon` adds the add-on.

## Starting from a Nexus Collection

**List ▾ → Start from a Nexus Collection…** asks for a collection's link (e.g. `https://www.nexusmods.com/games/skyrimspecialedition/collections/abc123`, optionally ending in `/revisions/12`) and turns it into a normal list:

- **Every file is pinned**, so you get exactly the files the collection uses.
- **Mods the collection marks optional** ask before downloading.
- **Things the collection needs from outside Nexus** are listed as notes.

Then change it however you like: add mods, remove some, pick different files, before pressing **Look up mods**. The installer (FOMOD) choices stored in a collection aren't used; your mod manager asks for those when installing.

Command line: `python -m skyrimdl collection <link> -o my-list.txt`

## Sharing your list

**List ▾ → Share…** saves your list with every choice locked in: the exact files you picked, mods you left out, and the Skyrim version it was made for. Send that file to a friend. When they open it and press **Look up mods**, they get exactly the same files with no questions asked, which makes it the closest thing to your own collection.

- **It's an ordinary mod list.** Each line pins the files with `| file=…`, so you can read and edit it too.
- **Different Skyrim versions:** if the person has a different version than yours, they're told. Any pinned file that doesn't fit their version is flagged for them to choose again.
- **Command line:** `python -m skyrimdl run my-mods.txt --dry-run --export shared.txt`

## Checking for updates

**Update mods** (at the bottom, next to **Install mods** and **Start downloads**) does the whole thing: it finds the newer files, downloads them, and has MO2 install each over the version you have.

- It takes a newer file only when Nexus itself links it as the new version of yours **and** it's for your game version. If the newest one isn't for your game, it takes the newest that is.
- **A hotfix goes with the main file**, not in its place, also when its author linked it as the newer version. A mod that lost its main file this way in an earlier version of the app gets it back when you open the app.
- What it isn't sure of (a guess at a replacement, a file that was removed, one for another game version) is listed at the end and left to you, under **Check for updates**.
- A mod that isn't installed in MO2 yet only has its download swapped; **Install mods** then installs the newer one.
- It asks Nexus only about the mods that changed in the last month. One whose files haven't been read for longer than that is asked about by itself (and it warns you first if that's more requests than you have left).

**No duplicates in the downloads folder (MO2):** once a mod's newer file is there in full, the old version's download goes to the **Recycle Bin**. If the old version is installed, that waits until MO2 has replaced it. This also clears out old versions left from earlier updates. They keep using disk space until you empty the Recycle Bin. Switch: Help ▾ → *Move a mod's old download to the Recycle Bin once its update is in*.

**Once a day** (Help ▾ → "Check my mods for new files once a day", on by default) the app asks Nexus which mods were updated in the last day, week or month - **one request** for the whole game - and marks the mods in your list that have files newer than any it has seen (⬆ in the list). **Check for updates** then offers to check just those mods instead of all of them.

**Check for updates** asks Nexus again about every file you picked:

| What Nexus shows | What the tool does |
|---|---|
| The author uploaded a newer version | It offers to switch to the newer file. Nexus links each old file to its replacement, so this is exact. |
| The file moved to *Old versions* or was removed | It suggests the current file from the same section of the Files tab, if there is one. Otherwise it lists the file so you can check the mod's page. |

Click a box (or press Space) to tick it, double-click a row to open the mod's page, then **Start downloads** to get them. Mods that couldn't be checked are named and keep their mark. One made for another game version than yours isn't ticked, and says so. The command line has `python -m skyrimdl updates my-mods.txt`, and `--apply` switches your saved choices.

## Ready to play?

**Check my mods ▾ → Ready to play?** (at the bottom of the window) looks through your MO2 profile for what stops the game from starting or quietly breaks a mod. It only reads; 3,000 mods take a few seconds.

| What it finds | Fix |
| --- | --- |
| **Your game's folder isn't where MO2 says** | Connect the drive, or correct the folder in MO2's settings. The rest is checked as well as it can be |
| **A plugin that needs another one that isn't there.** The game closes before the main menu. | *Switch this plugin off*. When the mod it needs is in your list and not installed yet, it says so and leaves it on |
| **A plugin that is off while its mod is on, or while another plugin needs it** | *Switch it on* (and its mod, if that is off). **Fix all** leaves a regular plugin off when it would go over the 254; you can still select it |
| **A damaged or empty plugin** | Install its mod again |
| **An SKSE plugin built for another game version**, judged by SKSE's own rules | *Pick another file* opens *Choose options* for that mod; or open its mod page. When another of your mods has a copy that would load, *Let that one win* |
| **A plugin whose path is over 259 characters**, which MO2 can't read | *Shorten the mod's name* in MO2 |
| **SKSE or the Address Library missing** for your game version | Opens its page on Nexus |
| **More than 254 regular plugins** | *Light plugins…* opens the window below |

**Fix selected** and **Fix all** ask the add-on in MO2, so MO2 has to be open and not in the middle of installing; then the check runs again. Nothing is removed: every change can be taken back in MO2. If MO2 doesn't answer within a minute, the request is taken back and nothing changes later on.

Run it when your list is installed, before sorting with LOOT.

## Light plugins

The game loads at most 254 regular plugins; light (ESL-flagged) ones don't count. **Check my mods ▾ → Light plugins** looks at every regular plugin that is on in MO2 and sorts them:

| Group | What you can do |
| --- | --- |
| **Can be light** | **Make N light** marks them all. Their own records already have numbers a light plugin can have, so one mark in the file's header is all that changes |
| **Can be light, with a risk** | A master with new places in it that another mod changes: a bug in the game can undo those changes. Before game version 1.6.1130, also a plugin with low record numbers, which needs the mod BEES there. Only when you select it |
| **Made light here** | **Back to regular** undoes it |
| **Only with xEdit** | Its records have to be renumbered first (*Compact FormIDs for ESL* in xEdit), and patches for it then have to match. The app doesn't do that |
| **Too much in it**, **Can't be light** | The reason is in the list. When the mod's page has a light version that fits your game, it says so and comes first: **Pick another file…** |

A plugin that a damaged patch may change can't be marked until that patch is installed again. Do it before you start a new game: in a save made with a plugin as regular, what it added is lost when it becomes light. An update of a mod brings its own plugin again, so look again after updating. The game's own plugins are never touched, and the rules are the ones xEdit uses.

## Missed connections

**Check my mods ▾ → Missed connections** looks at every mod of your list that is installed in MO2, and lists what goes with it and isn't there. Run it once everything is installed.

| What it finds | How it is added |
| --- | --- |
| **Required mods** that are neither installed nor in your list | Added to your list and looked up |
| **Patches in a mod's own installer** for a mod you have, that weren't installed | The mod is installed again from its download, with the patch |
| **Patch files on Nexus** for a mod you have, and optional files made for exactly your game version | Ticked; **Start downloads** gets them |
| **Files you picked that aren't installed** | Installed, or downloaded first |

**Add all** or **Add selected** does it, after saying what it will do. Patches you unticked yourself stay out. The first scan reads the installers in your downloads folder, which can take several minutes for a big list (large .7z files are slow to read); after that they are remembered. **Stop** ends it early and shows what was found so far. Only what clearly goes with a mod you have is listed, not matters of taste.

## Unsure choices

Many mods ask things in their own installer that neither your list nor My setup says anything about: which colour, which of three placements. Those are left as the author set them. **Check my mods ▾ → Unsure choices** lists them, with the author's text and pictures:

- Click an option to choose it, or **Fine as it is** to agree with what is there.
- Your answers are kept, and used every time the mod is installed or updated, also in another list. **Forget my answer** takes one back.
- **Install again like this** has MO2 install the mods again that differ from what you chose.
- What is installed comes from the add-on's own record of what it ticked, or from files only that option brings. When neither tells (you installed it in MO2's window, and both options have a file of that name), it says "can't tell what is installed" and shows what the app would pick.
- It also lists mods that are downloaded and not installed yet, so in the assisted method you can answer before MO2 would ask.

## Restore points

**Check my mods ▾ → Restore points…** saves the order of your mods and plugins in the MO2 profile, and which of them are switched on, and goes back to an earlier one with **Go back to this**. One is saved by itself before the app has MO2 install, update or fix something, and before LOOT; the last 20 of those are kept, and the ones you save yourself stay until you delete them.

Going back first says what it will change, and saves how it is now, so it can be undone too. Mods added since stay installed, switched off at the end of the list. It doesn't bring back an older version of a mod or a mod you removed. MO2 may be open or closed; while it is installing your list, wait until that is done.

## Installing one mod again

Right-click a mod in the list of files and choose **Install again in MO2 (redo this mod)**. MO2 installs it from the download you already have, over itself: same name, same place, on or off as it was. Its installer options are chosen again with your list as it is now. Changes you made inside that mod's folder in MO2 are lost.

## Sorting the load order (LOOT)

**Sort with LOOT** opens [LOOT](https://loot.github.io); in LOOT, press **Sort Plugins**, then **Apply**.

- **MO2:** LOOT runs *through* MO2, so it can see your mods. If LOOT is one of the instance's executables (MO2 usually adds it by itself), it's started by that name. Otherwise the tool finds `LOOT.exe` (installed, or in a Wabbajack list's tools folder) and runs it through MO2.
- **Vortex:** Vortex sorts plugins itself (Plugins tab, **Sort now**). The button still opens LOOT on its own if you have it.
- **Command line:** `python -m skyrimdl loot`

## Reading a crash log

**Help ▾ → Read a Skyrim crash log** opens a log from **Crash Logger** (`crash-….log`, in Documents\My Games\Skyrim Special Edition\SKSE) or **.NET Script Framework** (`Crash_….txt`); the newest one is picked for you. It shows:
- **In the code that crashed (call stack):** mod DLLs in the call stack. They are in the order of the log: the top of the call stack, the most likely cause, comes first.
- **Plugins and DLLs of the things involved:** the plugins of the objects the game was handling (an NPC, an item...) and other DLLs named. Often a clue, not proof.
- For each, **the mod it's from**: looked up in your MO2 mods folder (when several have the file, the one that wins), in the archives' file lists (after **Check list**), or by name - with a link to its page.
The game, Windows, drivers, the base game's and Creation Club's plugins and the full lists of everything loaded at the end of the log are left out.

## Nexus requests

Nexus allows a personal API key about 2,500 requests a day; after that, only about 100 an hour. The window shows how many you have left next to your name.

- **Looking up a mod costs about 2 requests.** What Nexus says is saved on your PC, so looking the same mod up again within 7 days costs nothing, whether it's the same list, a different list, or after a restart.
- **Refresh from Nexus** (next to **Look up mods**) fetches fresh data when you want it. A lookup that fails or is stopped keeps the files and your picks as they were.
- **Check for updates** always asks Nexus.
- **You're warned first** if something would need more requests than you have left.

The saved data is in `%LOCALAPPDATA%\SkyrimDownloaded\nexus-cache.json`.

## New versions

Once a day the app checks GitHub for a newer release. If there is one, an **⬆ Update to …** button appears in the bottom bar. Press it and the app updates itself:
1. It downloads the new `SkyrimDownloaded.exe` and checks it against the checksum GitHub publishes for the release.
2. It closes, swaps the new version in, and reopens. Your work in progress is saved and comes back.

If the folder the app is in can't be written to, the new version goes to `%LOCALAPPDATA%\SkyrimDownloaded\app` and starts from there. **Help ▾ → Check for a new version / update** checks right away. When running from source, the button opens the release page instead.

## If something goes wrong

**Help ▾ → Copy debug info** puts the app version, your setup and the end of the log on the clipboard, ready to paste into a problem report. Your API key is never included. **Open log folder** shows the log itself (`%LOCALAPPDATA%\SkyrimDownloaded\skyrimdl.log`).

## Picking up where you left off

Your work is saved as you go and when you close the app. Next time it opens, everything is back where you left it:
- the mod list, including edits you haven't saved to a file
- every looked-up mod, with its files and the options you picked
- mods still waiting for a choice or skipped for later
- the compatibility results
- the view settings and the window size

**Save progress** saves straight away if you want to be sure. **List ▾ → Start over** clears everything for a new list; a list you saved to a file stays on disk.

The saved work is in `%APPDATA%\SkyrimDownloaded\session.json`. It holds what Nexus said when you last looked the mods up, so press **Look up mods** to refresh it if a while has passed. Your choices are kept, beside each list's own file when it has one, so going from one list to another doesn't mix them up.

When a new version of the app finds that a file was picked wrong for your game, it corrects it on opening and says how many. If you had downloaded the list already, it asks whether to download those now.

## ESL and packed versions are preferred

Some mods offer the same file in more than one form: a regular plugin and an **ESL** (light) one, or **loose** files and a **packed** (BSA/BA2) archive. When files are just variants of each other, only one is ticked:

- **ESL beats regular, and packed beats loose.** Better Container Controls for SkyUI gets `BCC-SkyUI-ESL-v31`, not both of its files.
- **How variants are spotted:** their names match once those words are taken out, or an optional file's description says it's an alternative to the main file ("don't use both").
- **It never doubles up:** this applies to the first pick, to `| all` and `| main`, and to auto-ticked patches.

## Patches for mods in your list are ticked by themselves

After **Look up mods**, any file on a mod's Files tab that's meant for another mod in your list gets ticked. For example, EasyNPC's files for Pandorable or Interesting NPCs are ticked when those mods are in your list too.
- These files are marked ★ in the list. If you untick one, it stays unticked, even after another lookup or a restart.
- Files for other Skyrim versions are never ticked.
- Only one per mod it's for: when the same patch comes in several texture sizes (1K / 2K), only one is ticked - your texture size, else the size of the mod's file you picked.
- When it's another version of the main file (e.g. "DynDOLOD version" next to "Standard version"), it replaces the main file instead of being ticked as well.
- A file that only says it's "compatible with" another mod isn't treated as a patch for it.
- This covers patches that are separate files on Nexus. Options inside a mod's installer window (FOMOD) are chosen when it installs: in MO2 the add-on ticks the ones for mods in your list (see *Installer options (FOMOD) chosen for you*).
- Command line: on by default; `--no-auto-patches` turns it off.

## Compatibility check

The check catches things a collection's author would normally have sorted out. For each mod in your list it looks at:

| Where | What it finds |
|---|---|
| The mod's **requirements** on Nexus | Mods that rely on another mod in your list ("Pretty Textures needs SkyUI") |
| The mod's **files** | Patch files for another mod in your list, e.g. a "USSEP patch" file when USSEP is in your list. These are suggested and get ticked when you review. |
| The mod's **page description** | "incompatible with X" or "don't use with X" (possible conflict), "requires X", "works with X", or a mention of X, where X is another mod in your list |

- **How mods are recognised:** by name, short forms such as "USSEP" for the Unofficial Skyrim Special Edition Patch, and links to their Nexus page.
- **Review:** walks you through just the mods involved. Warnings ("may conflict with …", "needs …") are shown at the top, and suggested patches are marked with ★.
- **Read it as a checklist, not a verdict.** Page text is read automatically, so a conflict is flagged as "possible" and is worth checking on the mod's page.
- **Missing requirements** (mods your list needs but doesn't have) are still offered when you press **Look up mods**.
- **Command line:** add `--compat` to print the report after the options. It offers to tick the suggested patches.

## Scrolling and resizing

- **Middle-click scrolling** works in the mod list, the file list, the info panel and the options window, like a web browser:
  - Click the wheel once, then move the mouse up or down. The further from where you clicked, the faster it scrolls. Click again, or press Esc, to stop.
  - Or hold the wheel and drag; it stops when you let go.
- **Drag the bar** between the mod list (3) and the files (4) to give either one more room. The bar between the file list and the info panel works the same way.
- The mod list has scrollbars both ways, for long lists and long lines.

## The list file

One link per line. Lines without a link are ignored, and anything after ` #` is a note shown next to the mod.

```text
# ---- Essentials ----
https://www.nexusmods.com/skyrimspecialedition/mods/30379     # SKSE64
https://www.nexusmods.com/skyrimspecialedition/mods/32444     # Address Library
https://www.nexusmods.com/skyrimspecialedition/mods/12604     # SkyUI

# a link to one exact file: no question asked
https://www.nexusmods.com/skyrimspecialedition/mods/266?tab=files&file_id=123456

# bare mod numbers work too (Skyrim SE/AE)
17230
```

To answer a mod's options ahead of time, add `|` and a choice after the link:

| After the link | Gets you |
|---|---|
| *(nothing)* | The only file, or **asks** when there's more than one |
| `\| ask` | Always shows the options, even for a single file |
| `\| primary` | Just the main file Nexus marks as primary. Never asks. |
| `\| main` | Every file in the *Main files* section |
| `\| all` | Every main, update, optional and misc file |
| `\| match=2K` | Files whose name contains "2K". Use it more than once to match several (`match=2K, match=Patch`). Spaces are fine (`match=Pretty Textures 2K`); quote text that contains a choice word, e.g. `match="Main Menu"`. |
| `\| file=123456,123457` | Exactly those file IDs (the number in a file's download link) |
| `\| skip` | Leaves the mod out but keeps it in the list |

[`example-modlist.txt`](example-modlist.txt) is a short list to try.

## Command line

The same thing without the window, handy for big lists:

```bash
python -m skyrimdl login
```

```bash
python -m skyrimdl detect --deep --save
```

```bash
python -m skyrimdl run my-mods.txt --manager mo2 --mo2-instance "Skyrim AE" --mode handoff --mo2-exe "C:\Modding\MO2\ModOrganizer.exe"
```

```bash
python -m skyrimdl run my-mods.txt --manager vortex --mode direct
```

`login` saves your API key. `detect --deep --save` searches the PC for MO2 and Vortex and remembers what it finds. Without `--deep`, it only does the quick search. `run` also fills in any blank paths by itself.

Useful flags for `run`:

| Flag | What it does |
|---|---|
| `--dry-run` | Looks everything up and shows the plan without downloading |
| `--yes` | Never asks: takes the primary file wherever a mod has options |
| `--fresh` | Ignores the choices saved last time |
| `--include-old` | Also offers old versions |
| `--game-version 1.6.1170` / `--store gog` | Your game, so files for other versions are left out (`any` turns this off) |
| `--show-other-versions` | Also offers files that look like they're for other game versions |
| `--compat` | Also checks how the mods in the list relate to each other |
| `--export FILE` | Also saves a shareable copy of the list with every choice locked in |
| `--add-requirements` / `--no-requirements` | Adds missing requirements without asking, or skips the requirements check |
| `--no-install` | Vortex: only download, don't install |
| `--downloads <folder>` | Uses a different downloads folder |
| `--redownload` | Downloads files again even if you already have them |
| `--parallel N` | Sets how many files download at once in direct mode |

Run `python -m skyrimdl run --help` for everything.

## Good to know

- **AE and SE are the same on Nexus.** Both use the `skyrimspecialedition` pages. Links for other games (e.g. Oldrim's `skyrim`) are flagged, because your mod manager will refuse them for an SE instance.
- **Install order:** MO2 doesn't sort your load order. Use LOOT, or the order your guide gives. Vortex sorts plugins itself.
- **API limits:** Nexus allows a personal key roughly 2,500 requests a day (then 100 an hour). Looking up a mod costs about 3 requests, and a direct download 1 more. Once the daily allowance runs out, the hourly limit is very low. The remaining count is shown at the end of a command-line run.
- **Removed or replaced files:** if a linked file was deleted (often because a newer version replaced it), the tool picks the current primary file and asks you to confirm.
- **This uses the official Nexus API with your own key,** the same way MO2 and Vortex do. It downloads only what you could download yourself, and every download counts toward the mod author's download stats.

## Releases

Releases are published by the **Build** workflow. It builds `SkyrimDownloaded.exe` (code-signed, once [SIGNING.md](SIGNING.md) is set up) and attaches it to a new release. Start it either way:

- **On GitHub:** go to **Actions → Build → Run workflow**, pick `main`, tick **Publish a release** and press **Run workflow**. The release is tagged with the version in `skyrimdl/__init__.py`, so bump that first.
- **With git:** push a version tag that matches that version.

  ```bash
  git tag v1.6.0
  ```

  ```bash
  git push origin v1.6.0
  ```

## Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io), certificate by [SignPath Foundation](https://signpath.org) (once the project is accepted; see [SIGNING.md](SIGNING.md)).

- **What is signed:** only `SkyrimDownloaded.exe`, built from this repository's source by the GitHub Actions **Build** workflow on GitHub's own Windows machines. Nothing built anywhere else is signed.
- **Committers and reviewers:** [lordfulger](https://github.com/lordfulger), who writes and reviews the code in this repository.
- **Approvers:** [lordfulger](https://github.com/lordfulger) approves every signing request.
- **Privacy:** SkyrimDownloaded sends nothing anywhere except the services you use it with:
  - Nexus Mods, with your own API key
  - GitHub, once a day, to check for a new version
  - the download servers of the mods you choose

  It doesn't collect data about you, and your API key never leaves your PC except to go to Nexus Mods.

## License

MIT, see [LICENSE](LICENSE).

## For developers

```bash
python -m unittest discover -s tests -t .
```

The tests run against a small fake Nexus server (`tests/fake_nexus.py`), so they need no key or network.

```text
skyrimdl/
  links.py       read the list (links, nxm, ids, | choices)
  nexus.py       Nexus API v1 client (+ v2 GraphQL for requirements)
  selection.py   file options and which ones to pick
  engine.py      look up a list, find missing requirements, run downloads / handoffs
  downloader.py  resumable download with retries
  managers/      mo2.py (.meta files, ModOrganizer.ini), vortex.py (Vortex CLI)
  finder.py      find MO2 instances, ModOrganizer.exe, Vortex.exe and its downloads folder
  config.py      settings, DPAPI-protected API key, saved choices
  theme.py       light / dark / follow-Windows looks for the window
  gameversion.py which game version a file is for; find Skyrim and read SkyrimSE.exe's version
  compat.py      requirements, patches and conflicts between the mods in a list
  text.py        Nexus BBCode descriptions to plain text
  scrolling.py   middle-click and mouse-wheel scrolling
  session.py     save and restore the work in progress
  sharing.py     export a list with every choice locked in
  updates.py     newer files for the ones you picked
  oldfiles.py    old versions' downloads, to the Recycle Bin
  loot.py        open LOOT (through MO2 for MO2 setups)
  nexuscache.py  keep Nexus answers on disk to save API requests
  logs.py        the log file and "Copy debug info"
  appupdate.py   is there a newer release on GitHub?
  pictures.py    mod pictures for the info panel (Pillow; optional from source)
  collections.py turn a Nexus Collection into a list
  mo2addon.py    the MO2 add-on (installs downloads in list order) and its install plan
  gui/           the window, split by area (app.py ties it together)
  cli.py, gui.py command line and Tk window
```
