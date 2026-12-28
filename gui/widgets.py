"""Shared building blocks for the tabs."""

import tkinter as tk
from tkinter import ttk

from . import styles


def set_enabled(widget, enabled: bool):
    widget.configure(state="normal" if enabled else "disabled")


def set_visible(widget, visible: bool):
    """Show or hide a gridded widget, keeping its place in the layout."""
    if visible:
        widget.grid()
    else:
        widget.grid_remove()


class WrapLabel(ttk.Label):
    """A label that wraps to whatever width its container gives it."""

    def __init__(self, parent, **kwargs):
        super().__init__(parent, wraplength=400, justify="left", **kwargs)
        self._width = 0
        self.bind("<Configure>", self._on_configure)

    def _on_configure(self, event):
        if event.width > 1 and event.width != self._width:
            self._width = event.width
            self.configure(wraplength=event.width)


class Page(ttk.Frame):
    """A tab body that stacks widgets in a column of readable width."""

    MAX_COLUMNS = 125

    def __init__(self, parent, description: str = "", full_width: bool = False):
        super().__init__(parent)
        self._max_width = (
            None if full_width else styles.text_size(self.MAX_COLUMNS, 1)[0]
        )
        self._rows = 0
        self.content = ttk.Frame(self, padding=styles.PAGE_PAD)
        self.content.columnconfigure(0, weight=1)
        self.content.pack(fill="both", expand=True)
        self.pack_propagate(False)
        self.bind("<Configure>", self._on_configure)
        if description:
            self.add(WrapLabel(self.content, text=description, style="Dim.TLabel"))

    def _on_configure(self, event):
        spare = max(0, event.width - self._max_width) if self._max_width else 0
        self.content.pack_configure(padx=(0, spare))

    def force_redraw(self):
        """Work around Tk 8.6 on macOS leaving a reopened notebook tab blank."""
        self.content.pack_configure(pady=(0, 1))
        self.update_idletasks()
        self.content.pack_configure(pady=0)

    def add(self, widget, expand: bool = False):
        """Add a widget (a child of .content) below the previous one."""
        widget.grid(
            row=self._rows, column=0, sticky="nsew", pady=(0, styles.GAP)
        )
        self.content.rowconfigure(self._rows, weight=1 if expand else 0)
        self._rows += 1
        return widget


class Card(tk.Frame):
    """A bordered surface. Put children in .body, and buttons in .header."""

    def __init__(self, parent, title: str = ""):
        super().__init__(
            parent,
            bg=styles.BG_MID,
            highlightthickness=1,
            highlightbackground=styles.BORDER,
            highlightcolor=styles.BORDER,  # Tk uses black while a child has focus
        )
        self.body = ttk.Frame(self, style="Card.TFrame", padding=(14, 10, 14, 12))
        self.body.pack(fill="both", expand=True)
        self.body.columnconfigure(0, weight=1)
        if title:
            self.header = ttk.Frame(self.body, style="Card.TFrame")
            self.header.pack(fill="x", pady=(0, 8))
            ttk.Label(self.header, text=title, style="Card.Section.TLabel").pack(
                side="left"
            )


class Notice(tk.Frame):
    """A message with a colored edge. Extra widgets can go in .body."""

    def __init__(self, parent, text: str = "", color: str = styles.WARNING):
        super().__init__(parent, bg=styles.BG_MID)
        tk.Frame(self, bg=color, width=4).pack(side="left", fill="y")
        self.body = ttk.Frame(self, style="Card.TFrame", padding=(12, 7))
        self.body.pack(side="left", fill="both", expand=True)
        self._label = WrapLabel(self.body, text=text, style="Card.TLabel")
        self._label.pack(fill="x")

    def set_text(self, text: str):
        self._label.configure(text=text)


# Key -> action. Keycodes are the physical keys, so shortcuts keep working when
# the keyboard is switched to a non-Latin layout such as Hebrew or Russian.
_SHORTCUT_KEYS = {
    "x": "Cut",
    "c": "Copy",
    "v": "Paste",
    "a": "SelectAll",
    "z": "Undo",
    "y": "Redo",
}
_X11_KEYCODES = {53: "x", 54: "c", 55: "v", 38: "a", 52: "z", 29: "y"}


