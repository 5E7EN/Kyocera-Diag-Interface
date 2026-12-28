"""Dark theme: colors, fonts and ttk styles."""

import sys
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

# Color palette
BG_DARK = "#14171c"  # window
BG_MID = "#1c2027"  # cards, status bar
BG_LIGHT = "#2a303a"  # buttons, raised elements
BG_HOVER = "#363e4a"
BG_ENTRY = "#0f1216"  # inputs, logs, terminal
FG_PRIMARY = "#e6e9ee"
FG_SECONDARY = "#b6bdc8"
FG_DIM = "#949dab"
FG_DISABLED = "#6a7280"
FG_ON_ACCENT = "#08171c"
ACCENT = "#4cc2e0"
ACCENT_HOVER = "#7bd5eb"
SUCCESS = "#4fc38a"
WARNING = "#e5b454"
ERROR = "#f28089"
DANGER_BG = "#9b2f3c"
BORDER = "#363d48"

MENU_COLORS = {
    "background": BG_LIGHT,
    "foreground": FG_PRIMARY,
    "activeBackground": ACCENT,
    "activeForeground": FG_ON_ACCENT,
    "disabledForeground": FG_DISABLED,
    "relief": "flat",
}

# Spacing
PAGE_PAD = 16
GAP = 10

# Message kind -> color
KIND_COLORS = {"": FG_SECONDARY, "ok": SUCCESS, "warn": WARNING, "err": ERROR}

# Font definitions (resolved to installed families in apply_theme)
FONT_FAMILIES = ("Segoe UI", "Helvetica Neue", "Noto Sans", "Ubuntu", "DejaVu Sans")
FONT_MONO_FAMILIES = (
    "Consolas",
    "Menlo",
    "DejaVu Sans Mono",
    "Liberation Mono",
    "Ubuntu Mono",
)

FONT_NORMAL = ("TkDefaultFont", 10)
FONT_SMALL = ("TkDefaultFont", 9)
FONT_BOLD = ("TkDefaultFont", 10, "bold")
FONT_HEADING = ("TkDefaultFont", 12, "bold")
FONT_TITLE = ("TkDefaultFont", 15, "bold")
FONT_TERMINAL = ("TkFixedFont", 10)


def _pick_font(root, candidates, fallback):
    """Return the first installed family, else the family behind a Tk named font."""
    available = set(tkfont.families(root))
    for family in candidates:
        if family in available:
            return family
    return tkfont.nametofont(fallback).actual("family")


def text_size(columns: int, lines: int) -> tuple:
    """Pixel size of a block of normal text, so layout follows font scaling."""
    font = tkfont.Font(font=FONT_NORMAL)
    return font.measure("0") * columns, font.metrics("linespace") * lines


