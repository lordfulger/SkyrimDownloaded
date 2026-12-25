"""My setup: one window of questions about how you want your game, so files can be picked
for you instead of asked about mod by mod."""

from __future__ import annotations

import tkinter as tk
from dataclasses import replace
from tkinter import ttk

from .. import detect
from ..setup import CHOICES, Setup
from .common import remember_size

#: section -> [(field, the question, what the answer does)]
SECTIONS: list[tuple[str, list[tuple[str, str, str]]]] = [
    ("Game", [
        ("cc_content", "Creation Club content you own",
         "All of it: files for Creation Club content are taken. None: they're left off. "
         "With only the four free ones the app can't tell which content a file is for, so it changes nothing."),
    ]),
    ("Screen", [
        ("aspect", "Screen shape", "For interface mods that come in a version per screen shape."),
        ("fps", "Frame rate", "For interface and physics mods that come in 60 fps and high fps versions."),
    ]),
    ("Textures", [
        ("texture", "Texture size", "When a mod comes in several sizes, this one is taken (or the nearest)."),
        ("body_texture", "Size for bodies and faces", "Skin and face textures, if you want them sharper or lighter "
                                                      "than the rest."),
        ("quality", "Performance or quality", "For mods with a \"Performance\" / \"Lite\" and a \"Quality\" version."),
    ]),
    ("Bodies", [
        ("female_body", "Female body", "Armour and clothing files made for another body are left out."),
        ("male_body", "Male body", "Same, for male armour and skin files."),
        ("physics", "Physics", "Which physics versions of hair, armour and bodies to take."),
        ("bodyslide", "BodySlide files", "Take the BodySlide files mods offer for your body."),
        ("nudity", "Nude or never nude", "For body and skin mods that come both ways."),
    ]),
    ("Graphics", [
        ("post", "ENB or Community Shaders", "Takes the files made for yours (ENB Light patches, CS versions)."),
        ("parallax", "Parallax", "Take the parallax versions of textures and meshes."),
        ("complex_material", "Complex material", "Take the complex material versions."),
        ("pbr", "PBR", "Take the PBR versions of textures."),
    ]),
    ("Plugins and files", [
        ("esl", "Plugin type", "ESL-flagged plugins don't use up one of the 254 plugin slots."),
        ("archive", "Packed or loose", "When a mod offers both a packed (BSA) and a loose-files version."),
        ("optional_files", "Optional files", "Optional files that match no answer here and patch nothing in your "
                                             "list."),
        ("old_files", "Old, beta and test files", "Old versions, betas, test builds, readmes and source files."),
    ]),
    ("Language", [
        ("language", "Language", "Translations into other languages are left off; yours are taken."),
    ]),
    ("Controls", [
        ("controls", "Keyboard or controller", "For interface mods with a version for each."),
    ]),
    ("Extras", [
        ("updates", "Update files", "Hotfixes and updates posted after the main file."),
    ]),
    ("Patching", []),
]
SWITCHES = [
    ("tick_patches", "Tick patch files for other mods in my list",
     "A mod's own patch files for mods you also have (found by Check compatibility)."),
    ("add_required", "Add mods that the mods in my list require",
     "Required mods that are missing are added to the list by themselves. Optional ones never are."),
]