def _bind_editing(widget, actions: dict, menu_items: list):
    """Bind the usual shortcuts and right-click menu.

    actions maps names from _SHORTCUT_KEYS to functions. menu_items is a list of
    (label, function, is_enabled) entries, or None for a separator.
    """

    def _handler(function):
        def _run(event=None):
            function()
            return "break"

        return _run

    for name, function in actions.items():
        widget.bind(f"<<{name}>>", _handler(function))

    windowing = widget.tk.call("tk", "windowingsystem")
    if windowing != "aqua":

        def _on_control_key(event):
            key = event.keysym.lower()
            if len(key) != 1 or not key.isascii():
                if windowing == "x11":
                    key = _X11_KEYCODES.get(event.keycode, "")
                elif 65 <= event.keycode <= 90:  # Windows virtual key code
                    key = chr(event.keycode).lower()
            name = _SHORTCUT_KEYS.get(key)
            if name == "Undo" and event.state & 0x1:  # Shift
                name = "Redo"
            if name:
                widget.event_generate(f"<<{name}>>")
                return "break"

        widget.bind("<Control-KeyPress>", _on_control_key)

    menu = tk.Menu(widget, tearoff=False)
    if windowing != "aqua":
        menu.configure({k.lower(): v for k, v in styles.MENU_COLORS.items()})
    for item in menu_items:
        if item is None:
            menu.add_separator()
        else:
            menu.add_command(label=item[0], command=item[1])

    def _show_menu(event):
        widget.focus_set()
        for index, item in enumerate(menu_items):
            if item is not None:
                state = "normal" if item[2]() else "disabled"
                menu.entryconfigure(index, state=state)
        menu.tk_popup(event.x_root, event.y_root)
        return "break"

    widget.bind("<Button-2>" if windowing == "aqua" else "<Button-3>", _show_menu)
    if windowing == "aqua":
        widget.bind("<Control-Button-1>", _show_menu)


class Entry(tk.Entry):
    """A single-line input with the editing features people expect.

    Adds undo and redo, paste over a selection, select all, word delete, a
    right-click menu and placeholder text to Tk's basic entry.
    """

    def __init__(self, parent, placeholder: str = "", newline: str = "", **options):
        self._value = tk.StringVar(parent)
        defaults = dict(
            textvariable=self._value,
            bg=styles.BG_ENTRY,
            fg=styles.FG_PRIMARY,
            disabledbackground=styles.BG_ENTRY,
            disabledforeground=styles.FG_DISABLED,
            insertbackground=styles.FG_PRIMARY,
            insertwidth=2,
            selectbackground=styles.ACCENT,
            selectforeground=styles.FG_ON_ACCENT,
            font=styles.FONT_TERMINAL,
            relief="flat",
            borderwidth=6,
            highlightthickness=1,
            highlightbackground=styles.BORDER,
            highlightcolor=styles.ACCENT,
        )
        defaults.update(options)
        super().__init__(parent, **defaults)
        self._newline = newline  # What line breaks in pasted text become

        self._history = [("", 0)]
        self._position = 0
        self._record_pending = False

        self._placeholder = tk.Label(
            self,
            text=placeholder,
            bg=defaults["bg"],
            fg=styles.FG_DISABLED,
            font=defaults["font"],
            cursor="xterm",
            borderwidth=0,
            pady=0,
        )
        self._placeholder.bind("<Button-1>", lambda e: self.focus_set())
        self._value.trace_add("write", self._on_change)
        self._update_placeholder()

        has_selection = self.selection_present
        _bind_editing(
            self,
            {
                "Cut": self.cut,
                "Copy": self.copy,
                "Paste": self.paste,
                "SelectAll": self.select_all,
                "Undo": self.undo,
                "Redo": self.redo,
            },
            [
                ("Undo", self.undo, lambda: self._position > 0),
                ("Redo", self.redo, lambda: self._position < len(self._history) - 1),
                None,
                ("Cut", self.cut, has_selection),
                ("Copy", self.copy, has_selection),
                ("Paste", self.paste, lambda: bool(self._clipboard())),
                None,
                ("Select all", self.select_all, lambda: bool(self.get())),
            ],
        )
        self.bind("<Shift-Insert>", lambda e: self.paste() or "break")
        word_key = "Option" if self.tk.call("tk", "windowingsystem") == "aqua" else "Control"
        self.bind(f"<{word_key}-BackSpace>", self._delete_word)

    def set(self, value: str):
        self._value.set(value)
        self.icursor("end")
        self.xview_moveto(1)

    # -- Clipboard

    def _clipboard(self) -> str:
        try:
            return self.clipboard_get()
        except tk.TclError:  # Empty, or not text
            return ""

    def copy(self):
        if self.selection_present():
            self.clipboard_clear()
            self.clipboard_append(self.selection_get())

    def cut(self):
        if self.selection_present():
            self.copy()
            self.delete("sel.first", "sel.last")

    def paste(self):
        text = self._newline.join(self._clipboard().strip("\r\n").splitlines())
        if not text:
            return
        if self.selection_present():
            self.icursor("sel.first")
            self.delete("sel.first", "sel.last")
        self.insert("insert", text)
        self.tk.call("tk::EntrySeeInsert", self)

    def select_all(self):
        self.select_range(0, "end")
        self.icursor("end")

    def _delete_word(self, event=None):
        if self.selection_present():
            self.delete("sel.first", "sel.last")
            return "break"
        end = self.index("insert")
        before = self.get()[:end].rstrip()
        start = max(before.rfind(c) for c in " /") + 1
        self.delete(start, end)
        return "break"

    # -- Undo

    def _on_change(self, *args):
        self._update_placeholder()
        # Wait until idle so replacing a selection counts as one step
        if not self._record_pending:
            self._record_pending = True
            self.after_idle(self._record)

    def _record(self):
        self._record_pending = False
        value = self.get()
        if value != self._history[self._position][0]:
            del self._history[self._position + 1 :]
            self._history.append((value, self.index("insert")))
            self._position += 1

    def undo(self):
        self._step(-1)

    def redo(self):
        self._step(1)

    def _step(self, offset: int):
        self._record()
        position = self._position + offset
        if 0 <= position < len(self._history):
            self._position = position
            value, cursor = self._history[position]
            self._value.set(value)
            self.icursor(cursor)

    def _update_placeholder(self):
        # Ask the variable: the entry itself still has the old text at this point
        if self._placeholder.cget("text") and not self._value.get():
            inset = int(str(self.cget("borderwidth")))
            self._placeholder.place(x=inset + 2, rely=0.5, anchor="w")
        else:
            self._placeholder.place_forget()