def apply_theme(root: tk.Tk):
    """Apply dark theme to the root window and all ttk widgets."""
    global FONT_NORMAL, FONT_SMALL, FONT_BOLD, FONT_HEADING, FONT_TITLE, FONT_TERMINAL
    family = _pick_font(root, FONT_FAMILIES, "TkDefaultFont")
    mono = _pick_font(root, FONT_MONO_FAMILIES, "TkFixedFont")

    # macOS renders one point as one pixel, so the same sizes look much smaller
    bump = 3 if sys.platform == "darwin" else 0
    FONT_NORMAL = (family, 10 + bump)
    FONT_SMALL = (family, 9 + bump)
    FONT_BOLD = (family, 10 + bump, "bold")
    FONT_HEADING = (family, 12 + bump, "bold")
    FONT_TITLE = (family, 15 + bump, "bold")
    FONT_TERMINAL = (mono, 10 + bump)

    root.configure(bg=BG_DARK)

    style = ttk.Style(root)
    style.theme_use("clam")

    style.configure(
        ".",
        background=BG_DARK,
        foreground=FG_PRIMARY,
        font=FONT_NORMAL,
        bordercolor=BORDER,
        lightcolor=BG_DARK,
        darkcolor=BG_DARK,
        focuscolor=ACCENT,
        borderwidth=0,
        relief="flat",
    )
    # Replaces clam's light grey for disabled widgets
    style.map(
        ".",
        background=[("disabled", BG_DARK)],
        foreground=[("disabled", FG_DISABLED)],
    )

    # Frames and labels. Every label style also has a "Card." variant whose
    # background matches the card surface.
    style.configure("TFrame", background=BG_DARK)
    style.configure("Card.TFrame", background=BG_MID)
    label_styles = {
        "TLabel": dict(foreground=FG_PRIMARY, font=FONT_NORMAL),
        "Title.TLabel": dict(foreground=FG_PRIMARY, font=FONT_TITLE),
        "Heading.TLabel": dict(foreground=FG_PRIMARY, font=FONT_HEADING),
        "Section.TLabel": dict(foreground=FG_SECONDARY, font=FONT_BOLD),
        "Dim.TLabel": dict(foreground=FG_DIM, font=FONT_SMALL),
    }
    for name, options in label_styles.items():
        style.configure(name, background=BG_DARK, **options)
        style.configure(f"Card.{name}", background=BG_MID, **options)
    style.configure(
        "Status.TLabel", background=BG_MID, foreground=FG_SECONDARY, font=FONT_SMALL
    )

    # Buttons: the border shows keyboard focus, so drop clam's dashed ring
    style.layout(
        "TButton",
        [
            (
                "Button.border",
                {
                    "sticky": "nswe",
                    "border": "1",
                    "children": [
                        (
                            "Button.padding",
                            {
                                "sticky": "nswe",
                                "children": [("Button.label", {"sticky": "nswe"})],
                            },
                        )
                    ],
                },
            )
        ],
    )
    _button(style, "TButton", BG_LIGHT, BG_HOVER, FG_PRIMARY, BORDER)
    _button(style, "Accent.TButton", ACCENT, ACCENT_HOVER, FG_ON_ACCENT, ACCENT)
    _button(style, "Danger.TButton", BG_MID, DANGER_BG, ERROR, DANGER_BG, "#ffffff")
    _button(style, "Small.TButton", BG_LIGHT, BG_HOVER, FG_PRIMARY, BORDER)
    style.configure("Small.TButton", font=FONT_SMALL, padding=(10, 3))

    # Notebook (tabs)
    style.configure(
        "TNotebook", background=BG_DARK, borderwidth=0, tabmargins=(PAGE_PAD, 0, 0, 0)
    )
    style.configure(
        "TNotebook.Tab",
        background=BG_DARK,
        foreground=FG_DIM,
        font=FONT_NORMAL,
        padding=(18, 8),
        bordercolor=BG_DARK,
        lightcolor=BG_DARK,
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", BG_LIGHT), ("active", BG_MID)],
        foreground=[("selected", FG_PRIMARY), ("active", FG_PRIMARY)],
        bordercolor=[("selected", BORDER)],
        lightcolor=[("selected", BG_LIGHT), ("active", BG_MID)],
        padding=[("selected", (18, 8))],
        expand=[("selected", (0, 0, 0, 0))],
    )

    style.configure("TSeparator", background=BORDER)

    style.configure(
        "TProgressbar",
        background=ACCENT,
        troughcolor=BG_LIGHT,
        bordercolor=BG_LIGHT,
        lightcolor=ACCENT,
        darkcolor=ACCENT,
        borderwidth=0,
        thickness=6,
    )

    # Scrollbars: slim, no arrow buttons
    thumb = [("disabled", BG_ENTRY), ("active", FG_DISABLED)]
    for orient, sticky in (("Vertical", "ns"), ("Horizontal", "ew")):
        name = f"{orient}.TScrollbar"
        thumb_layout = (f"{orient}.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})
        style.layout(
            name,
            [
                (
                    f"{orient}.Scrollbar.trough",
                    {"sticky": sticky, "children": [thumb_layout]},
                )
            ],
        )
        style.configure(
            name,
            background=BG_HOVER,
            troughcolor=BG_ENTRY,
            bordercolor=BG_ENTRY,
            lightcolor=BG_HOVER,
            darkcolor=BG_HOVER,
            gripcount=0,
            arrowsize=10,
        )
        style.map(name, background=thumb, lightcolor=thumb, darkcolor=thumb)

    _style_tk_dialogs(root, style)


def _style_tk_dialogs(root, style):
    """Theme the file and message dialogs that Tk draws itself on Linux."""
    style.configure(
        "TEntry",
        fieldbackground=BG_ENTRY,
        foreground=FG_PRIMARY,
        insertcolor=FG_PRIMARY,
        selectbackground=ACCENT,
        selectforeground=FG_ON_ACCENT,
        borderwidth=1,
        padding=4,
    )
    style.map(
        "TEntry",
        fieldbackground=[("disabled", BG_MID)],
        bordercolor=[("focus", ACCENT)],
        lightcolor=[("focus", ACCENT)],
        selectbackground=[("!focus", BG_HOVER)],
        selectforeground=[("!focus", FG_PRIMARY)],
    )
    style.configure(
        "TMenubutton",
        background=BG_LIGHT,
        foreground=FG_PRIMARY,
        arrowcolor=FG_SECONDARY,
        padding=(8, 5),
    )
    style.map("TMenubutton", background=[("disabled", BG_MID), ("active", BG_HOVER)])
    style.configure(
        "TCheckbutton",
        indicatorbackground=BG_ENTRY,
        indicatorforeground=ACCENT,
        upperbordercolor=BORDER,
        lowerbordercolor=BORDER,
    )
    style.map(
        "TCheckbutton",
        background=[("active", BG_DARK)],
        indicatorbackground=[("active", BG_HOVER)],
    )

    if root.tk.call("tk", "windowingsystem") == "x11":
        for option, value in MENU_COLORS.items():
            root.option_add(f"*Menu.{option}", value)
        _darken_file_list(root)


def _darken_file_list(root):
    """Recolor the dialog's file list, which Tk hard-codes to black on white."""
    try:
        root.tk.eval(
            f"""
            auto_load ::tk::IconList
            oo::define ::tk::IconList {{
                renamemethod Create TkCreate
                method Create {{}} {{
                    variable canvas
                    variable fill
                    set result [my TkCreate]
                    $canvas configure -background {BG_ENTRY}
                    set fill {FG_PRIMARY}
                    return $result
                }}
            }}
            """
        )
    except tk.TclError:
        pass  # Tk's internals changed: the list stays light but readable


def _button(style, name, bg, hover, fg, border, hover_fg=None):
    """Configure one flat button style. State maps are first-match-wins."""
    style.configure(
        name,
        background=bg,
        foreground=fg,
        font=FONT_NORMAL,
        padding=(14, 6),
        anchor="center",
        borderwidth=1,
        relief="raised",  # clam skips the border entirely when flat
        bordercolor=border,
        lightcolor=bg,
        darkcolor=bg,
    )
    fill = [("disabled", BG_MID), ("active", hover)]
    style.map(
        name,
        background=fill,
        lightcolor=fill,
        darkcolor=fill,
        foreground=[("disabled", FG_DISABLED), ("active", hover_fg or fg)],
        bordercolor=[("disabled", BORDER), ("focus", FG_PRIMARY)],
    )