class SetupWindow(tk.Toplevel):
    """The questions. After it closes, ``result`` is the new Setup, or None if cancelled."""

    def __init__(self, master, setup: Setup, found: dict[str, str], game: str = "", first: bool = False):
        super().__init__(master)
        self.result: Setup | None = None
        self.setup = detect.fill(setup, found or {}, first=first)
        self.vars: dict[str, tk.StringVar] = {}
        self.marks: dict[str, ttk.Label] = {}
        self.switches: dict[str, tk.BooleanVar] = {}
        self._labels = {name: {value: text for value, text in choices} for name, choices in CHOICES.items()}
        self._values = {name: {text: value for value, text in choices} for name, choices in CHOICES.items()}
        self._detected = {name: getattr(self.setup, name) for name in self.setup.detected}

        self.title("My setup")
        remember_size(self, "setup", "900x640")
        self.transient(master)

        ttk.Label(self, text="How do you want your game?", style="Title.TLabel").pack(anchor="w", padx=14,
                                                                                      pady=(12, 0))
        ttk.Label(self, wraplength=840, style="Muted.TLabel", justify="left",
                  text="Answer what you care about and leave the rest at \"No preference\" (the mod author's "
                       "default is used). Files are then picked from your answers. A mod you picked by hand, or "
                       "that has a rule in your list, is never changed.").pack(anchor="w", padx=14, pady=(2, 8))

        btns = ttk.Frame(self)
        btns.pack(fill="x", side="bottom", padx=14, pady=12)
        ttk.Button(btns, text="Cancel", command=self.cancel).pack(side="right")
        ttk.Button(btns, text="Save and apply", style="Accent.TButton", command=self.save).pack(side="right", padx=6)
        ttk.Button(btns, text="Clear all answers", command=self.clear).pack(side="left")

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, padx=14)
        self.sections = tk.Listbox(body, width=20, exportselection=False, activestyle="none", height=len(SECTIONS))
        self.sections.pack(side="left", fill="y")
        for name, _ in SECTIONS:
            self.sections.insert("end", "  " + name)
        self.pages = ttk.Frame(body)
        self.pages.pack(side="left", fill="both", expand=True, padx=(14, 0))
        self.pages.grid_rowconfigure(0, weight=1)
        self.pages.grid_columnconfigure(0, weight=1)
        self._frames: list[ttk.Frame] = []
        for name, questions in SECTIONS:
            page = ttk.Frame(self.pages)
            page.grid(row=0, column=0, sticky="nsew")
            self._frames.append(page)
            ttk.Label(page, text=name, style="Title.TLabel").pack(anchor="w", pady=(0, 6))
            if name == "Game" and game:
                ttk.Label(page, text=f"Your Skyrim: {game}").pack(anchor="w")
                ttk.Label(page, text="Change the game version and store on the main window.",
                          style="Muted.TLabel").pack(anchor="w", pady=(0, 10))
            for field_name, question, helps in questions:
                self._question(page, field_name, question, helps)
            if name == "Patching":
                for field_name, text, helps in SWITCHES:
                    var = self.switches[field_name] = tk.BooleanVar(value=bool(getattr(self.setup, field_name)))
                    ttk.Checkbutton(page, text=text, variable=var).pack(anchor="w", pady=(6, 0))
                    ttk.Label(page, text=helps, style="Muted.TLabel", wraplength=600,
                              justify="left").pack(anchor="w", padx=(22, 0))
        self.sections.bind("<<ListboxSelect>>", lambda e: self._show())
        self.sections.selection_set(0)
        self._show()
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.bind("<Escape>", lambda e: self.cancel())
        if getattr(master, "_theme", None):
            master._theme.paint(self)

    def _question(self, page, name: str, question: str, helps: str) -> None:
        row = ttk.Frame(page)
        row.pack(fill="x", pady=(6, 0))
        ttk.Label(row, text=question, width=26).pack(side="left")
        var = self.vars[name] = tk.StringVar(value=self._labels[name].get(getattr(self.setup, name), "No preference"))
        box = ttk.Combobox(row, textvariable=var, state="readonly", width=38,
                           values=[text for _, text in CHOICES[name]])
        box.pack(side="left")
        mark = self.marks[name] = ttk.Label(row, text="detected" if name in self._detected else "",
                                            style="Muted.TLabel")
        mark.pack(side="left", padx=8)
        var.trace_add("write", lambda *a, n=name: self._changed(n))
        ttk.Label(page, text=helps, style="Muted.TLabel", wraplength=600, justify="left").pack(anchor="w",
                                                                                              padx=(4, 0))

    def _value(self, name: str) -> str:
        return self._values[name].get(self.vars[name].get(), "")

    def _changed(self, name: str) -> None:
        """An answer you change is yours from then on, not a detected one."""
        still = name in self._detected and self._value(name) == self._detected[name]
        self.marks[name].configure(text="detected" if still else "")

    def _show(self) -> None:
        picked = self.sections.curselection()
        self._frames[picked[0] if picked else 0].tkraise()

    def clear(self) -> None:
        for name, var in self.vars.items():
            var.set("No preference")

    def save(self) -> None:
        values = {name: self._value(name) for name in self.vars}
        detected = [name for name in self._detected if values.get(name) == self._detected[name]]
        self.result = replace(self.setup, detected=detected,
                              **values, **{name: bool(var.get()) for name, var in self.switches.items()})
        self.destroy()

    def cancel(self) -> None:
        self.result = None
        self.destroy()