class TextArea(tk.Frame):
    """Read-only, scrollable text that can still be selected and copied."""

    def __init__(self, parent, **text_options):
        super().__init__(
            parent,
            bg=styles.BG_ENTRY,
            highlightthickness=1,
            highlightbackground=styles.BORDER,
            highlightcolor=styles.BORDER,
        )
        options = dict(
            bg=styles.BG_ENTRY,
            fg=styles.FG_PRIMARY,
            selectbackground=styles.ACCENT,
            selectforeground=styles.FG_ON_ACCENT,
            inactiveselectbackground=styles.BG_HOVER,
            font=styles.FONT_TERMINAL,
            relief="flat",
            borderwidth=0,
            highlightthickness=0,
            padx=10,
            pady=8,
            width=20,
            height=3,
            wrap="word",
            state="disabled",
        )
        options.update(text_options)
        self.text = tk.Text(self, **options)
        scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)

        # A disabled Text doesn't take focus on click everywhere; copying needs it
        self.text.bind("<Button-1>", lambda e: self.text.focus_set(), add="+")
        _bind_editing(
            self.text,
            {"Copy": self.copy_selection, "SelectAll": self.select_all},
            [
                ("Copy", self.copy_selection, lambda: bool(self.text.tag_ranges("sel"))),
                ("Select all", self.select_all, lambda: True),
            ],
        )

    def add_tag(self, name: str, **options):
        self.text.tag_configure(name, **options)
        self.text.tag_raise("sel")

    def write(self, content: str, *tags: str):
        self.text.configure(state="normal")
        self.text.insert("end", content, tags)
        self.text.configure(state="disabled")

    def clear(self):
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")

    def copy_selection(self):
        if self.text.tag_ranges("sel"):
            self.clipboard_clear()
            self.clipboard_append(self.text.get("sel.first", "sel.last"))

    def select_all(self):
        self.text.tag_add("sel", "1.0", "end-1c")

    def selected_or_all(self) -> str:
        if self.text.tag_ranges("sel"):
            return self.text.get("sel.first", "sel.last")
        return self.text.get("1.0", "end-1c")


class Tooltip:
    """Show a popup when hovering over a widget. Empty text disables it."""

    def __init__(self, widget: tk.Widget, text: str = ""):
        self._widget = widget
        self._tip = None
        self.text = text
        widget.bind("<Enter>", self._show, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<Unmap>", self._hide, add="+")

    def _show(self, event=None):
        if self._tip or not self.text:
            return
        self._tip = tk.Toplevel(self._widget)
        self._tip.wm_overrideredirect(True)
        tk.Label(
            self._tip,
            text=self.text,
            bg=styles.BG_HOVER,
            fg=styles.FG_PRIMARY,
            font=styles.FONT_SMALL,
            padx=10,
            pady=6,
        ).pack()

        # Right-align to the widget so tips near the window edge stay visible
        self._tip.update_idletasks()
        right = self._widget.winfo_rootx() + self._widget.winfo_width()
        x = right - self._tip.winfo_reqwidth()
        y = self._widget.winfo_rooty() + self._widget.winfo_height() + 4
        self._tip.wm_geometry(f"+{x}+{y}")

    def _hide(self, event=None):
        if self._tip:
            self._tip.destroy()
            self._tip = None
