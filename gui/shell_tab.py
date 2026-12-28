"""Interactive shell tab supporting both ADB and Diag modes."""

import sys
import tkinter as tk
from tkinter import ttk

from . import styles
from .session import Mode
from .widgets import Entry, Notice, Page, TextArea, WrapLabel, set_enabled, set_visible
from core import device, diag


DIAG_TIMEOUT_S = 60


def _run_adb(command: str) -> tuple:
    """Run a command and return (output, error)."""
    return device.adb_shell(command), ""


def _run_diag(command: str) -> tuple:
    """Run a command and return (output, error)."""
    try:
        return diag.exec_command(command, timeout_s=DIAG_TIMEOUT_S), ""
    except diag.IncompleteOutput as e:
        return e.partial, f"{e} The gaps are marked above."


class ShellTab(Page):
    def __init__(self, parent, session):
        super().__init__(parent, full_width=True)
        self.session = session
        self._history = []
        self._history_index = 0  # Equal to len(history) when not browsing
        self._draft = ""
        self._running = False

        header = self.add(ttk.Frame(self.content))
        ttk.Button(
            header, text="Clear", style="Small.TButton", command=self._clear_output
        ).pack(side="right", anchor="n")
        ttk.Button(
            header, text="Copy", style="Small.TButton", command=self._copy_output
        ).pack(side="right", anchor="n", padx=8)
        WrapLabel(
            header,
            text="Runs over ADB or Diag, whichever is active. Commands run separately, "
            "so cd does not persist.",
            style="Dim.TLabel",
        ).pack(side="left", fill="x", expand=True)

        self.add(
            Notice(
                self.content,
                "Unless your bootloader is unlocked, any edits to /system or other "
                "verified partitions WILL BRICK YOUR DEVICE. Use at your own risk.",
                styles.ERROR,
            )
        )
        self.unavailable_notice = self.add(Notice(self.content))

        self.output = self.add(TextArea(self.content), expand=True)
        self.output.add_tag("prompt", foreground=styles.ACCENT)
        self.output.add_tag("err", foreground=styles.ERROR)
        self.output.add_tag("info", foreground=styles.FG_DIM)
        self._build_input()

        # Typing or pasting while the output has focus goes to the input
        self.output.text.bind("<Key>", self._redirect_key)
        self.output.text.bind("<<Paste>>", self._redirect_paste)

        session.subscribe(self._render)

    def _build_input(self):
        # Prompt, input and button share one field, which lights up on focus
        self.input_bar = self.add(
            tk.Frame(self.content, bg=styles.BG_ENTRY, highlightthickness=1)
        )
        self.prompt_label = tk.Label(
            self.input_bar,
            bg=styles.BG_ENTRY,
            fg=styles.ACCENT,
            font=styles.FONT_TERMINAL,
        )
        self.prompt_label.pack(side="left", padx=(8, 0))
        self.execute_btn = ttk.Button(
            self.input_bar, style="Accent.TButton", command=self._on_button
        )
        self.execute_btn.pack(side="right", padx=4, pady=4)
        self.cmd_entry = Entry(
            self.input_bar,
            placeholder="Type a command",
            newline="; ",
            highlightthickness=0,
        )
        self.cmd_entry.pack(side="left", fill="both", expand=True)

        def _highlight(color):
            self.input_bar.configure(highlightbackground=color, highlightcolor=color)

        _highlight(styles.BORDER)
        self.cmd_entry.bind("<FocusIn>", lambda e: _highlight(styles.ACCENT))
        self.cmd_entry.bind("<FocusOut>", lambda e: _highlight(styles.BORDER))
        self.cmd_entry.bind("<Return>", self._on_enter)
        self.cmd_entry.bind("<KP_Enter>", self._on_enter)
        self.cmd_entry.bind("<Up>", lambda e: self._browse_history(-1))
        self.cmd_entry.bind("<Down>", lambda e: self._browse_history(1))

    def focus_input(self):
        self.cmd_entry.focus_set()

    def _available(self) -> bool:
        return self.session.mode in (Mode.ADB, Mode.DIAG)

    def _prompt(self) -> str:
        model = self.session.model or "device"
        if self.session.mode == Mode.ADB:
            return f"{model}:/ $"
        if self.session.in_diag:
            user = self.session.info.shell_user if self.session.info else "system"
            return f"{user}@{model}:/ {'#' if user == 'root' else '$'}"
        return "$"

    def _render(self):
        available = self._available()
        self.prompt_label.configure(text=self._prompt())
        set_visible(self.unavailable_notice, not available)
        if not available:
            self.unavailable_notice.set_text(
                f"Requires ADB or Diag mode. Current state: {self.session.mode_name}."
            )
        if self._running:
            self.execute_btn.configure(text="Stop waiting", state="normal")
        else:
            self.execute_btn.configure(text="Execute")
            set_enabled(self.execute_btn, available and not self.session.busy)

    # -- Running commands ----------------------------------------------------

    def _on_button(self):
        if self._running:
            self._stop_waiting()
        else:
            self._on_enter()

    def _on_enter(self, event=None):
        command = self.cmd_entry.get().strip()
        # While something else runs, keep the text so it can be sent afterwards
        if not command or self.session.busy or not self._available():
            return "break"

        self.cmd_entry.set("")
        if not self._history or self._history[-1] != command:
            self._history.append(command)
        self._history_index = len(self._history)

        execute = _run_adb if self.session.mode == Mode.ADB else _run_diag
        self._write(f"{self._prompt()} ", "prompt")
        self._write(f"{command}\n")
        self._running = True
        self.session.run(
            "Running command",
            lambda: execute(f"{command} 2>&1"),  # Capture stderr too
            lambda result: self._on_output(*result),
            lambda message: self._on_output("", f"Command failed: {message}"),
        )
        return "break"

    def _on_output(self, output: str, error: str = ""):
        self._running = False
        output = (output or "").rstrip("\n")
        if output:
            self._write(f"{output}\n")
        if error:
            self._write(f"{error}\n", "err")
        self._write("\n")
        self.session.set_status("Ready")

    def _stop_waiting(self):
        """Give the app back when a command such as logcat never finishes."""
        self._running = False
        self._write("Stopped waiting. It may still be running on the device.\n\n", "info")
        self.session.abandon("Stopped waiting for the command")

    # -- Output --------------------------------------------------------------

    def _write(self, text: str, *tags: str):
        self.output.write(text, *tags)
        self.output.text.see("end")

    def _clear_output(self):
        self.output.clear()
        self.focus_input()

    def _copy_output(self):
        self.clipboard_clear()
        self.clipboard_append(self.output.selected_or_all())
        self.session.set_status("Shell output copied")

    def _redirect_key(self, event):
        # Skip shortcuts: Control, or Alt/Command (that bit is NumLock on Windows)
        held = 0x4 if sys.platform == "win32" else 0xC
        if event.char and event.char.isprintable() and not event.state & held:
            self.focus_input()
            self.cmd_entry.insert("insert", event.char)
            return "break"

    def _redirect_paste(self, event=None):
        self.focus_input()
        self.cmd_entry.paste()
        return "break"

    # -- History -------------------------------------------------------------

    def _browse_history(self, offset: int):
        index = self._history_index + offset
        if 0 <= index <= len(self._history):
            if self._history_index == len(self._history):
                self._draft = self.cmd_entry.get()
            self._history_index = index
            at_end = index == len(self._history)
            self.cmd_entry.set(self._draft if at_end else self._history[index])
        return "break"
