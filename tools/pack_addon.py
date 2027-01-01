"""Write skyrimdl/addonparts.py: the text of the modules the MO2 add-on carries.

The add-on is one file in MO2's plugins folder, and the .exe has no .py files to read, so
the app keeps the text of setup.py, gameversion.py, decide.py and fomod.py in a module of
its own. Run this after changing one of them (a test says so when it is out of date):

    python tools/pack_addon.py
"""

from pathlib import Path

NAMES = ("setup", "gameversion", "decide", "fomod")


def main() -> None:
    package = Path(__file__).resolve().parent.parent / "skyrimdl"
    lines = ['"""The MO2 add-on\'s copy of the modules it carries, as text.',
             "", "Written by tools/pack_addon.py - don't edit, run that instead.", '"""', "", "PARTS = {"]
    for name in NAMES:
        lines.append(f"    {name!r}: {(package / (name + '.py')).read_text(encoding='utf-8')!r},")
    lines += ["}", ""]
    (package / "addonparts.py").write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print("wrote", package / "addonparts.py")


if __name__ == "__main__":
    main()
